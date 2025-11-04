import sys
import os
import pytest
from unittest.mock import patch, MagicMock, mock_open
from azure_support import AzureSupportHelper


@pytest.fixture
def mock_credentials():
    return MagicMock()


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
def mock_dataset():
    return {
        "Compute": [
            {"id": "service1", "displayName": "VM", "resourceTypes": ["type1", "type2"]}
        ],
        "Storage": [
            {"id": "service2", "displayName": "Blob", "resourceTypes": ["type3"]}
        ]
    }


@patch("builtins.open", new_callable=mock_open, read_data='{"Compute": [{"id": "service1", "displayName": "VM", "resourceTypes": ["type1", "type2"]}], "Storage": [{"id": "service2", "displayName": "Blob", "resourceTypes": ["type3"]}]}')
@patch("azure_support.SubscriptionManager")
@patch("azure_support.AzureMultiTenancyManager")
def test_load_dataset_services_mapped(mock_mtm_class, mock_sm_class, mock_file, mock_credentials, mock_multi_tenant_manager, mock_subscription_manager):
    """Test that dataset is loaded correctly from JSON file"""
    mock_mtm_class.return_value = mock_multi_tenant_manager
    mock_sm_class.return_value = mock_subscription_manager
    helper = AzureSupportHelper(mock_credentials)
    assert "Compute" in helper.dataset
    assert helper.dataset["Compute"][0]["id"] == "service1"


@patch("azure_support.SubscriptionManager")
@patch("azure_support.AzureMultiTenancyManager")
def test_string_to_hash_and_cache(mock_mtm_class, mock_sm_class, mock_credentials, mock_dataset, mock_multi_tenant_manager, mock_subscription_manager):
    """Test that string hashing works and caches values"""
    mock_mtm_class.return_value = mock_multi_tenant_manager
    mock_sm_class.return_value = mock_subscription_manager
    with patch("azure_support.AzureSupportHelper._load_dataset_services_mapped", return_value=mock_dataset):
        helper = AzureSupportHelper(mock_credentials)
        value = "some-resource-id"
        h = helper.string_to_hash(value)
        assert isinstance(h, str)
        assert helper.hash_cache[h] == value


@patch("azure_support.SubscriptionManager")
@patch("azure_support.AzureMultiTenancyManager")
def test_get_resource_types_by_service_id(mock_mtm_class, mock_sm_class, mock_credentials, mock_dataset, mock_multi_tenant_manager, mock_subscription_manager):
    """Test that resource types are returned for a given service ID"""
    mock_mtm_class.return_value = mock_multi_tenant_manager
    mock_sm_class.return_value = mock_subscription_manager
    with patch("azure_support.AzureSupportHelper._load_dataset_services_mapped", return_value=mock_dataset):
        helper = AzureSupportHelper(mock_credentials)
        types = helper.get_resource_types_by_service_id("service1")
        assert types == ["type1", "type2"]
        assert helper.get_resource_types_by_service_id("notfound") == []


@patch("azure_support.SubscriptionManager")
@patch("azure_support.AzureMultiTenancyManager")
def test_slack_get_support_services_filter_by_prefix(mock_mtm_class, mock_sm_class, mock_credentials, mock_dataset, mock_multi_tenant_manager, mock_subscription_manager):
    """Test that services are filtered by prefix"""
    mock_mtm_class.return_value = mock_multi_tenant_manager
    mock_sm_class.return_value = mock_subscription_manager
    with patch("azure_support.AzureSupportHelper._load_dataset_services_mapped", return_value=mock_dataset):
        helper = AzureSupportHelper(mock_credentials)
        filtered = helper.slack_get_support_services_filter_by_prefix("Comp")
        assert "Compute" in filtered
        assert filtered["Compute"][0]["displayName"] == "VM"
        filtered2 = helper.slack_get_support_services_filter_by_prefix("Blob")
        assert "Storage" in filtered2


@patch("azure_support.SubscriptionManager")
@patch("azure_support.AzureMultiTenancyManager")
def test_get_name_strip_invalid_chars(mock_mtm_class, mock_sm_class, mock_credentials, mock_dataset, mock_multi_tenant_manager, mock_subscription_manager):
    """Test that invalid characters are stripped from names"""
    mock_mtm_class.return_value = mock_multi_tenant_manager
    mock_sm_class.return_value = mock_subscription_manager
    with patch("azure_support.AzureSupportHelper._load_dataset_services_mapped", return_value=mock_dataset):
        helper = AzureSupportHelper(mock_credentials)
        assert helper._get_name_strip_invalid_chars("John!@# Doe$%^") == "John Doe"


@patch("azure_support.MicrosoftSupport")
@patch("azure_support.SubscriptionManager")
@patch("azure_support.AzureMultiTenancyManager")
def test_get_problem_classification_details(mock_mtm_class, mock_sm_class, mock_ms, mock_credentials, mock_dataset, mock_multi_tenant_manager, mock_subscription_manager):
    """Test that problem classification details are retrieved correctly"""
    mock_mtm_class.return_value = mock_multi_tenant_manager
    mock_sm_class.return_value = mock_subscription_manager
    mock_pc = mock_credentials()
    mock_pc.id = "/providers/Microsoft.Support/services/service1/problemClassifications/pc1"
    mock_pc.display_name = "Problem 1"
    with patch("azure_support.AzureSupportHelper._load_dataset_services_mapped", return_value=mock_dataset):
        helper = AzureSupportHelper(mock_credentials)
        with patch.object(helper, "get_problem_classifications_list", return_value=[mock_pc]):
            details = helper.get_problem_classification_details("tenant1", "subid", "service1", "pc1")
            assert details["id"] == mock_pc.id
            assert details["display_name"] == "Problem 1"


@patch("azure_support.SubscriptionManager")
@patch("azure_support.AzureMultiTenancyManager")
def test_get_support_ticket_azure_portal_url(mock_mtm_class, mock_sm_class, mock_credentials, mock_dataset, mock_multi_tenant_manager, mock_subscription_manager):
    """Test that Azure portal URL is correctly encoded"""
    mock_mtm_class.return_value = mock_multi_tenant_manager
    mock_sm_class.return_value = mock_subscription_manager
    with patch("azure_support.AzureSupportHelper._load_dataset_services_mapped", return_value=mock_dataset):
        helper = AzureSupportHelper(mock_credentials)
        url = helper._get_support_ticket_azure_portal_url("ticket/with/slash")
        assert "ticket%2Fwith%2Fslash" in url
