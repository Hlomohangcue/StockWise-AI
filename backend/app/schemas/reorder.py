"""Response schemas for reorder recommendation endpoints."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class ReorderRecommendationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=False)

    product_id: int
    sku: str
    name: str
    unit: str
    is_active: bool
    tracking_started_at: datetime | None
    as_of: datetime
    window_start: datetime | None
    window_end: datetime | None
    elapsed_tracking_days: Decimal | None
    total_sold_in_window: Decimal | None
    average_daily_demand: Decimal | None
    lead_time_days: int | None
    safety_stock: int | None
    configured_reorder_level: int | None
    calculated_reorder_point: Decimal | None
    effective_reorder_point: Decimal | None
    on_hand: Decimal
    target_stock_level: Decimal | None
    suggested_quantity: Decimal | None
    actionable: bool
    reason: str | None


class ReorderListResponse(BaseModel):
    items: list[ReorderRecommendationResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_previous: bool
    as_of: datetime
