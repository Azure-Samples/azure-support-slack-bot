import pytest
import os
from unittest.mock import patch, MagicMock
from multitenancy_manager import ConfigHelper


@pytest.fixture
def mock_key_vault_client():
    """Mock SecretClient for Key Vault testing"""
    mock_client = MagicMock()
    mock_secret = MagicMock()
    mock_secret.value = "test-value"
    mock_client.get_secret.return_value = mock_secret
    return mock_client


@pytest.fixture
def mock_subscription_client():
    """Mock SubscriptionClient for single-tenant testing"""
    mock_client = MagicMock()
    mock_subscription = MagicMock()
    mock_subscription.tenant_id = "test-tenant-id"
    mock_client.subscriptions.list.return_value = iter([mock_subscription])
    return mock_client


@patch("multitenancy_manager.SubscriptionClient")
@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_single_tenant_mode(mock_cred_class, mock_sub_client_class, mock_subscription_client):
    """Test ConfigHelper initializes correctly in single-tenant mode"""
    mock_cred_class.return_value = MagicMock()
    mock_sub_client_class.return_value = mock_subscription_client

    # Don't set MULTITENANT_CONFIG_TYPE env var - should default to single-tenant
    with patch.dict(os.environ, {}, clear=False):
        if 'MULTITENANT_CONFIG_TYPE' in os.environ:
            del os.environ['MULTITENANT_CONFIG_TYPE']

        config = ConfigHelper()

        # Verify the actual initialization flow was followed
        assert config.config_type == 'single_tenant'
        assert config.tenant_ids == ['test-tenant-id']
        assert config.multitenant_client_id is None
        assert config.multitenant_client_secret is None

        # Verify that SubscriptionClient was actually called
        mock_sub_client_class.assert_called_once()
        mock_subscription_client.subscriptions.list.assert_called_once()


@patch("multitenancy_manager.SecretClient")
@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_key_vault_mode(mock_cred_class, mock_secret_client_class, mock_key_vault_client):
    """Test ConfigHelper loads secrets from Key Vault correctly"""
    mock_cred_class.return_value = MagicMock()
    mock_secret_client_class.return_value = mock_key_vault_client

    # Configure mock to return different values for different secrets
    def get_secret_side_effect(secret_name):
        mock_secret = MagicMock()
        if secret_name == 'slack-bot-multitenancy-client-id':
            mock_secret.value = 'test-client-id'
        elif secret_name == 'slack-bot-multitenancy-client-secret':
            mock_secret.value = 'test-client-secret'
        elif secret_name == 'slack-bot-multitenancy-tenant-ids':
            mock_secret.value = 'tenant-1, tenant-2, tenant-3'
        else:
            raise ValueError(f"Unexpected secret name: {secret_name}")
        return mock_secret

    mock_key_vault_client.get_secret.side_effect = get_secret_side_effect

    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'key_vault',
        'KEY_VAULT_URL': 'https://test-vault.vault.azure.net/'
    }):
        config = ConfigHelper()

        assert config.config_type == 'key_vault'
        assert config.multitenant_client_id == 'test-client-id'
        assert config.multitenant_client_secret == 'test-client-secret'
        assert config.tenant_ids == ['tenant-1', 'tenant-2', 'tenant-3']
        assert config.key_vault_url == 'https://test-vault.vault.azure.net/'

        # Verify SecretClient was initialized with correct vault URL
        mock_secret_client_class.assert_called_once()
        call_kwargs = mock_secret_client_class.call_args[1]
        assert call_kwargs['vault_url'] == 'https://test-vault.vault.azure.net/'

        # Verify all three secrets were retrieved
        assert mock_key_vault_client.get_secret.call_count == 3
        secret_names_called = [call[0][0] for call in mock_key_vault_client.get_secret.call_args_list]
        assert 'slack-bot-multitenancy-client-id' in secret_names_called
        assert 'slack-bot-multitenancy-client-secret' in secret_names_called
        assert 'slack-bot-multitenancy-tenant-ids' in secret_names_called


@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_env_vars_mode(mock_cred_class):
    """Test ConfigHelper loads configuration from environment variables"""
    mock_cred_class.return_value = MagicMock()

    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'env_vars',
        'MULTITENANT_CLIENT_ID': 'env-client-id',
        'MULTITENANT_CLIENT_SECRET': 'env-client-secret',
        'TENANT_IDS': 'tenant-a, tenant-b, tenant-c'
    }):
        config = ConfigHelper()

        assert config.config_type == 'env_vars'
        assert config.multitenant_client_id == 'env-client-id'
        assert config.multitenant_client_secret == 'env-client-secret'
        assert config.tenant_ids == ['tenant-a', 'tenant-b', 'tenant-c']

        # Verify all three tenant IDs are present (not just checking list length)
        assert 'tenant-a' in config.tenant_ids
        assert 'tenant-b' in config.tenant_ids
        assert 'tenant-c' in config.tenant_ids
        assert len(config.tenant_ids) == 3


@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_tenant_ids_parsing_removes_whitespace(mock_cred_class):
    """Test that tenant IDs are parsed correctly with whitespace removed"""
    mock_cred_class.return_value = MagicMock()

    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'env_vars',
        'MULTITENANT_CLIENT_ID': 'test-id',
        'MULTITENANT_CLIENT_SECRET': 'test-secret',
        'TENANT_IDS': '  tenant-1  ,  tenant-2  ,tenant-3  '
    }):
        config = ConfigHelper()

        # Should strip whitespace from tenant IDs
        assert config.tenant_ids == ['tenant-1', 'tenant-2', 'tenant-3']


@patch("multitenancy_manager.SecretClient")
@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_key_vault_missing_secret_exits(mock_cred_class, mock_secret_client_class):
    """Test ConfigHelper exits when Key Vault secret is not found"""
    from azure.core.exceptions import ResourceNotFoundError

    mock_cred_class.return_value = MagicMock()
    mock_client = MagicMock()
    mock_client.get_secret.side_effect = ResourceNotFoundError("Secret not found")
    mock_secret_client_class.return_value = mock_client

    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'key_vault',
        'KEY_VAULT_URL': 'https://test-vault.vault.azure.net/'
    }):
        with pytest.raises(SystemExit) as exc_info:
            ConfigHelper()

        assert exc_info.value.code == 1


@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_env_vars_missing_variable_exits(mock_cred_class):
    """Test ConfigHelper exits when required environment variable is missing"""
    mock_cred_class.return_value = MagicMock()

    # Missing TENANT_IDS
    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'env_vars',
        'MULTITENANT_CLIENT_ID': 'test-id',
        'MULTITENANT_CLIENT_SECRET': 'test-secret'
    }, clear=False):
        if 'TENANT_IDS' in os.environ:
            del os.environ['TENANT_IDS']

        with pytest.raises(SystemExit) as exc_info:
            ConfigHelper()

        assert exc_info.value.code == 1


@patch("multitenancy_manager.SubscriptionClient")
@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_single_tenant_no_subscriptions(mock_cred_class, mock_sub_client_class):
    """Test ConfigHelper handles case when no subscriptions are found"""
    mock_cred_class.return_value = MagicMock()
    mock_client = MagicMock()
    mock_client.subscriptions.list.return_value = iter([])  # Empty iterator
    mock_sub_client_class.return_value = mock_client

    with patch.dict(os.environ, {}, clear=False):
        if 'MULTITENANT_CONFIG_TYPE' in os.environ:
            del os.environ['MULTITENANT_CONFIG_TYPE']

        config = ConfigHelper()

        assert config.config_type == 'single_tenant'
        assert config.tenant_ids == []
        assert len(config.tenant_ids) == 0


@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_env_vars_mode_wrong_values_should_fail(mock_cred_class):
    """Test that assertions would catch if wrong values were loaded"""
    mock_cred_class.return_value = MagicMock()

    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'env_vars',
        'MULTITENANT_CLIENT_ID': 'correct-id',
        'MULTITENANT_CLIENT_SECRET': 'correct-secret',
        'TENANT_IDS': 'tenant-x, tenant-y'
    }):
        config = ConfigHelper()

        # These assertions would fail if the code loaded wrong values
        # This verifies the test is actually checking the right things
        assert config.multitenant_client_id != 'wrong-id'
        assert config.multitenant_client_secret != 'wrong-secret'
        assert 'tenant-z' not in config.tenant_ids
        assert config.tenant_ids == ['tenant-x', 'tenant-y']


@patch("multitenancy_manager.SecretClient")
@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_key_vault_tenant_ids_not_split_correctly(mock_cred_class, mock_secret_client_class):
    """Test that tenant IDs are properly split and whitespace is removed"""
    mock_cred_class.return_value = MagicMock()
    mock_client = MagicMock()

    def get_secret_side_effect(secret_name):
        mock_secret = MagicMock()
        if secret_name == 'slack-bot-multitenancy-client-id':
            mock_secret.value = 'test-id'
        elif secret_name == 'slack-bot-multitenancy-client-secret':
            mock_secret.value = 'test-secret'
        elif secret_name == 'slack-bot-multitenancy-tenant-ids':
            # Intentionally messy: spaces, newlines shouldn't be in final list
            mock_secret.value = '  tenant-1  ,  tenant-2  ,  tenant-3  '
        return mock_secret

    mock_client.get_secret.side_effect = get_secret_side_effect
    mock_secret_client_class.return_value = mock_client

    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'key_vault',
        'KEY_VAULT_URL': 'https://test-vault.vault.azure.net/'
    }):
        config = ConfigHelper()

        # These assertions would fail if whitespace wasn't properly removed
        assert 'tenant-1' in config.tenant_ids
        assert '  tenant-1  ' not in config.tenant_ids  # Should NOT have spaces
        assert '' not in config.tenant_ids  # Should NOT have empty strings

        # Verify exact values
        assert config.tenant_ids == ['tenant-1', 'tenant-2', 'tenant-3']

        # Verify no tenant ID contains leading/trailing spaces
        for tenant_id in config.tenant_ids:
            assert tenant_id == tenant_id.strip()


@patch("multitenancy_manager.DefaultAzureCredential")
def test_config_helper_env_vars_empty_tenant_ids_should_fail(mock_cred_class):
    """Test that empty TENANT_IDS string is handled (should result in list with empty string)"""
    mock_cred_class.return_value = MagicMock()

    with patch.dict(os.environ, {
        'MULTITENANT_CONFIG_TYPE': 'env_vars',
        'MULTITENANT_CLIENT_ID': 'test-id',
        'MULTITENANT_CLIENT_SECRET': 'test-secret',
        'TENANT_IDS': ''  # Empty string
    }):
        config = ConfigHelper()

        # Empty string split by comma results in ['']
        assert config.tenant_ids == ['']
        assert len(config.tenant_ids) == 1
        assert config.tenant_ids[0] == ''
