"""Version 1 reorder recommendation endpoints.

Both owner and staff may read these routes.  All calculations are
deterministic and read-only; no business records are mutated here.
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.api.v1.auth import get_current_principal
from backend.app.database import get_db
from backend.app.models import Product
from backend.app.schemas.reorder import ReorderListResponse, ReorderRecommendationResponse
from backend.app.services.authentication import AuthenticatedPrincipal
from backend.app.services.reorder import (
    ReorderResult,
    calculate_reorder_bulk,
    calculate_reorder_for_product,
)


router = APIRouter(prefix="/reorder-recommendations", tags=["Reorder"])


def _as_of_now() -> datetime:
    """Return the current server time as naive UTC for use as the as_of anchor."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _result_to_response(result: ReorderResult) -> ReorderRecommendationResponse:
    return ReorderRecommendationResponse(
        product_id=result.product_id,
        sku=result.sku,
        name=result.name,
        unit=result.unit,
        is_active=result.is_active,
        tracking_started_at=result.tracking_started_at,
        as_of=result.as_of,
        window_start=result.window_start,
        window_end=result.window_end,
        elapsed_tracking_days=result.elapsed_tracking_days,
        total_sold_in_window=result.total_sold_in_window,
        average_daily_demand=result.average_daily_demand,
        lead_time_days=result.lead_time_days,
        safety_stock=result.safety_stock,
        configured_reorder_level=result.configured_reorder_level,
        calculated_reorder_point=result.calculated_reorder_point,
        effective_reorder_point=result.effective_reorder_point,
        on_hand=result.on_hand,
        target_stock_level=result.target_stock_level,
        suggested_quantity=result.suggested_quantity,
        actionable=result.actionable,
        reason=result.reason,
    )


@router.get("", response_model=ReorderListResponse)
def list_reorder_recommendations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db),
) -> ReorderListResponse:
    """Return paginated reorder recommendations for all products.

    Uses bulk queries (no N+1).  Results are ordered by product ID for
    stable pagination.  One consistent ``as_of`` timestamp is used for the
    entire request.
    """
    as_of = _as_of_now()

    total = session.scalar(select(func.count()).select_from(Product)) or 0
    total_pages = ceil(total / page_size) if total else 0

    products = session.scalars(
        select(Product)
        .order_by(Product.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    results = calculate_reorder_bulk(session, list(products), as_of=as_of)

    return ReorderListResponse(
        items=[_result_to_response(r) for r in results],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_previous=page > 1 and total_pages > 0,
        as_of=as_of,
    )


@router.get("/{product_id}", response_model=ReorderRecommendationResponse)
def get_reorder_recommendation(
    product_id: int,
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db),
) -> ReorderRecommendationResponse:
    """Return the reorder recommendation for a single product."""
    as_of = _as_of_now()
    try:
        result = calculate_reorder_for_product(session, product_id, as_of=as_of)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Product not found."
        )
    return _result_to_response(result)
