"""Owner-only staff account lifecycle routes."""

from collections.abc import Callable
from math import ceil

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.api.v1.auth import (
    clear_session_cookie,
    require_owner_mutation_principal,
    require_owner_principal,
)
from backend.app.schemas.staff import (
    OwnershipTransferRequest,
    StaffAccountResponse,
    StaffCreateRequest,
    StaffListResponse,
    StaffStatusRequest,
)
from backend.app.security.config import get_auth_settings
from backend.app.security.sessions import utc_now_naive
from backend.app.services.authentication import AuthenticatedPrincipal
from backend.app.services.ownership import (
    InvalidOwnerTransferPasswordError,
    OwnerNoLongerAvailableError,
    OwnershipTransferTransactionError,
    TransferTargetUnavailableError,
    transfer_ownership,
)
from backend.app.services.ownership_rate_limit import (
    ATTEMPT_WINDOW,
    OwnershipTransferRateLimitUnavailableError,
    record_ownership_transfer_attempt,
)
from backend.app.services.staff import (
    DuplicateStaffEmailError,
    InvalidStaffEmailError,
    StaffCredentialError,
    StaffLifecycleError,
    StaffNotFoundError,
    create_staff_account,
    get_staff_account,
    list_staff_accounts,
    set_staff_active,
)


router = APIRouter(prefix="/users", tags=["Staff accounts"])


def get_staff_session_factory() -> Callable[[], Session]:
    """Use short-lived auth sessions for owner-managed account operations."""
    from backend.app.database import SessionLocal

    return SessionLocal


@router.get("", response_model=StaffListResponse)
def list_staff(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    _owner: AuthenticatedPrincipal = Depends(require_owner_principal),
    session_factory: Callable[[], Session] = Depends(get_staff_session_factory),
) -> StaffListResponse:
    try:
        with session_factory() as session:
            result = list_staff_accounts(session, page=page, page_size=page_size)
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Staff records are temporarily unavailable.") from None
    return StaffListResponse(
        items=[StaffAccountResponse.model_validate(item) for item in result.items],
        total=result.total,
        page=page,
        page_size=page_size,
        total_pages=ceil(result.total / page_size) if result.total else 0,
    )


@router.post("", response_model=StaffAccountResponse, status_code=status.HTTP_201_CREATED)
def create_staff(
    data: StaffCreateRequest,
    _owner: AuthenticatedPrincipal = Depends(require_owner_mutation_principal),
    session_factory: Callable[[], Session] = Depends(get_staff_session_factory),
) -> StaffAccountResponse:
    try:
        with session_factory() as session:
            account = create_staff_account(
                session,
                email=data.email,
                initial_password=data.initial_password,
                must_change_password=data.must_change_password,
            )
    except InvalidStaffEmailError:
        raise HTTPException(status_code=422, detail="A valid email address is required.") from None
    except StaffCredentialError:
        raise HTTPException(status_code=422, detail="Initial password does not meet the password policy.") from None
    except DuplicateStaffEmailError:
        raise HTTPException(status_code=409, detail="Email address is already in use.") from None
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Staff account could not be created.") from None
    except StaffLifecycleError:
        raise HTTPException(status_code=409, detail="Staff account could not be created.") from None
    return StaffAccountResponse.model_validate(account)


@router.get("/{user_id}", response_model=StaffAccountResponse)
def staff_detail(
    user_id: int,
    _owner: AuthenticatedPrincipal = Depends(require_owner_principal),
    session_factory: Callable[[], Session] = Depends(get_staff_session_factory),
) -> StaffAccountResponse:
    try:
        with session_factory() as session:
            account = get_staff_account(session, user_id)
    except StaffNotFoundError:
        raise HTTPException(status_code=404, detail="Staff account not found.") from None
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Staff records are temporarily unavailable.") from None
    return StaffAccountResponse.model_validate(account)


@router.patch("/{user_id}/status", response_model=StaffAccountResponse)
def update_staff_status(
    user_id: int,
    data: StaffStatusRequest,
    _owner: AuthenticatedPrincipal = Depends(require_owner_mutation_principal),
    session_factory: Callable[[], Session] = Depends(get_staff_session_factory),
) -> StaffAccountResponse:
    try:
        with session_factory() as session:
            account = set_staff_active(
                session,
                user_id=user_id,
                is_active=data.is_active,
                now=utc_now_naive(),
            )
    except StaffNotFoundError:
        raise HTTPException(status_code=404, detail="Staff account not found.") from None
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Staff account status could not be updated.") from None
    except StaffLifecycleError:
        raise HTTPException(status_code=409, detail="Staff account status could not be updated.") from None
    return StaffAccountResponse.model_validate(account)


@router.post("/transfer-ownership", status_code=status.HTTP_204_NO_CONTENT)
def transfer_installation_ownership(
    data: OwnershipTransferRequest,
    request: Request,
    response: Response,
    _owner: AuthenticatedPrincipal = Depends(require_owner_mutation_principal),
    session_factory: Callable[[], Session] = Depends(get_staff_session_factory),
) -> Response:
    peer = request.client.host if request.client else "unknown"
    try:
        with session_factory() as session:
            if not record_ownership_transfer_attempt(
                session,
                owner_user_id=_owner.user_id,
                peer_address=peer,
            ):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many authentication attempts. Try again later.",
                    headers={
                        "Retry-After": str(int(ATTEMPT_WINDOW.total_seconds()))
                    },
                )
            transfer_ownership(
                session,
                current_owner_id=_owner.user_id,
                target_user_id=data.target_user_id,
                current_password=data.current_password,
            )
    except InvalidOwnerTransferPasswordError:
        raise HTTPException(
            status_code=401, detail="Current password is incorrect."
        ) from None
    except OwnerNoLongerAvailableError:
        raise HTTPException(status_code=403, detail="Owner access is required.") from None
    except TransferTargetUnavailableError:
        raise HTTPException(
            status_code=404, detail="Eligible staff account not found."
        ) from None
    except OwnershipTransferTransactionError:
        raise HTTPException(
            status_code=409, detail="Ownership transfer could not be completed."
        ) from None
    except OwnershipTransferRateLimitUnavailableError:
        raise HTTPException(
            status_code=503, detail="Ownership transfer is temporarily unavailable."
        ) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503, detail="Ownership transfer is temporarily unavailable."
        ) from None

    clear_session_cookie(response, get_auth_settings())
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
