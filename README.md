# Helm Vault Plugin

Transparent wrapper for Helm v3 that injects secrets from HashiCorp Vault into deployments.

## Features

- **Compatible with Helm v3**: Use it exactly like `helm` but with `vault` prefix
- **Preserves Helm release management**: Full support for template, install, upgrade, etc.
- **Automatic secret injection**: Vault placeholders replaced during deployment
- **Post-renderer approach**: For install/upgrade, uses Helm's `--post-renderer` flag
- **Direct rendering**: For template, injects secrets directly into output
- Support for Vault KV v2 secrets engine
- Placeholder format: `<path:mount/data/path#key>` or `<path:mount/data/path#key|modifier>`
- Supports modifiers: `base64`
- Uses `hvac` Python library for reliable Vault API access

## Prerequisites

- HashiCorp Vault instance
- Authenticated Vault session (token in `~/.vault-token` or `VAULT_TOKEN` env var)
- Python 3.x
- `hvac` Python library (installed automatically)

## Installation

```bash
helm plugin install https://github.com/minhduy1302/helm-vault-plugin.git

# Or install from local path
helm plugin install /path/to/helm-vault-plugin
```

Verify installation:
```bash
helm plugin list
```

## Authentication

The plugin requires a valid Vault token. Authentication methods (in order of precedence):

1. `~/.vault-token` file (recommended)
2. `VAULT_TOKEN` environment variable

Set `VAULT_ADDR` if using a custom Vault server

```bash
# Set Vault address
export VAULT_ADDR=https://vault.example.com

# Login to Vault (creates ~/.vault-token)
vault login

# Or set token directly
export VAULT_TOKEN=hvs.xxxxx
```

## Usage

Use `helm vault` exactly like `helm`, but with automatic Vault secret injection:

### Install Release

```bash
helm vault install myapp ./chart -f values.yaml -n namespace
```

This will:
1. Render the chart templates
2. Inject Vault secrets via post-renderer
3. Create Helm release with `helm install`
4. Full release history maintained

### Upgrade Release

```bash
helm vault upgrade myapp ./chart -f values.yaml -n namespace
```

## Placeholder Format

In your Helm templates or values files, use:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: registry-credential
type: kubernetes.io/dockerconfigjson
data:
  .dockerconfigjson: <path:kv/data/docker#registry-credential|base64>
```

**Format**: `<path:mount/data/path#key | modifier>`
- `mount/data/path`: Vault secret path (e.g., `kv/data/docker`)
- `key`: Secret key to extract
- `modifier` (optional): `base64`

## Examples

### Basic Secret

```yaml
password: <path:kv/data/database#password>
```

### Base64 Encoded

```yaml
token: <path:kv/data/api#token | base64>
```

### Complete Secret Template

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: app-secrets
type: Opaque
stringData:
  db-password: <path:kv/data/database#password>
  api-key: <path:kv/data/api#key | base64>
```

### Complete Example: Deploy with Vault Secrets

```bash
# Chart structure
./mychart/
  Chart.yaml
  values.yaml
  templates/
    deployment.yaml
    secret.yaml  # Contains <path:...> placeholders

# Install with Vault secrets
helm vault install myapp ./mychart -f values.yaml -n production

# Check release
helm vault list -n production

# Upgrade
helm vault upgrade myapp ./mychart -f values-v2.yaml -n production
```

## How It Works

### For `install` and `upgrade`

The plugin uses Helm's `--post-renderer` flag to inject secrets:

1. Run `helm install/upgrade` with `--post-renderer`
2. Post-renderer script receives rendered manifests via stdin
3. Script connects to Vault and replaces placeholders
4. Modified manifests sent back to Helm
5. Helm deploys with secrets injected
6. Full Helm release history maintained

### For `template`

Direct replacement:

1. Run `helm template` and capture output
2. Replace Vault placeholders in output
3. Print modified manifests to stdout

## Compatible with ArgoCD Vault Plugin
You can use this plugin alongside the [Argo CD Vault Plugin](https://argocd-vault-plugin.readthedocs.io/en/stable/). Use `helm vault` for local development, and let ArgoCD handle deployments in your cluster. Both tools will inject secrets from Vault as needed.

## Uninstallation

```bash
helm plugin uninstall vault
```
