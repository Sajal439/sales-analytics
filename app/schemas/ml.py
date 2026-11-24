"""Pydantic schemas for Machine Learning prediction & training endpoints."""

from datetime import date
from pydantic import BaseModel


class MLPredictionPoint(BaseModel):
    """Predicted sales revenue for a single future day."""
    date: date
    day_name: str = ""
    predicted_revenue: float
    lower_bound: float
    upper_bound: float
    change_vs_prior: float = 0.0
    day_type: str = "Regular"


class MLModelMetrics(BaseModel):
    """Test set validation metrics."""
    r2_score: float
    mae: float
    rmse: float
    mape: float


class MLPredictResponse(BaseModel):
    """Response containing future predictions, metrics, and natural language summary."""
    model_type: str
    horizon_days: int
    trained_at: str
    metrics: MLModelMetrics
    top_feature_importances: dict[str, float]
    total_projected_revenue: float = 0.0
    avg_daily_revenue: float = 0.0
    growth_vs_prior_pct: float = 0.0
    peak_day: str = ""
    peak_revenue: float = 0.0
    lowest_day: str = ""
    lowest_revenue: float = 0.0
    weekend_lift_pct: float = 0.0
    executive_summary: str = ""
    predictions: list[MLPredictionPoint]


class MLTrainResponse(BaseModel):
    """Response returned when model training is triggered."""
    status: str
    model_type: str
    trained_at: str
    train_samples: int
    test_samples: int
    metrics: MLModelMetrics
    top_feature_importances: dict[str, float]


class MLModelInfoResponse(BaseModel):
    """Current model status and metadata."""
    is_trained: bool
    model_type: str | None = None
    trained_at: str | None = None
    metrics: MLModelMetrics | None = None
    top_feature_importances: dict[str, float] | None = None


class ProductStockItem(BaseModel):
    """Stock recommendation and replenishment order for an individual product."""
    product_id: int
    product_name: str
    sku: str
    category: str
    unit_price: float
    daily_velocity: float
    expected_demand_units: int
    safety_stock_units: int
    recommended_stock_units: int
    current_stock: int
    net_reorder_units: int
    reorder_cost: float
    inventory_value: float
    urgency: str
    action_badge: str
    estimated_cost: float = 0.0


class ProductStockResponse(BaseModel):
    """Aggregate stock and inventory replenishment recommendations."""
    horizon_days: int
    total_recommended_units: int
    total_on_hand_units: int
    total_net_reorder_units: int
    total_reorder_capital: float
    total_inventory_value: float
    critical_reorder_count: int
    adequate_stock_count: int
    dead_stock_count: int
    total_capital_required: float = 0.0
    high_priority_reorder_count: int = 0
    items: list[ProductStockItem]


class UpdateStockRequest(BaseModel):
    """Payload to adjust product on-hand inventory."""
    current_stock: int
