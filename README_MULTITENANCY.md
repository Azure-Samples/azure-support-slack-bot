# Multi-Tenancy Feature Guide

## Overview

Multi-tenancy support allows the Azure Support Slack Bot to manage support tickets across **multiple Azure tenants** from a single Slack bot. This is essential for organizations that:

- Manage multiple Azure Active Directory (Entra ID) tenants
- Work with different customer environments
- Need consolidated support ticket management across organizational boundaries

---

## What is Multi-Tenancy in This App?

By default, the bot operates in **single-tenant mode**, accessing only the Azure resources within the tenant where the application credentials are authenticated.

With **multi-tenancy enabled**, the bot can:
- Access subscriptions across multiple Azure tenants
- Create support tickets in any configured tenant
- Display resources from all tenants in a unified Slack interface

---

## Prerequisites

Before enabling multi-tenancy, it's important to understand the core Azure AD/Entra ID concepts involved.

### Understanding Azure App Registrations

An **Azure App Registration** (also called an application or service principal) is an identity that your application uses to authenticate with Azure services. In a multi-tenant scenario:

1. **Single App Registration, Multiple Tenants**: You create the app registration in one "home" tenant, but it can be authorized to access resources in multiple tenants
2. **Service Principal per Tenant**: When an app is granted consent in another tenant, Azure automatically creates a service principal (enterprise application) in that tenant
3. **Separate Permissions**: Each tenant administrator controls what permissions your app has within their tenant

**Official Documentation**:
- [Application and service principal objects in Azure AD](https://learn.microsoft.com/en-us/entra/identity-platform/app-objects-and-service-principals)
- [Multi-tenant applications overview](https://learn.microsoft.com/en-us/entra/identity-platform/single-and-multi-tenant-apps)
- [Tenancy in Azure Active Directory](https://learn.microsoft.com/en-us/entra/identity-platform/single-and-multi-tenant-apps#who-can-sign-in-to-your-app)

### Admin Consent Process

**Admin consent** is required for the app to access resources in each tenant. Here's how it works:

1. **App Registration**: You register an app as "multi-tenant" in your home tenant
2. **Consent Request**: An administrator from another tenant visits a consent URL or grants permission through the Azure Portal
3. **Service Principal Created**: After consent, Azure creates a service principal in their tenant linked to your app
4. **Role Assignment**: The administrator assigns Azure RBAC roles (Reader, Support Request Contributor) to the service principal

**The app appears in other tenants as**:
- An **Enterprise Application** (not an App Registration)
- Managed by the external organization (your home tenant)
- With permissions explicitly granted by their administrator

**Official Documentation**:
- [Admin consent workflow](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/configure-admin-consent-workflow)
- [Grant tenant-wide admin consent](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/grant-admin-consent)
- [Understanding Azure AD application consent](https://learn.microsoft.com/en-us/entra/identity-platform/application-consent-experience)

### Simplifying Multi-Tenant Onboarding

The consent and role assignment process can be complex and time-consuming when managing many tenants. To streamline this:

**[Azure Multi-Tenant Service Principal Helper](https://github.com/msartem/azure-multitenant-service-principal)** - An open-source tool that simplifies multi-tenant app onboarding by:
- Generating pre-configured consent URLs for tenant administrators
- Automating role assignments after consent
- Validating permissions across all tenants
- Providing audit logs of tenant access

This tool can reduce onboarding time from hours to minutes when working with multiple customer tenants.

---

## Configuration Modes

### 1. Single-Tenant Mode (Default)

**When**: `MULTITENANT_CONFIG_TYPE` environment variable is **not set**

**Behavior**:
- Uses `DefaultAzureCredential` (Azure CLI, Managed Identity, etc.)
- Automatically detects current tenant from first subscription
- No service principal required
- Ideal for single-tenant deployments

**Example**:
```bash
# No special configuration needed
python app.py
```

### 2. Multi-Tenant Mode with Environment Variables

**When**: `MULTITENANT_CONFIG_TYPE=env_vars`

**Required Environment Variables**:
```bash
MULTITENANT_CONFIG_TYPE=env_vars
MULTITENANT_CLIENT_ID=<service-principal-client-id>
MULTITENANT_CLIENT_SECRET=<service-principal-secret>
TENANT_IDS=<tenant-id-1>,<tenant-id-2>,<tenant-id-3>
```

**Use Case**: Simple setup for testing or environments where Key Vault is not available

### 3. Multi-Tenant Mode with Azure Key Vault

**When**: `MULTITENANT_CONFIG_TYPE=key_vault`

**Required Environment Variables**:
```bash
MULTITENANT_CONFIG_TYPE=key_vault
KEY_VAULT_URL=https://your-vault.vault.azure.net/
```

**Required Key Vault Secrets**:
- `slack-bot-multitenancy-client-id`: Service principal application (client) ID
- `slack-bot-multitenancy-client-secret`: Service principal secret
- `slack-bot-multitenancy-tenant-ids`: Comma-separated tenant IDs

**Use Case**: Production deployments with secure credential management

**Permissions Required**:
- Application (system oruser-managed identity) must have **"Key Vault Secrets User"** role on the Key Vault
- Service principal must have required permissions in each target tenant

---

## Setup Instructions

### Prerequisites

1. **Multi-Tenant Service Principal**:
   - Create a service principal with access to all target tenants
   - Grant the following roles in **each tenant**:
     - [Support Request Contributor](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/management-and-governance#support-request-contributor)
     - [Reader](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/general#reader)

2. **Microsoft Graph API Permissions** (for tenant info):
   - `Organization.Read.All` (Application permission)
   - Admin consent required in each tenant

### Option A: Environment Variables Setup

1. Create a `.env` file:
```bash
MULTITENANT_CONFIG_TYPE=env_vars
MULTITENANT_CLIENT_ID=your-client-id
MULTITENANT_CLIENT_SECRET=your-client-secret
TENANT_IDS=tenant-id-1,tenant-id-2,tenant-id-3

# Other required env vars
SLACK_BOT_TOKEN=xoxb-...
SLACK_SIGNING_SECRET=...
```

2. Run the application:
```bash
python app.py
```

### Option B: Key Vault Setup

1. **Create Azure Key Vault** (if not exists):
```bash
az keyvault create \
  --name your-keyvault-name \
  --resource-group your-rg \
  --location azure-region
```

2. **Store secrets**:
```bash
# Service principal credentials
az keyvault secret set \
  --vault-name your-keyvault-name \
  --name slack-bot-multitenancy-client-id \
  --value "your-client-id"

az keyvault secret set \
  --vault-name your-keyvault-name \
  --name slack-bot-multitenancy-client-secret \
  --value "your-client-secret"

# Comma-separated tenant IDs
az keyvault secret set \
  --vault-name your-keyvault-name \
  --name slack-bot-multitenancy-tenant-ids \
  --value "tenant-1,tenant-2,tenant-3"
```

3. **Grant access** to the application identity:
```bash
# For managed identity
az keyvault set-policy \
  --name your-keyvault-name \
  --object-id <managed-identity-object-id> \
  --secret-permissions get list

# For local development (your user)
az keyvault set-policy \
  --name your-keyvault-name \
  --upn your-email@domain.com \
  --secret-permissions get list
```

4. **Configure environment**:
```bash
MULTITENANT_CONFIG_TYPE=key_vault
KEY_VAULT_URL=https://your-keyvault-name.vault.azure.net/

# Other required env vars
SLACK_BOT_TOKEN=xoxb-...
SLACK_SIGNING_SECRET=...
```

5. **Run the application**:
```bash
python app.py
```

---

## Troubleshooting

### Common Issues

#### 1. "Missing env var" error on startup

**Cause**: Required environment variables not set for `env_vars` mode

**Solution**:
```bash
# Verify all required variables are set
echo $MULTITENANT_CLIENT_ID
echo $MULTITENANT_CLIENT_SECRET
echo $TENANT_IDS
```

#### 2. "Secret not found" error with Key Vault

**Cause**: 
- Secret names don't match expected format
- Application lacks Key Vault permissions

**Solution**:
```bash
# Check secret names
az keyvault secret list --vault-name your-vault --query "[].name"

# Verify permissions
az keyvault show --name your-vault --query "properties.accessPolicies"
```

#### 3. "Token acquisition failed: 400"

**Cause**: Invalid tenant ID or service principal not registered in tenant

**Solution**:
- Verify tenant IDs are correct (use `az account tenant list`)
- Ensure service principal has been granted consent in each tenant
- Check for extra whitespace in tenant ID list

#### 4. No subscriptions displayed

**Cause**: Service principal lacks Reader role in target subscriptions

**Solution**:
```bash
# Grant Reader role at subscription level
az role assignment create \
  --assignee <service-principal-app-id> \
  --role Reader \
  --scope /subscriptions/<subscription-id>
```

#### 5. Graph API permission errors

**Cause**: Missing `Organization.Read.All` permission or no admin consent

**Solution**:
1. In Azure Portal → App registrations → Your app
2. API permissions → Add permission → Microsoft Graph
3. Application permissions → `Organization.Read.All`
4. Grant admin consent

---

## Security Considerations

### Service Principal Best Practices

1. **Least Privilege**: Grant only required roles in each tenant
2. **Secret Rotation**: Rotate credentials regularly (bot supports automatic reload)
3. **Key Vault**: Always use Key Vault in production (not environment variables)
4. **Audit Logging**: Enable Azure Monitor logs for support ticket operations

### Key Vault Security

1. **Private Endpoints**: Use private endpoints for Key Vault access
2. **Managed Identity**: Use managed identity instead of service principal when possible
3. **RBAC**: Use Azure RBAC instead of access policies for Key Vault
4. **Soft Delete**: Enable soft delete and purge protection

### Network Security

1. **NSG Rules**: Restrict outbound access to required Azure endpoints
2. **Private Link**: Use Private Link for Azure services
3. **Firewall**: Configure Key Vault firewall to allow only trusted networks

---

## Migration Guide

### Upgrading from Single-Tenant to Multi-Tenant

1. **Create service principal**:
```bash
az ad sp create-for-rbac --name azure-support-bot-multi
```

2. **Grant permissions** in each target tenant

3. **Choose configuration method** (Key Vault recommended)

4. **Update environment variables**:
```bash
# Add to .env
MULTITENANT_CONFIG_TYPE=key_vault
KEY_VAULT_URL=https://your-vault.vault.azure.net/
```

5. **Test configuration**:
```bash
# Dry run to verify tenant access
python -c "from multitenancy_manager import ConfigHelper; c = ConfigHelper(); print(c.tenant_ids)"
```

6. **Deploy and monitor** logs for any access issues

---

## FAQ

**Q: Can I mix single-tenant and multi-tenant deployments?**  
A: Yes, use environment variables to control mode per deployment.

**Q: How many tenants can I configure?**  
A: Tested with 200+ tenants. Performance scales linearly with concurrent API calls.

**Q: Can I use different service principals per tenant?**  
A: Not currently supported. The same service principal must have access to all tenants.

**Q: How often are credentials rotated?**  
A: The bot checks Key Vault every 24 hours. Manual rotation is instant after updating Key Vault.

**Q: What happens if a tenant becomes unavailable?**  
A: The bot logs errors and continues with remaining tenants. Users see "Unknown" for unavailable tenant names.

---

## Support

For issues or questions:
1. Check [Troubleshooting](#troubleshooting) section
2. Open an issue on GitHub with logs and configuration (redact secrets!)
