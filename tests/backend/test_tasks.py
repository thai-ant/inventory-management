"""
Tests for the tasks API endpoints (in-memory task CRUD).
"""

VALID_TASK = {"title": "Review Q4 inventory", "priority": "high", "dueDate": "2026-08-01"}


class TestTasksEndpoints:
    """Test suite for /api/tasks."""

    # ── GET /api/tasks ───────────────────────────────────────────────────

    def test_get_tasks_returns_list(self, client):
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    # ── POST /api/tasks ──────────────────────────────────────────────────

    def test_create_task(self, client, restore_tasks):
        response = client.post("/api/tasks", json=VALID_TASK)
        assert response.status_code == 201

        task = response.json()
        assert task["title"] == VALID_TASK["title"]
        assert task["priority"] == "high"
        assert task["dueDate"] == "2026-08-01"
        assert task["status"] == "pending"
        # Ids start at 1000 so they never collide with the client-side
        # mock task ids (1, 2, 3, ...)
        assert task["id"] >= 1000

    def test_created_task_appears_in_get(self, client, restore_tasks):
        created = client.post("/api/tasks", json=VALID_TASK).json()
        tasks = client.get("/api/tasks").json()
        assert any(t["id"] == created["id"] for t in tasks)

    def test_create_task_strips_and_rejects_blank_title(self, client, restore_tasks):
        response = client.post("/api/tasks", json={**VALID_TASK, "title": "   "})
        assert response.status_code == 400

    def test_create_task_rejects_overlong_title(self, client, restore_tasks):
        response = client.post("/api/tasks", json={**VALID_TASK, "title": "x" * 201})
        assert response.status_code == 400

    def test_create_task_rejects_invalid_priority(self, client, restore_tasks):
        response = client.post("/api/tasks", json={**VALID_TASK, "priority": "urgent"})
        assert response.status_code == 400

    def test_create_task_rejects_bad_due_date(self, client, restore_tasks):
        response = client.post("/api/tasks", json={**VALID_TASK, "dueDate": "next week"})
        assert response.status_code == 400

    # ── PATCH /api/tasks/{id} ────────────────────────────────────────────

    def test_toggle_task_flips_status_both_ways(self, client, restore_tasks):
        task_id = client.post("/api/tasks", json=VALID_TASK).json()["id"]

        toggled = client.patch(f"/api/tasks/{task_id}")
        assert toggled.status_code == 200
        assert toggled.json()["status"] == "completed"

        toggled_back = client.patch(f"/api/tasks/{task_id}")
        assert toggled_back.json()["status"] == "pending"

    def test_toggle_unknown_task_returns_404(self, client):
        response = client.patch("/api/tasks/999999")
        assert response.status_code == 404

    # ── DELETE /api/tasks/{id} ───────────────────────────────────────────

    def test_delete_task(self, client, restore_tasks):
        task_id = client.post("/api/tasks", json=VALID_TASK).json()["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 204

        tasks = client.get("/api/tasks").json()
        assert not any(t["id"] == task_id for t in tasks)

    def test_delete_unknown_task_returns_404(self, client):
        response = client.delete("/api/tasks/999999")
        assert response.status_code == 404
