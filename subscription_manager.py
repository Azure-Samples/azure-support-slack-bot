import logging
import threading
import time
import asyncio
from typing import List, Dict
from azure.mgmt.resource import SubscriptionClient
from azure.core.pipeline.transport import RequestsTransport
from multitenancy_manager import AzureMultiTenancyManager
from cachetools import cached, TTLCache


# Configure logging
logging.basicConfig(level=logging.INFO)
logging.getLogger('azure.core.pipeline.policies.http_logging_policy').setLevel(logging.WARNING)
logging.getLogger('urllib3.connectionpool').setLevel(logging.ERROR)  # Suppress connection pool warnings
logger = logging.getLogger(__name__)


class SubscriptionManager:
    """
    Manages Azure subscriptions across multiple tenants.

    Responsibilities:
    - Cache SubscriptionClient instances per tenant
    - Preload subscriptions from all tenants in background
    - Provide thread-safe access to subscription data
    - Support credential rotation
    """

    def __init__(self, multi_tenant_manager: AzureMultiTenancyManager):
        """
        Initialize SubscriptionManager.

        Args:
            multi_tenant_manager: AzureMultiTenancyManager instance for credential management
        """
        self.multi_tenant_manager = multi_tenant_manager

        # Cache of SubscriptionClient instances per tenant
        self._subscription_clients: Dict[str, SubscriptionClient] = {}
        self._subscription_clients_lock = threading.Lock()

        # Cache of all subscriptions from all tenants
        self.subscriptions = {}
        self._subscriptions_lock = threading.Lock()

        # Start background preloading
        self._start_background_preload()

    @cached(cache=TTLCache(maxsize=1024, ttl=60 * 60 * 24))  # One day
    def get_subscription_client_for_tenant(self, tenant_id: str) -> SubscriptionClient:
        """
        Get cached SubscriptionClient for a specific tenant.
        Creates and caches the client if it doesn't exist.
        Thread-safe.

        Args:
            tenant_id: Azure tenant ID

        Returns:
            SubscriptionClient instance authenticated for the specified tenant
        """
        with self._subscription_clients_lock:
            if tenant_id not in self._subscription_clients:
                # Get tenant-specific credential
                credential = self.multi_tenant_manager.get_credential_for_tenant(tenant_id)

                # Create transport with larger connection pool
                # This prevents "Connection pool is full" warnings
                transport = RequestsTransport(
                    connection_pool_maxsize=100,  # Increase from default 10
                    connection_pool_block=False   # Don't block when pool is full
                )

                # Create and cache SubscriptionClient with custom transport
                self._subscription_clients[tenant_id] = SubscriptionClient(
                    credential=credential,
                    transport=transport
                )
                logger.info(f'Created SubscriptionClient for tenant: {tenant_id}')

            return self._subscription_clients[tenant_id]

    @cached(cache=TTLCache(maxsize=1024, ttl=60 * 60 * 24))  # One day
    def invalidate_subscription_client_cache(self, tenant_id: str = None):
        """
        Invalidate cached SubscriptionClient instances.
        Useful for credential rotation scenarios.

        Args:
            tenant_id: Specific tenant to invalidate. If None, clears all cached clients.
        """
        with self._subscription_clients_lock:
            if tenant_id:
                if tenant_id in self._subscription_clients:
                    self._subscription_clients.pop(tenant_id)
                    logger.info(f'Invalidated SubscriptionClient cache for tenant: {tenant_id}')
            else:
                self._subscription_clients.clear()
                logger.info('Invalidated all SubscriptionClient caches')

    def get_subscriptions_for_tenant(self, tenant_id: str, do_remote_call=False) -> List[Dict]:
        """
        Get subscriptions for a specific tenant (on-demand, fresh from API).

        Args:
            tenant_id: Azure tenant ID

        Returns:
            List of subscription dictionaries with keys: id, display_name, tenant_id, state
        """
        if not do_remote_call:
            try:
                return self.subscriptions[tenant_id]
            except Exception as e:
                logger.error(f"Failed to get subscriptions for tenant {tenant_id}: {e}")
                return []

        try:
            client = self.get_subscription_client_for_tenant(tenant_id)

            subscriptions = []
            for sub in client.subscriptions.list():
                if sub.state == 'Enabled':
                    subscriptions.append({
                        'id': sub.subscription_id,
                        'display_name': sub.display_name,
                        'tenant_id': tenant_id,
                        # 'state': sub.state
                    })
            return subscriptions

        except Exception as e:
            logger.error(f"Failed to get subscriptions for tenant {tenant_id}: {e}")
            return []

    async def _get_subscriptions_for_tenant_async(self, tenant_id: str):
        """
        Get subscriptions for a specific tenant asynchronously.
        Runs the synchronous SDK call in a thread pool.

        Args:
            tenant_id: Azure tenant ID

        Returns:
            List of subscription dictionaries with keys: id, display_name, tenant_id, state
        """
        def _sync_get_subscriptions():
            subs = self.get_subscriptions_for_tenant(tenant_id, do_remote_call=True)
            return {tenant_id: subs}

        # Run synchronous code in thread pool
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _sync_get_subscriptions)

    async def _preload_subscriptions_all_tenants_async(self, tenant_ids: List[str]):
        """
        Asynchronously load subscriptions from all tenants concurrently.

        Args:
            tenant_ids: List of Azure tenant IDs

        Returns:
            List of all subscriptions from all tenants
        """
        # Execute tenants concurrently in batches to avoid overwhelming the connection pool
        batch_size = 20  # Process 20 tenants at a time
        all_subs = {}

        for i in range(0, len(tenant_ids), batch_size):
            batch = tenant_ids[i:i + batch_size]
            logger.info(f'Processing batch {i // batch_size + 1}/{(len(tenant_ids) + batch_size - 1) // batch_size} ({len(batch)} tenants)')

            # Execute batch concurrently
            tasks = [
                self._get_subscriptions_for_tenant_async(tenant_id)
                for tenant_id in batch
            ]

            results = await asyncio.gather(*tasks, return_exceptions=True)

            # Flatten results and handle exceptions
            for j, result in enumerate(results):
                if isinstance(result, Exception):
                    logger.error(f"Failed to preload subscriptions for tenant {batch[j]}: {result}")
                else:
                    all_subs.update(result)

            # Small delay between batches to avoid rate limiting
            if i + batch_size < len(tenant_ids):
                await asyncio.sleep(0.1)

        return all_subs

    def _preload_subscriptions_all_tenants(self):
        """
        Background task: Load subscriptions from all tenants and cache them.
        Runs every hour.
        """
        while True:
            try:
                tenant_ids = self.multi_tenant_manager.get_tenant_ids()

                logger.info(f'Starting subscription preload for {len(tenant_ids)} tenants...')
                start = time.time()

                # Run async gathering of subscriptions
                all_subs = asyncio.run(self._preload_subscriptions_all_tenants_async(tenant_ids))

                # Update cache
                with self._subscriptions_lock:
                    self.subscriptions = all_subs

                elapsed = time.time() - start
                logger.info(f'Subscription preload completed: {len(all_subs)} subscriptions from {len(tenant_ids)} tenants in {elapsed:.2f}s')

            except Exception as e:
                logger.error(f"Error in subscription preload: {e}")

            # Wait 1 hour before next refresh
            time.sleep(60 * 60)

    def _start_background_preload(self):
        """Start background thread for subscription preloading."""
        thread = threading.Thread(
            target=self._preload_subscriptions_all_tenants,
            daemon=True,
            name="SubscriptionPreloadThread"
        )
        logger.info('Starting background subscription preload thread')
        thread.start()

    def _force_reload(self):
        """
        Force immediate reload of subscriptions from all tenants.
        Useful for testing or when you need fresh data immediately.
        """
        logger.info('Forcing immediate subscription reload...')

        tenant_ids = self.multi_tenant_manager.get_tenant_ids()
        start = time.time()

        # Run async gathering of subscriptions
        all_subs = asyncio.run(self._preload_subscriptions_all_tenants_async(tenant_ids))

        with self._subscriptions_lock:
            self.subscriptions = all_subs

        elapsed = time.time() - start
        logger.info(f'Force reload completed: {len(all_subs)} subscriptions in {elapsed:.2f}s')
        return all_subs
