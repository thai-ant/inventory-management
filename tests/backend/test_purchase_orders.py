"""
Tests for the purchase order API endpoints (create + fetch by backlog item).
"""


def valid_po_request(backlog_item_id="1"):
    return {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Industrial Supply",
        "quantity": 350,
        "unit_cost": 12.5,
        "expected_delivery_date": "2026-08-15",
        "notes": "Rush order for oil filter backlog",
    }


class TestPurchaseOrderEndpoints:
    """Test suite for /api/purchase-orders."""

    # ── POST /api/purchase-orders ────────────────────────────────────────

    def test_create_purchase_order(self, client, restore_purchase_orders):
        response = client.post("/api/purchase-orders", json=valid_po_request())
        assert response.status_code == 201

        po = response.json()
        assert po["id"].startswith("PO-")
        assert po["backlog_item_id"] == "1"
        assert po["supplier_name"] == "Acme Industrial Supply"
        assert po["quantity"] == 350
        assert po["status"] == "Submitted"
        assert po["created_date"]

    def test_create_po_unknown_backlog_item_returns_404(self, client, restore_purchase_orders):
        response = client.post("/api/purchase-orders", json=valid_po_request("no-such-item"))
        assert response.status_code == 404

    def test_create_duplicate_po_returns_409(self, client, restore_purchase_orders):
        assert client.post("/api/purchase-orders", json=valid_po_request()).status_code == 201
        response = client.post("/api/purchase-orders", json=valid_po_request())
        assert response.status_code == 409

    def test_create_po_rejects_bad_input(self, client, restore_purchase_orders):
        for override in (
            {"quantity": 0},
            {"unit_cost": -1},
            {"supplier_name": "   "},
            {"supplier_name": "x" * 101},
            {"expected_delivery_date": "soon"},
            {"notes": "x" * 1001},
        ):
            response = client.post("/api/purchase-orders", json={**valid_po_request(), **override})
            assert response.status_code == 400, f"expected 400 for {override}"

    # ── GET /api/purchase-orders/{backlog_item_id} ───────────────────────

    def test_get_po_by_backlog_item(self, client, restore_purchase_orders):
        created = client.post("/api/purchase-orders", json=valid_po_request()).json()
        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 200
        assert response.json()["id"] == created["id"]

    def test_get_po_for_item_without_po_returns_404(self, client):
        response = client.get("/api/purchase-orders/no-such-item")
        assert response.status_code == 404

    # ── GET /api/backlog integration ─────────────────────────────────────

    def test_backlog_reflects_purchase_order(self, client, restore_purchase_orders):
        created = client.post("/api/purchase-orders", json=valid_po_request()).json()

        backlog = client.get("/api/backlog").json()
        item = next(b for b in backlog if b["id"] == "1")
        assert item["has_purchase_order"] is True
        assert item["purchase_order_id"] == created["id"]

        # Items without a PO expose the field as None
        other = next(b for b in backlog if b["id"] != "1")
        assert other["purchase_order_id"] is None
