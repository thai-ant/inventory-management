"""
Tests for restocking API endpoints (recommendations and order submission).
"""
import pytest


# SKUs whose demand forecast shows no shortfall vs quantity on hand
NO_RESTOCK_SKUS = {"MCU-401", "DRV-405", "PSU-501", "STP-303"}

CATEGORY_LEAD_TIMES = {
    "Circuit Boards": 10,
    "Sensors": 7,
    "Actuators": 14,
    "Controllers": 9,
    "Power Supplies": 5,
}


class TestRestockingEndpoints:
    """Test suite for restocking-related endpoints."""

    # ── GET /api/restocking/recommendations ──────────────────────────────

    def test_get_recommendations_structure(self, client):
        """Test recommendations response structure at a generous budget."""
        response = client.get("/api/restocking/recommendations?budget=75000")
        assert response.status_code == 200

        data = response.json()
        assert data["budget"] == 75000
        assert "total_cost" in data
        assert "remaining_budget" in data
        assert isinstance(data["recommendations"], list)
        assert len(data["recommendations"]) > 0

        first = data["recommendations"][0]
        for field in ["sku", "name", "category", "warehouse", "quantity_on_hand",
                      "forecasted_demand", "trend", "demand_gap",
                      "recommended_quantity", "unit_cost", "line_cost",
                      "lead_time_days"]:
            assert field in first

    def test_recommendations_rejects_non_finite_budget(self, client):
        """Non-finite budgets must 400 instead of crashing the endpoint."""
        for bad in ("inf", "-inf", "nan"):
            response = client.get(f"/api/restocking/recommendations?budget={bad}")
            assert response.status_code in (400, 422), f"expected 4xx for budget={bad}"

    def test_recommendations_only_positive_gap_items(self, client):
        """Test that sufficiently stocked items are never recommended."""
        response = client.get("/api/restocking/recommendations?budget=75000")
        data = response.json()

        for rec in data["recommendations"]:
            assert rec["sku"] not in NO_RESTOCK_SKUS
            assert rec["demand_gap"] > 0

    def test_recommendations_respect_budget(self, client):
        """Test that total cost never exceeds the budget at various budgets."""
        for budget in [500, 5000, 25000]:
            response = client.get(f"/api/restocking/recommendations?budget={budget}")
            assert response.status_code == 200

            data = response.json()
            assert data["total_cost"] <= budget
            line_sum = sum(rec["line_cost"] for rec in data["recommendations"])
            assert abs(line_sum - data["total_cost"]) < 0.01
            assert abs(budget - data["total_cost"] - data["remaining_budget"]) < 0.01

    def test_recommendations_line_cost_calculation(self, client):
        """Test line costs and quantities against inventory unit costs."""
        inventory = {i["sku"]: i for i in client.get("/api/inventory").json()}

        response = client.get("/api/restocking/recommendations?budget=75000")
        data = response.json()

        for rec in data["recommendations"]:
            assert rec["recommended_quantity"] <= rec["demand_gap"]
            expected_line = rec["recommended_quantity"] * rec["unit_cost"]
            assert abs(rec["line_cost"] - expected_line) < 0.01
            # Cross-endpoint consistency with /api/inventory
            assert rec["unit_cost"] == inventory[rec["sku"]]["unit_cost"]

    def test_recommendations_trend_weighting(self, client):
        """Test that increasing-trend items outrank stable ones at small budgets."""
        # SRV-302 (stable, gap 8, $725) has a higher unit cost than the
        # increasing-trend items; at a small budget the increasing items
        # must be funded first
        response = client.get("/api/restocking/recommendations?budget=3000")
        data = response.json()

        skus = [rec["sku"] for rec in data["recommendations"]]
        assert "SRV-302" not in skus
        for rec in data["recommendations"]:
            assert rec["trend"] == "increasing"

    def test_recommendations_zero_budget_empty(self, client):
        """Test that a zero budget yields no recommendations."""
        response = client.get("/api/restocking/recommendations?budget=0")
        assert response.status_code == 200

        data = response.json()
        assert data["recommendations"] == []
        assert data["total_cost"] == 0

    def test_recommendations_budget_validation(self, client):
        """Test that missing or negative budget is rejected."""
        response = client.get("/api/restocking/recommendations")
        assert response.status_code == 422

        response = client.get("/api/restocking/recommendations?budget=-5")
        assert response.status_code == 422

    def test_recommendations_lead_time_lookup(self, client):
        """Test that lead times match the per-category constants."""
        response = client.get("/api/restocking/recommendations?budget=75000")
        data = response.json()

        for rec in data["recommendations"]:
            assert rec["lead_time_days"] == CATEGORY_LEAD_TIMES[rec["category"]]

    # ── POST /api/restocking/orders ──────────────────────────────────────

    def test_create_restock_order(self, client, restore_orders):
        """Test submitting a restocking order."""
        before = client.get("/api/orders").json()
        max_id = max(int(o["id"]) for o in before)

        response = client.post("/api/restocking/orders", json={
            "items": [
                {"sku": "TMP-201", "quantity": 50},
                {"sku": "PCB-001", "quantity": 20},
            ]
        })
        assert response.status_code == 201

        order = response.json()
        assert order["id"] == str(max_id + 1)
        assert order["order_number"] == f"ORD-2025-{max_id + 1:04d}"
        assert order["status"] == "Submitted"
        assert order["customer"] == "Internal Restocking"
        # 50 x 89.50 (TMP-201) + 20 x 24.99 (PCB-001)
        assert abs(order["total_value"] - (50 * 89.50 + 20 * 24.99)) < 0.01
        for item in order["items"]:
            assert isinstance(item["quantity"], int)
            assert isinstance(item["unit_price"], (int, float))
        # Dates are ISO format with a time component; order_date is "now",
        # so don't assert a specific year
        assert "T" in order["order_date"]
        assert "T" in order["expected_delivery"]

    def test_created_order_appears_in_get_orders(self, client, restore_orders):
        """Test that a submitted order is visible via the orders endpoints."""
        before_count = len(client.get("/api/orders").json())

        response = client.post("/api/restocking/orders", json={
            "items": [{"sku": "PSU-505", "quantity": 10}]
        })
        created = response.json()

        after = client.get("/api/orders").json()
        assert len(after) == before_count + 1
        assert any(o["order_number"] == created["order_number"] for o in after)

        by_id = client.get(f"/api/orders/{created['id']}")
        assert by_id.status_code == 200
        assert by_id.json()["order_number"] == created["order_number"]

    def test_create_restock_order_uses_max_lead_time(self, client, restore_orders):
        """Test that expected delivery follows the slowest item's lead time."""
        from datetime import datetime

        response = client.post("/api/restocking/orders", json={
            "items": [
                {"sku": "TMP-201", "quantity": 5},   # Sensors: 7 days
                {"sku": "SRV-301", "quantity": 5},   # Actuators: 14 days
            ]
        })
        order = response.json()

        order_date = datetime.fromisoformat(order["order_date"])
        expected = datetime.fromisoformat(order["expected_delivery"])
        assert (expected - order_date).days == 14

    def test_create_restock_order_unknown_sku(self, client):
        """Test that an unknown SKU is rejected without mutating orders."""
        before_count = len(client.get("/api/orders").json())

        response = client.post("/api/restocking/orders", json={
            "items": [{"sku": "NOPE-999", "quantity": 5}]
        })
        assert response.status_code == 400
        assert "NOPE-999" in response.json()["detail"]

        assert len(client.get("/api/orders").json()) == before_count

    def test_create_restock_order_empty_items(self, client):
        """Test that an empty items list is rejected."""
        response = client.post("/api/restocking/orders", json={"items": []})
        assert response.status_code == 400

    def test_create_restock_order_invalid_quantity(self, client):
        """Test that a zero quantity is rejected."""
        response = client.post("/api/restocking/orders", json={
            "items": [{"sku": "TMP-201", "quantity": 0}]
        })
        assert response.status_code == 400
