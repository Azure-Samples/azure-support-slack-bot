import time
import logging
import os
import sys
import asyncio
import aiohttp
import threading
import requests

from typing import List, Dict
from cachetools import cached, TTLCache
from azure.identity import ChainedTokenCredential, ClientSecretCredential
from azure.keyvault.secrets import SecretClient
from azure.identity import DefaultAzureCredential
from azure.core.exceptions import ResourceNotFoundError
from azure.mgmt.resource import SubscriptionClient


# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ConfigHelper:

    def __init__(self):
        self.credential = DefaultAzureCredential()

        self.key_vault_url = None
        self.multitenant_client_id = None
        self.multitenant_client_secret = None
        self.tenant_ids = None

        self.config_type = os.environ.get('MULTITENANT_CONFIG_TYPE')

        if self.config_type == "key_vault":
            logger.info("Multi-tenancy of type <key_vault> is detected. Loading configuration from Azure Key Vault.")
            self._load_secrets_from_key_vault()
            logger.info("Loading configuration from Azure Key Vault completed successfully.")
        elif self.config_type == "env_vars":
            logger.info("Multi-tenancy of type <env_vars> is detected. Loading configuration from environment variables.")
            self._load_secrets_from_env_vars()
            logger.info("Loading configuration from environment variables completed successfully.")
        else:
            self.config_type = 'single_tenant'
            logger.info("Multi-tenancy configuration not detected. Application will run in single-tenant mode.")
            logger.info("To enable multi-tenancy, set MULTITENANT_CONFIG_TYPE='key_vault' or 'env_vars' to enable.")
            self._load_single_tenant_id()
            logger.info("Loading single-tenant configuration completed successfully.")

    def _load_secrets_from_key_vault(self):
        try:
            logger.info('Retreiving Azure Key Vault URL from KEY_VAULT_URL')
            self.key_vault_url = os.environ.get('KEY_VAULT_URL')
            client = SecretClient(vault_url=self.key_vault_url, credential=self.credential)

            logger.info('Retreiving client_id from Azure Key Vault secret <slack-bot-multitenancy-client-id>')
            self.multitenant_client_id = client.get_secret('slack-bot-multitenancy-client-id').value

            logger.info('Retreiving client_id secret from Azure Key Vault secret <slack-bot-multitenancy-client-secret>')
            self.multitenant_client_secret = client.get_secret('slack-bot-multitenancy-client-secret').value

            logger.info('Retreiving tenant_ids from Azure Key Vault secret <slack-bot-multitenancy-tenant-ids>')
            self.tenant_ids = client.get_secret('slack-bot-multitenancy-tenant-ids').value.replace(' ', '').split(',')
        except ResourceNotFoundError as e:
            logger.error(e)
            sys.exit(1)

    def _load_secrets_from_env_vars(self):
        multitenant_client_id = os.environ.get('MULTITENANT_CLIENT_ID')
        multitenant_client_secret = os.environ.get('MULTITENANT_CLIENT_SECRET')
        tenant_ids = os.environ.get('TENANT_IDS')

        def validate_env(env):
            if env is None:
                logger.error('Ensure all env vars are set. Required env vars are: MULTITENANT_CLIENT_ID, MULTITENANT_CLIENT_SECRET, and TENANT_IDS (str, comma seperated tenant ids).')
                logger.error(f'Missing env var: {env}')
                sys.exit(1)

        for env in [multitenant_client_id, multitenant_client_id, multitenant_client_secret, tenant_ids]:
            validate_env(env)

        self.multitenant_client_id = multitenant_client_id
        self.multitenant_client_secret = multitenant_client_secret
        self.tenant_ids = tenant_ids.replace(' ', '').split(',')

    def _load_single_tenant_id(self):
        subscription_client = SubscriptionClient(self.credential)

        # Get just the first subscription
        subscriptions = subscription_client.subscriptions.list()
        first_subscription = next(subscriptions, None)

        if first_subscription:
            self.tenant_ids = [first_subscription.tenant_id]
            return

        self.tenant_ids = []


class AzureMultiTenancyManager:

    def __init__(self, application_credentials: ChainedTokenCredential = None):
        # Those credentials are needed so there is authorization for Azure Key Vault
        # to revtreive the multi-tenant service principal credentials.
        # If multi-tenant service principal credentials are passed as env vars, you don't have to pass it.
        # If KEY_VAULT_URL env var isn't set, it will default to env vars for
        # multi-tenant service principal credentials
        self.home_credential = application_credentials
        self.config = ConfigHelper()
        self.tenant_ids = self.config.tenant_ids
        self.tenant_details = []
        self.multitenancy_enabled = None

        if self.config.config_type == 'single_tenant':
            self.multitenancy_enabled = False
            self._load_single_tenant_id()
        else:
            self.multitenancy_enabled = True
            self.client_id = self.config.multitenant_client_id
            self.client_secret = self.config.multitenant_client_secret
            threading.Thread(target=self.rotate_multi_tenant_sp_credentials, daemon=True).start()
            self.start_thread_get_tenant_details()

    def get_tenant_details(self, wait_to_load=0):
        if wait_to_load:
            for i in range(wait_to_load):
                if not self.tenant_details:
                    logger.info('loading tenant_details had not compleyed yet. will reptry again in 1 second')
                    time.sleep(1)
                else:
                    return self.tenant_details

        logger.info('loading tenant_details timed out')
        return None

    def rotate_multi_tenant_sp_credentials(self):
        while True:
            time.sleep(60 * 60 * 24)  # once a day
            self.client_id, self.client_secret = self._load_multi_tenant_sp_credentials()
            logger.info('reloading service principal credentials completed')

    def start_thread_get_tenant_details(self):
        def loop_get_tenant_details():
            while True:
                self._get_tenant_details(force_reload=True)
                time.sleep(60 * 60)  # every 1 hour

        threading.Thread(target=loop_get_tenant_details, daemon=True).start()

    def get_tenant_ids(self):
        return self.tenant_ids

    def set_tenant_ids(self, tenant_ids, force_reload_tenant_details=True):
        self.tenant_ids = tenant_ids

        if force_reload_tenant_details:
            self._get_tenant_details(force_reload=True)

    def _load_single_tenant_id(self):
        """Get current tenant ID and display name using Microsoft Graph"""
        try:
            # Get access token for Microsoft Graph
            token = self.home_credential.get_token("https://graph.microsoft.com/.default")

            # Call Graph API to get organization details
            headers = {"Authorization": f"Bearer {token.token}"}
            response = requests.get(
                "https://graph.microsoft.com/v1.0/organization?$select=id,displayName",
                headers=headers
            )

            if response.status_code == 200:
                data = response.json()
                if data.get("value") and len(data["value"]) > 0:
                    org = data["value"][0]
                    self.tenant_details.append({
                        "id": org.get("id"),
                        "display_name": org.get("displayName", org.get("id"))
                    })
                    return

            # Fallback if API call fails
            logger.warning("Could not retrieve tenant details from Graph API")
            sys.exit(1)
        except Exception as e:
            logger.error(f"Error retrieving tenant information: {e}")
            sys.exit(1)

    async def _get_access_token(self, session: aiohttp.ClientSession, tenant_id: str) -> str:
        """Get OAuth2 access token directly from Azure AD"""
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"

        data = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials"
        }

        async with session.post(token_url, data=data) as response:
            if response.status == 200:
                token_data = await response.json()
                return token_data["access_token"]
            else:
                raise Exception(f"Token acquisition failed: {response.status}")

    async def _get_tenant_info(self, session: aiohttp.ClientSession, tenant_id: str) -> Dict:
        result = {
            "id": tenant_id,
            "display_name": tenant_id
        }

        try:
            # Get access token
            access_token = await self._get_access_token(session, tenant_id)

            # Call Graph API
            headers = {
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json"
            }
            url = "https://graph.microsoft.com/v1.0/organization?$select=displayName"

            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get("value") and len(data["value"]) > 0:
                        org = data["value"][0]
                        result["display_name"] = org.get("displayName", tenant_id)

                        # Extract primary domain
                        verified_domains = org.get("verifiedDomains", [])
                        for domain in verified_domains:
                            if domain.get("isInitial"):
                                result["primary_domain"] = domain.get("name")
                                break
                    else:
                        result["error"] = "No organization data"
                else:
                    result["error"] = f"HTTP {response.status}"

        except Exception as e:
            result["error"] = str(e)
            logger.info(f'failed to access tenant_id: {tenant_id} with error: {str(e)}')

        return result

    async def _get_tenant_details_async(self, tenant_ids: List[str]) -> List[Dict]:
        # Single shared HTTP session with connection pooling
        connector = aiohttp.TCPConnector(limit=20, ttl_dns_cache=300, force_close=True)
        timeout = aiohttp.ClientTimeout(total=10)  # 10 second timeout per request

        async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
            # Execute all tenants concurrently
            tasks = [
                self._get_tenant_info(session, tid)
                for tid in tenant_ids
            ]

            results = await asyncio.gather(*tasks, return_exceptions=True)

            # Handle exceptions
            processed = []
            for i, result in enumerate(results):
                if isinstance(result, Exception):
                    processed.append({
                        "id": tenant_ids[i],
                        "display_name": tenant_ids[i],
                        "error": str(result)
                    })
                else:
                    processed.append(result)

            # Force immediate close without waiting for SSL shutdown
            await session.close()
            await asyncio.sleep(0)  # Let pending tasks complete

        return processed

    def _get_tenant_details(self, force_reload=False) -> List[Dict]:
        if force_reload or not self.tenant_details:
            start = time.time()
            results = asyncio.run(self._get_tenant_details_async(self.tenant_ids))
            elapsed = time.time() - start
            logger.info(f'preloading tenants completed. preloaded {len(self.tenant_ids)} tenants in in {elapsed:.2f}s')
        else:
            results = self.tenant_details

        self.tenant_details = results

    @cached(cache=TTLCache(maxsize=1024, ttl=60 * 50))  # 50 minutes
    def get_credential_for_tenant(self, tenant_id: str) -> ClientSecretCredential:
        if self.multitenancy_enabled:
            return ClientSecretCredential(tenant_id=tenant_id, client_id=self.client_id, client_secret=self.client_secret)
        return self.home_credential
