"""
Pytest configuration and fixtures for backend API tests.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Add server directory to path
server_path = Path(__file__).parent.parent.parent / "server"
sys.path.insert(0, str(server_path))

from main import app


@pytest.fixture
def client():
    """Create a test client for the FastAPI application."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def restore_orders():
    """Snapshot and restore the shared orders list around mutating tests.

    main.py imports the module-level list object by name, so restoration
    must mutate it in place (clear + extend), never rebind it.
    """
    import mock_data
    snapshot = list(mock_data.orders)
    yield
    mock_data.orders.clear()
    mock_data.orders.extend(snapshot)


@pytest.fixture
def restore_purchase_orders():
    """Snapshot and restore the shared purchase_orders list (in place)."""
    import mock_data
    snapshot = list(mock_data.purchase_orders)
    yield
    mock_data.purchase_orders.clear()
    mock_data.purchase_orders.extend(snapshot)


@pytest.fixture
def restore_tasks():
    """Snapshot and restore the in-memory tasks list (in place).

    Unlike the other data, tasks live in main.py (not mock_data) since
    they are never loaded from JSON.
    """
    import main
    snapshot = list(main.tasks)
    yield
    main.tasks.clear()
    main.tasks.extend(snapshot)


@pytest.fixture
def sample_inventory_item():
    """Sample inventory item for testing."""
    return {
        "id": "1",
        "sku": "PCB-001",
        "name": "Single Layer PCB Assembly",
        "category": "Circuit Boards",
        "warehouse": "San Francisco",
        "quantity_on_hand": 450,
        "reorder_point": 200,
        "unit_cost": 24.99,
        "location": "Warehouse A-12",
        "last_updated": "2025-09-30T10:30:00"
    }


@pytest.fixture
def sample_order():
    """Sample order for testing."""
    return {
        "id": "1",
        "order_number": "ORD-2025-0001",
        "customer": "MegaCorp Industries",
        "items": [
            {
                "sku": "SPR-602",
                "name": "Compression Spring",
                "quantity": 981,
                "unit_price": 89.5
            }
        ],
        "status": "Delivered",
        "warehouse": "Tokyo",
        "category": "Sensors",
        "order_date": "2025-01-08T10:19:00",
        "expected_delivery": "2025-01-21T10:19:00",
        "total_value": 87799.5,
        "actual_delivery": "2025-01-20T10:19:00"
    }
