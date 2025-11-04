import pytest
from unittest.mock import MagicMock, patch
from handlers import OptionsHandler, SupportTicketSubmissionHandler


@pytest.fixture
def mock_multi_tenant_manager():
    """Mock for AzureMultiTenancyManager"""
    mock = MagicMock()
    mock.multitenancy_enabled = False
    mock.tenant_details = [{'tenant_id': 'tenant-id-1', 'display_name': 'Test Tenant'}]
    mock.get_tenant_details.return_value = mock.tenant_details
    mock.config.config_type = 'single_tenant'
    mock.config.tenant_ids = ['tenant-id-1']
    return mock


@pytest.fixture
def mock_subscription_manager():
    """Mock for SubscriptionManager"""
    mock = MagicMock()
    mock.subscriptions = []
    return mock


@pytest.fixture
def mock_azure_support():
    mock = MagicMock()
    mock.get_subscription_list.return_value = [
        {'id': 'sub1', 'display_name': 'Subscription 1'}
    ]
    mock.slack_get_support_services_filter_by_prefix.return_value = {
        'Group1': [{'id': 'svc1', 'displayName': 'Service 1'}]
    }
    mock.get_resource_types_by_service_id.return_value = ['type1']
    mock.get_sub_resources_by_resource_type_concurrent.return_value = {
        'rg1': [{'id': 'rid1', 'name': 'Resource 1'}]
    }
    mock.get_problem_classifications_list.return_value = [
        MagicMock(id='id1', display_name='Group / Problem')
    ]
    return mock


@pytest.fixture
def options_handler(mock_azure_support):
    """Fixture for creating OptionsHandler with mocked azure_support"""
    return OptionsHandler(mock_azure_support)


def test_get_select_azure_sub(options_handler):
    """Test that Azure subscriptions are returned as options"""
    private_metadata = {'select_azure_tenant': 'tenant1'}
    options = options_handler.get_select_azure_sub("", private_metadata)
    assert options[0]["value"] == "sub1"


def test_get_select_azure_service(options_handler):
    """Test that Azure services are returned filtered by prefix"""
    result = options_handler.get_select_azure_service("", {})
    assert isinstance(result, list)
    assert result[0]["label"]["text"] == "Group1"


def test_get_select_azure_subscription_resources_mapped(options_handler):
    """Test that subscription resources are returned with mapped options"""
    private_metadata = {
        'select_azure_tenant': 'tenant1',
        'select_azure_subscription': 'sub1',
        'select_azure_service': 'svc1'
    }
    result = options_handler.get_select_azure_subscription_resources_mapped("", private_metadata)
    assert isinstance(result, list)
    assert result[-1]["label"]["text"].startswith("General question")


def test_get_problem_classifications_options_option_groups(options_handler, mock_azure_support):
    """Test that problem classifications are returned as option groups"""
    res = options_handler.get_problem_classifications_options('tenant1', 'subid', 'svc1')
    assert res["type"] == "option_groups"
    assert "Group" in res["values"]


def test_get_select_azure_service_problem_classifications_options(options_handler, mock_azure_support):
    """Test that problem classifications are retrieved from private metadata"""
    private_metadata = {
        'select_azure_tenant': 'tenant1',
        'select_azure_subscription': 'subid',
        'select_azure_service': 'svc1'
    }
    res = options_handler.get_select_azure_service_problem_classifications(private_metadata)
    assert "type" in res
    assert "values" in res


def test_support_ticket_submission_handler_handle():
    """Test that SupportTicketSubmissionHandler submits a task to the executor"""
    mock_azure_support = MagicMock()
    mock_azure_support.get_resource_id_by_resource_hash.return_value = "resource_id"
    mock_client = MagicMock()
    mock_executor = MagicMock()
    # Include all required fields including tenant
    data = {
        'select_azure_tenant': 'tenant1',
        'select_azure_subscription': 'sub1',
        'select_azure_service': 'svc1',
        'select_azure_resource': 'hash'
    }
    private_metadata = {'user_id': 'U1'}
    handler = SupportTicketSubmissionHandler(data, private_metadata, mock_azure_support, mock_client, mock_executor)
    handler.handle()
    mock_executor.submit.assert_called()
