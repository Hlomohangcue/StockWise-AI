"""Version 1 inventory movement endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from backend.app.api.v1.auth import get_current_principal, require_owner_mutation_principal
from backend.app.database import get_db
from backend.app.schemas.inventory import (
    InventoryBalanceResponse,
    InventoryOperationResponse,
    StockAdjustmentRequest,
    StockMovementListResponse,
    StockMovementRequest,
)
from backend.app.services.inventory import (
    InsufficientStockError,
    InventoryActorRequiredError,
    InventoryBusyError,
    InventoryTransactionConflictError,
    ProductNotFoundError,
    adjust_stock,
    get_balance,
    issue_stock,
    list_movements,
    list_product_movements,
    receive_stock,
)
from backend.app.services.authentication import AuthenticatedPrincipal


router = APIRouter(
    prefix="/inventory",
    tags=["Inventory"],
)


def _operation_response(result) -> InventoryOperationResponse:
    return InventoryOperationResponse(
        balance=InventoryBalanceResponse(
            product_id=result.product.id,
            sku=result.product.sku,
            name=result.product.name,
            unit=result.product.unit,
            quantity_on_hand=result.quantity_on_hand,
        ),
        movement=result.movement,
    )


def _raise_not_found() -> None:
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")


def _raise_inventory_conflict() -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Inventory is being updated or the requested stock is unavailable. Retry the operation.",
    )


def _raise_actor_required_conflict() -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Inventory movement actor could not be recorded. Retry the operation.",
    )


@router.post(
    "/receive",
    response_model=InventoryOperationResponse,
    status_code=status.HTTP_201_CREATED,
    description="Receive stock for any existing product, including inactive products.",
)
def receive_inventory(
    data: StockMovementRequest,
    principal: AuthenticatedPrincipal = Depends(require_owner_mutation_principal),
    session: Session = Depends(get_db),
):
    try:
        result = receive_stock(
            session,
            product_id=data.product_id,
            quantity=data.quantity,
            reason=data.reason,
            reference=data.reference,
            actor_user_id=principal.user_id,
        )
    except ProductNotFoundError:
        _raise_not_found()
    except InventoryActorRequiredError:
        _raise_actor_required_conflict()
    except (InventoryBusyError, InventoryTransactionConflictError):
        _raise_inventory_conflict()
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    return _operation_response(result)


@router.post(
    "/issue",
    response_model=InventoryOperationResponse,
    status_code=status.HTTP_201_CREATED,
    description="Issue stock for any existing product, including inactive products.",
)
def issue_inventory(
    data: StockMovementRequest,
    principal: AuthenticatedPrincipal = Depends(require_owner_mutation_principal),
    session: Session = Depends(get_db),
):
    try:
        result = issue_stock(
            session,
            product_id=data.product_id,
            quantity=data.quantity,
            reason=data.reason,
            reference=data.reference,
            actor_user_id=principal.user_id,
        )
    except ProductNotFoundError:
        _raise_not_found()
    except InventoryActorRequiredError:
        _raise_actor_required_conflict()
    except InsufficientStockError:
        _raise_inventory_conflict()
    except (InventoryBusyError, InventoryTransactionConflictError):
        _raise_inventory_conflict()
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    return _operation_response(result)


@router.post(
    "/adjustments",
    response_model=InventoryOperationResponse,
    status_code=status.HTTP_201_CREATED,
    description=(
        "Set a target stock quantity. The movement quantity is the positive magnitude; "
        "before/after balances indicate increase or decrease. Works for inactive products."
    ),
)
def adjust_inventory(
    data: StockAdjustmentRequest,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(require_owner_mutation_principal),
    session: Session = Depends(get_db),
):
    try:
        result = adjust_stock(
            session,
            product_id=data.product_id,
            target_quantity=data.target_quantity,
            reason=data.reason,
            reference=data.reference,
            actor_user_id=principal.user_id,
        )
    except ProductNotFoundError:
        _raise_not_found()
    except InventoryActorRequiredError:
        _raise_actor_required_conflict()
    except (InventoryBusyError, InventoryTransactionConflictError):
        _raise_inventory_conflict()
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    if result.movement is None:
        response.status_code = status.HTTP_200_OK
    return _operation_response(result)


@router.get("/{product_id}/balance", response_model=InventoryBalanceResponse)
def retrieve_inventory_balance(
    product_id: int,
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db),
):
    try:
        result = get_balance(session, product_id)
    except ProductNotFoundError:
        _raise_not_found()
    return InventoryBalanceResponse(
        product_id=result.product.id,
        sku=result.product.sku,
        name=result.product.name,
        unit=result.product.unit,
        quantity_on_hand=result.quantity_on_hand,
    )


@router.get("/movements", response_model=StockMovementListResponse)
def retrieve_all_movements(
    product_id: int | None = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db),
):
    try:
        movement_page = list_movements(
            session,
            page=page,
            page_size=page_size,
            product_id=product_id,
        )
    except ProductNotFoundError:
        _raise_not_found()
    return _movement_list_response(movement_page, page, page_size)


@router.get("/{product_id}/movements", response_model=StockMovementListResponse)
def retrieve_product_movements(
    product_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db),
):
    try:
        movement_page = list_product_movements(
            session,
            product_id=product_id,
            page=page,
            page_size=page_size,
        )
    except ProductNotFoundError:
        _raise_not_found()
    return _movement_list_response(movement_page, page, page_size)


def _movement_list_response(page, page_number: int, page_limit: int) -> StockMovementListResponse:
    return StockMovementListResponse(
        items=page.items,
        total=page.total,
        page=page_number,
        page_size=page_limit,
        total_pages=page.total_pages,
        has_next=page_number < page.total_pages,
        has_previous=page_number > 1 and page.total_pages > 0,
    )
