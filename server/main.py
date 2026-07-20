import math

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
from datetime import datetime, timedelta
from pydantic import BaseModel
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders

app = FastAPI(title="Factory Inventory Management System")

# Quarter mapping for date filtering
QUARTER_MAP = {
    'Q1-2025': ['2025-01', '2025-02', '2025-03'],
    'Q2-2025': ['2025-04', '2025-05', '2025-06'],
    'Q3-2025': ['2025-07', '2025-08', '2025-09'],
    'Q4-2025': ['2025-10', '2025-11', '2025-12']
}

# Deterministic per-category supplier lead times (days) — shared by the
# restocking recommendations and expected_delivery on submitted orders
CATEGORY_LEAD_TIMES = {
    "Circuit Boards": 10,
    "Sensors": 7,
    "Actuators": 14,
    "Controllers": 9,
    "Power Supplies": 5,
}
DEFAULT_LEAD_TIME_DAYS = 7

# Items with rising demand are prioritized ahead of stable/declining ones
# even when their raw demand gap is smaller
TREND_WEIGHTS = {"increasing": 1.5, "stable": 1.0, "decreasing": 0.5}

def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by month/quarter based on order_date field"""
    if not month or month == 'all':
        return items

    if month.startswith('Q'):
        # Handle quarters
        if month in QUARTER_MAP:
            months = QUARTER_MAP[month]
            return [item for item in items if any(m in item.get('order_date', '') for m in months)]
    else:
        # Direct month match
        return [item for item in items if month in item.get('order_date', '')]

    return items

def apply_filters(items: list, warehouse: Optional[str] = None, category: Optional[str] = None,
                 status: Optional[str] = None) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != 'all':
        filtered = [item for item in filtered if item.get('warehouse') == warehouse]

    if category and category != 'all':
        filtered = [item for item in filtered if item.get('category', '').lower() == category.lower()]

    if status and status != 'all':
        filtered = [item for item in filtered if item.get('status', '').lower() == status.lower()]

    return filtered

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str

class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None

class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str

class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False
    purchase_order_id: Optional[str] = None

class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None

class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    notes: Optional[str] = None

class RestockRecommendation(BaseModel):
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    forecasted_demand: int
    trend: str
    demand_gap: int
    recommended_quantity: int
    unit_cost: float
    line_cost: float
    lead_time_days: int

class RestockRecommendationsResponse(BaseModel):
    budget: float
    total_cost: float
    remaining_budget: float
    recommendations: List[RestockRecommendation]

class RestockOrderItemRequest(BaseModel):
    sku: str
    quantity: int

class CreateRestockOrderRequest(BaseModel):
    items: List[RestockOrderItemRequest]

class Task(BaseModel):
    id: int
    title: str
    priority: str
    dueDate: str
    status: str

class CreateTaskRequest(BaseModel):
    title: str
    priority: str = "medium"
    dueDate: str

# Tasks created via the API live in memory only, alongside the mock tasks the
# client seeds per user profile; ids start at 1000 so the two never collide
# (the client resolves deletes/toggles against mock ids first)
tasks: List[dict] = []
TASK_ID_START = 1000

# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}

@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)

@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders

@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts

@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        po = next((po for po in purchase_orders if po["backlog_item_id"] == item["id"]), None)
        item_dict["has_purchase_order"] = po is not None
        item_dict["purchase_order_id"] = po["id"] if po else None
        result.append(item_dict)
    return result

@app.post("/api/purchase-orders", response_model=PurchaseOrder, status_code=201)
def create_purchase_order(request: CreatePurchaseOrderRequest):
    """Create a purchase order for a backlog item"""
    backlog_item = next((b for b in backlog_items if b["id"] == request.backlog_item_id), None)
    if backlog_item is None:
        raise HTTPException(status_code=404, detail=f"Backlog item {request.backlog_item_id} not found")
    if any(po["backlog_item_id"] == request.backlog_item_id for po in purchase_orders):
        raise HTTPException(status_code=409, detail=f"Backlog item {request.backlog_item_id} already has a purchase order")
    supplier = request.supplier_name.strip()
    if not supplier:
        raise HTTPException(status_code=400, detail="Supplier name must not be empty")
    if len(supplier) > 100:
        raise HTTPException(status_code=400, detail="Supplier name must be 100 characters or fewer")
    if request.quantity < 1:
        raise HTTPException(status_code=400, detail="Quantity must be at least 1")
    if request.unit_cost < 0:
        raise HTTPException(status_code=400, detail="Unit cost must not be negative")
    if request.notes and len(request.notes) > 1000:
        raise HTTPException(status_code=400, detail="Notes must be 1000 characters or fewer")
    try:
        datetime.strptime(request.expected_delivery_date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="expected_delivery_date must be in YYYY-MM-DD format")

    next_seq = max(
        (int(po["id"].rsplit("-", 1)[1]) for po in purchase_orders),
        default=0,
    ) + 1
    new_po = {
        "id": f"PO-2025-{next_seq:04d}",
        "backlog_item_id": request.backlog_item_id,
        "supplier_name": supplier,
        "quantity": request.quantity,
        "unit_cost": request.unit_cost,
        "expected_delivery_date": request.expected_delivery_date,
        "status": "Submitted",
        "created_date": datetime.now().strftime("%Y-%m-%d"),
        "notes": request.notes,
    }
    # Append to the shared module-level list so GET /api/backlog and
    # GET /api/purchase-orders see it; in-memory only
    purchase_orders.append(new_po)
    return new_po

@app.get("/api/purchase-orders/{backlog_item_id}", response_model=PurchaseOrder)
def get_purchase_order_by_backlog_item(backlog_item_id: str):
    """Get the purchase order created for a backlog item"""
    po = next((po for po in purchase_orders if po["backlog_item_id"] == backlog_item_id), None)
    if po is None:
        raise HTTPException(status_code=404, detail=f"No purchase order found for backlog item {backlog_item_id}")
    return po

@app.get("/api/tasks", response_model=List[Task])
def get_tasks():
    """Get all tasks created via the API"""
    return tasks

@app.post("/api/tasks", response_model=Task, status_code=201)
def create_task(request: CreateTaskRequest):
    """Create a new task"""
    title = request.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Task title must not be empty")
    if len(title) > 200:
        raise HTTPException(status_code=400, detail="Task title must be 200 characters or fewer")
    if request.priority not in ("low", "medium", "high"):
        raise HTTPException(status_code=400, detail="Priority must be one of: low, medium, high")
    try:
        datetime.strptime(request.dueDate, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="dueDate must be in YYYY-MM-DD format")

    next_id = max((task["id"] for task in tasks), default=TASK_ID_START - 1) + 1
    new_task = {
        "id": next_id,
        "title": title,
        "priority": request.priority,
        "dueDate": request.dueDate,
        "status": "pending",
    }
    tasks.append(new_task)
    return new_task

@app.patch("/api/tasks/{task_id}", response_model=Task)
def toggle_task(task_id: int):
    """Toggle a task between pending and completed"""
    for task in tasks:
        if task["id"] == task_id:
            task["status"] = "completed" if task["status"] == "pending" else "pending"
            return task
    raise HTTPException(status_code=404, detail=f"Task {task_id} not found")

@app.delete("/api/tasks/{task_id}", status_code=204)
def delete_task(task_id: int):
    """Delete a task"""
    for i, task in enumerate(tasks):
        if task["id"] == task_id:
            tasks.pop(i)
            return
    raise HTTPException(status_code=404, detail=f"Task {task_id} not found")

@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory)
    low_stock_items = len([item for item in filtered_inventory if item["quantity_on_hand"] <= item["reorder_point"]])
    pending_orders = len([order for order in filtered_orders if order["status"] in ["Processing", "Backordered"]])
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders)
    }

@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary

@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending

@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending

@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions

@app.get("/api/restocking/recommendations", response_model=RestockRecommendationsResponse)
def get_restocking_recommendations(budget: float = Query(..., ge=0)):
    """Recommend items to restock within a budget, based on demand forecasts."""
    # Pydantic accepts "inf"/"nan" for float params and ge=0 doesn't reject
    # them, but int(inf // cost) below would raise OverflowError
    if not math.isfinite(budget):
        raise HTTPException(status_code=400, detail="Budget must be a finite number")
    inventory_by_sku = {item["sku"]: item for item in inventory_items}

    candidates = []
    for forecast in demand_forecasts:
        item = inventory_by_sku.get(forecast["item_sku"])
        if item is None:
            continue
        gap = forecast["forecasted_demand"] - item["quantity_on_hand"]
        if gap <= 0:
            continue  # already stocked beyond forecasted demand
        priority = gap * TREND_WEIGHTS.get(forecast["trend"], 1.0)
        candidates.append((priority, forecast, item, gap))

    # Sort by weighted priority; SKU tiebreak keeps results deterministic
    candidates.sort(key=lambda c: (-c[0], c[2]["sku"]))

    recommendations = []
    remaining = budget
    for _, forecast, item, gap in candidates:
        if item["unit_cost"] <= 0:
            continue  # guard the division; free/invalid-cost items can't be budgeted
        # Greedy with partial fills: buy as much of the gap as the remaining
        # budget allows, and keep walking so cheaper lower-priority items can
        # still consume leftover budget after an unaffordable item
        affordable = int(remaining // item["unit_cost"])
        quantity = min(gap, affordable)
        if quantity < 1:
            continue
        line_cost = round(quantity * item["unit_cost"], 2)
        recommendations.append({
            "sku": item["sku"],
            "name": item["name"],
            "category": item["category"],
            "warehouse": item["warehouse"],
            "quantity_on_hand": item["quantity_on_hand"],
            "forecasted_demand": forecast["forecasted_demand"],
            "trend": forecast["trend"],
            "demand_gap": gap,
            "recommended_quantity": quantity,
            "unit_cost": item["unit_cost"],
            "line_cost": line_cost,
            "lead_time_days": CATEGORY_LEAD_TIMES.get(item["category"], DEFAULT_LEAD_TIME_DAYS),
        })
        remaining -= line_cost

    return {
        "budget": budget,
        "total_cost": round(budget - remaining, 2),
        "remaining_budget": round(remaining, 2),
        "recommendations": recommendations,
    }

@app.post("/api/restocking/orders", response_model=Order, status_code=201)
def create_restock_order(request: CreateRestockOrderRequest):
    """Submit a restocking order; it appears in GET /api/orders immediately."""
    if not request.items:
        raise HTTPException(status_code=400, detail="Order must contain at least one item")

    inventory_by_sku = {item["sku"]: item for item in inventory_items}
    order_items = []
    lead_times = []
    for line in request.items:
        if line.quantity < 1:
            raise HTTPException(status_code=400, detail=f"Quantity for {line.sku} must be at least 1")
        item = inventory_by_sku.get(line.sku)
        if item is None:
            raise HTTPException(status_code=400, detail=f"SKU {line.sku} not found in inventory")
        order_items.append({
            "sku": item["sku"],
            "name": item["name"],
            "quantity": line.quantity,
            "unit_price": item["unit_cost"],
        })
        lead_times.append(CATEGORY_LEAD_TIMES.get(item["category"], DEFAULT_LEAD_TIME_DAYS))

    now = datetime.now()
    # The order arrives when its slowest line arrives
    lead_time_days = max(lead_times)
    first_item = inventory_by_sku[request.items[0].sku]

    # Note: an order dated after 2025 won't match the 2025 month/quarter
    # filters; it still shows under the default "all" time period
    next_id = max(int(order["id"]) for order in orders) + 1
    new_order = {
        "id": str(next_id),
        "order_number": f"ORD-2025-{next_id:04d}",
        "customer": "Internal Restocking",
        "items": order_items,
        "status": "Submitted",
        # Warehouse/category come from the first item, matching how the
        # sample data assigns a primary category per order
        "warehouse": first_item["warehouse"],
        "category": first_item["category"],
        "order_date": now.strftime("%Y-%m-%dT%H:%M:%S"),
        "expected_delivery": (now + timedelta(days=lead_time_days)).strftime("%Y-%m-%dT%H:%M:%S"),
        "total_value": round(sum(i["quantity"] * i["unit_price"] for i in order_items), 2),
        "actual_delivery": None,
    }

    # Append to the shared module-level list so GET /api/orders sees it;
    # in-memory only — a server restart resets to the JSON files
    orders.append(new_order)
    return new_order

@app.get("/api/reports/quarterly")
def get_quarterly_reports():
    """Get quarterly performance reports"""
    # Calculate quarterly statistics from orders
    quarters = {}

    for order in orders:
        order_date = order.get('order_date', '')
        # Determine quarter
        if '2025-01' in order_date or '2025-02' in order_date or '2025-03' in order_date:
            quarter = 'Q1-2025'
        elif '2025-04' in order_date or '2025-05' in order_date or '2025-06' in order_date:
            quarter = 'Q2-2025'
        elif '2025-07' in order_date or '2025-08' in order_date or '2025-09' in order_date:
            quarter = 'Q3-2025'
        elif '2025-10' in order_date or '2025-11' in order_date or '2025-12' in order_date:
            quarter = 'Q4-2025'
        else:
            continue

        if quarter not in quarters:
            quarters[quarter] = {
                'quarter': quarter,
                'total_orders': 0,
                'total_revenue': 0,
                'delivered_orders': 0,
                'avg_order_value': 0
            }

        quarters[quarter]['total_orders'] += 1
        quarters[quarter]['total_revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            quarters[quarter]['delivered_orders'] += 1

    # Calculate averages and fulfillment rate
    result = []
    for q, data in quarters.items():
        if data['total_orders'] > 0:
            data['avg_order_value'] = round(data['total_revenue'] / data['total_orders'], 2)
            data['fulfillment_rate'] = round((data['delivered_orders'] / data['total_orders']) * 100, 1)
        result.append(data)

    # Sort by quarter
    result.sort(key=lambda x: x['quarter'])
    return result

@app.get("/api/reports/monthly-trends")
def get_monthly_trends():
    """Get month-over-month trends"""
    months = {}

    for order in orders:
        order_date = order.get('order_date', '')
        if not order_date:
            continue

        # Extract month (format: YYYY-MM-DD)
        month = order_date[:7]  # Gets YYYY-MM

        if month not in months:
            months[month] = {
                'month': month,
                'order_count': 0,
                'revenue': 0,
                'delivered_count': 0
            }

        months[month]['order_count'] += 1
        months[month]['revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            months[month]['delivered_count'] += 1

    # Convert to list and sort
    result = list(months.values())
    result.sort(key=lambda x: x['month'])
    return result

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
