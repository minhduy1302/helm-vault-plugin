#!/usr/bin/env python3

import os
import re
import sys
import subprocess
import tempfile
from pathlib import Path
from typing import Optional
import hvac


class VaultClient:
  def __init__(self):
    self.vault_addr = os.getenv('VAULT_ADDR')
    self._cache = {}  # Cache for secrets: {(path, key): value}

    token = os.getenv('VAULT_TOKEN')
    if not token:
      token_file = Path.home() / '.vault-token'
      if token_file.exists():
        token = token_file.read_text().strip()

    if not token:
      print("ERROR: Not authenticated with Vault. Please run: vault login", file=sys.stderr)
      sys.exit(1)

    self.client = hvac.Client(url=self.vault_addr, token=token)

    if not self.client.is_authenticated():
      print("ERROR: Vault token is invalid or expired. Please run: vault login", file=sys.stderr)
      sys.exit(1)
  
  def get_secret(self, path: str, key: str) -> Optional[str]:
    try:
      cache_key = (path, key)
      if cache_key in self._cache:
        return self._cache[cache_key]
      
      parts = path.split('/', 2)
      mount_point = parts[0]
      secret_path = parts[2]
      
      response = self.client.secrets.kv.v2.read_secret_version(
        path=secret_path,
        mount_point=mount_point,
        raise_on_deleted_version=False
      )
      
      value = response['data']['data'].get(key)
      
      self._cache[cache_key] = value
      
      return value
    except Exception as e:
      print(f"ERROR: Failed to get secret {path}#{key}: {e}", file=sys.stderr)
      self._cache[(path, key)] = None
      return None


  def replace_vault_placeholders(self, content: str) -> str:
    pattern = r'<path:([^#>]+)#([^>|]+)(\s*\|\s*([^>]+))?>'
    
    def replace_match(match):
      path = match.group(1).strip()
      key = match.group(2).strip()
      modifier = match.group(4).strip() if match.group(4) else None  # e.g., 'base64'
      
      value = self.get_secret(path, key)
      if value is None:
        print(f"WARNING: Secret not found: {path}#{key}", file=sys.stderr)
        return match.group(0)
      
      if modifier == 'base64':
        import base64
        value = base64.b64encode(value.encode()).decode()
      
      return value
    
    return re.sub(pattern, replace_match, content)


def process_values_files(vault_client: VaultClient, args: list) -> tuple:
  temp_files = []
  new_args = []
  chart_path = None
  i = 0
  
  skip_next = False
  for idx, arg in enumerate(args):
    if skip_next:
      skip_next = False
      continue
      
    if arg in ['-f', '--values']:
      skip_next = True  # Skip the values file path
      continue
    
    if arg.startswith('--values=') or arg.startswith('-f='):
      continue
    
    # Chart path must be a directory, not a file
    if not arg.startswith('-') and os.path.isdir(arg):
      chart_path = arg
      break  # Use first directory found
  
  while i < len(args):
    arg = args[i]
    
    if arg in ['-f', '--values']:
      if i + 1 < len(args):
        values_file = args[i + 1]
        
        if os.path.exists(values_file):
          with open(values_file, 'r') as f:
            content = f.read()
          
          processed_content = vault_client.replace_vault_placeholders(content)
          
          fd, temp_path = tempfile.mkstemp(suffix='.yaml', prefix='helm-vault-values-')
          with os.fdopen(fd, 'w') as f:
            f.write(processed_content)
          
          temp_files.append(temp_path)
          
          new_args.extend([arg, temp_path])
          # print(f"INFO: Processed values file: {values_file}", file=sys.stderr)
        else:
          new_args.extend([arg, values_file])
        
        i += 2
        continue
    
    if arg.startswith('--values=') or arg.startswith('-f='):
      prefix, values_file = arg.split('=', 1)
      
      if os.path.exists(values_file):
        with open(values_file, 'r') as f:
          content = f.read()
        
        processed_content = vault_client.replace_vault_placeholders(content)
        
        fd, temp_path = tempfile.mkstemp(suffix='.yaml', prefix='helm-vault-values-')
        with os.fdopen(fd, 'w') as f:
          f.write(processed_content)
        
        temp_files.append(temp_path)
        new_args.append(f"{prefix}={temp_path}")
        # print(f"INFO: Processed values file: {values_file}", file=sys.stderr)
      else:
        new_args.append(arg)
      
      i += 1
      continue
    
    new_args.append(arg)
    i += 1
  
  # Always process default values.yaml if it exists
  if chart_path:
    default_values = os.path.join(chart_path, 'values.yaml')
    
    if os.path.exists(default_values):
      try:
        with open(default_values, 'r') as f:
          content = f.read()
        
        # Only process if it contains Vault placeholders
        if '<path:' in content:
          processed_content = vault_client.replace_vault_placeholders(content)
          
          fd, temp_path = tempfile.mkstemp(suffix='.yaml', prefix='helm-vault-values-')
          with os.fdopen(fd, 'w') as f:
            f.write(processed_content)
          
          temp_files.append(temp_path)
          
          new_args = ['-f', temp_path] + new_args
          # print(f"INFO: Processed default values file: {default_values}", file=sys.stderr)
      except Exception as e:
        print(f"WARNING: Failed to process default values.yaml: {e}", file=sys.stderr)
  
  return new_args, temp_files


def create_post_renderer_script() -> str:
  plugin_dir = os.path.dirname(os.path.abspath(__file__))
  
  script_content = f"""#!/usr/bin/env python3
import sys
sys.path.insert(0, '{plugin_dir}')
import os
import hvac
import re

class VaultClient:
  def __init__(self):
    self.vault_addr = os.environ.get('VAULT_ADDR',)
    self._cache = {{}}
    token_file = os.path.expanduser('~/.vault-token')
    
    if os.path.exists(token_file):
      with open(token_file, 'r') as f:
        self.token = f.read().strip()
    else:
      self.token = os.environ.get('VAULT_TOKEN')
        
    if not self.token:
      print("ERROR: Vault token not found", file=sys.stderr)
      sys.exit(1)
        
    self.client = hvac.Client(url=self.vault_addr, token=self.token)
    
    if not self.client.is_authenticated():
      print("ERROR: Failed to authenticate with Vault", file=sys.stderr)
      sys.exit(1)
    
  def get_secret(self, path, key):
    try:
      cache_key = (path, key)
      if cache_key in self._cache:
        return self._cache[cache_key]
      
      parts = path.split('/', 2)
      mount_point = parts[0]
      secret_path = parts[2]
      
      response = self.client.secrets.kv.v2.read_secret_version(
        path=secret_path,
        mount_point=mount_point,
        raise_on_deleted_version=False
      )
      
      value = response['data']['data'].get(key)
      self._cache[cache_key] = value
      return value
    except Exception as e:
      print(f"ERROR: Failed to get secret {{path}}#{{key}}: {{e}}", file=sys.stderr)
      self._cache[(path, key)] = None
      return None
  
  def replace_vault_placeholders(self, content):
    pattern = r'<path:([^#>]+)#([^>|]+)(\\s*\\|\\s*([^>]+))?>'
    
    def replace_match(match):
      path = match.group(1).strip()
      key = match.group(2).strip()
      modifier = match.group(4).strip() if match.group(4) else None
      
      value = self.get_secret(path, key)
      if value is None:
        return match.group(0)
      
      if modifier == 'base64':
        import base64
        value = base64.b64encode(value.encode()).decode()
      
      return value
    
    return re.sub(pattern, replace_match, content)

if __name__ == '__main__':
  vault_client = VaultClient()
  manifests = sys.stdin.read()
  output = vault_client.replace_vault_placeholders(manifests)
  print(output, end='')
"""
    
  fd, script_path = tempfile.mkstemp(suffix='.py', prefix='helm-vault-post-renderer-')
  with os.fdopen(fd, 'w') as f:
    f.write(script_content)
  
  os.chmod(script_path, 0o755)
  
  return script_path


def main():
  if len(sys.argv) < 2:
    print("Usage: helm vault [install|upgrade|template|diff] [args]", file=sys.stderr)
    print("\nThis plugin wraps [install|upgrade|template|diff] helm commands and injects Vault secrets.", file=sys.stderr)
    print("Use it exactly like helm, but with 'vault' prefix:", file=sys.stderr)
    print("  helm vault install myapp ./chart -f values.yaml", file=sys.stderr)
    print("  helm vault upgrade myapp ./chart -f values.yaml", file=sys.stderr)
    print("  helm vault template myapp ./chart", file=sys.stderr)
    print("  helm vault diff upgrade myapp ./chart -f values.yaml", file=sys.stderr)
    sys.exit(1)
    
  command = sys.argv[1]
  remaining_args = sys.argv[2:]
    
  inject_commands = ['install', 'upgrade', 'template', 'diff']
    
  if command not in inject_commands:
    # Pass through directly for other commands (list, uninstall, etc.)
    helm_cmd = ["helm", command] + remaining_args
    result = subprocess.run(helm_cmd)
    sys.exit(result.returncode)
  
  # Handle commands that need Vault injection
  try:
    vault_client = VaultClient()
    
    if command == "template":
      processed_args, temp_files = process_values_files(vault_client, remaining_args)
      
      try:
        helm_cmd = ["helm", "template"] + processed_args
        result = subprocess.run(helm_cmd, capture_output=True, text=True, check=True)
        rendered = result.stdout
        
        final_output = vault_client.replace_vault_placeholders(rendered)
        print(final_output, end='')
      finally:
        for temp_file in temp_files:
          try:
            os.unlink(temp_file)
          except OSError:
            pass
        
    else:
      processed_args, temp_values_files = process_values_files(vault_client, remaining_args)
      
      post_renderer = create_post_renderer_script()
      
      try:
        helm_cmd = ["helm", command] + processed_args + ["--post-renderer", post_renderer]
        result = subprocess.run(helm_cmd)
        sys.exit(result.returncode)
      finally:
        try:
          os.unlink(post_renderer)
        except OSError as e:
          print(f"WARNING: failed to unlink post-renderer {post_renderer}: {e}", file=sys.stderr)
        
        for temp_file in temp_values_files:
          try:
            os.unlink(temp_file)
          except OSError:
            pass

  except subprocess.CalledProcessError as e:
    if hasattr(e, 'stderr') and e.stderr:
      print(e.stderr, file=sys.stderr)
    sys.exit(e.returncode)
  except Exception as e:
    print(f"ERROR: {str(e)}", file=sys.stderr)
    sys.exit(1)


if __name__ == '__main__':
  main()
