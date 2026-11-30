"""Local login, current-session identity, and logout endpoints."""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.schemas.auth import (
    AuthenticatedUserResponse,
    LoginRequest,
    StaffPasswordChangeRequest,
)
from backend.app.security.config import AuthSettings, get_auth_settings
from backend.app.security.rate_limit import login_rate_limiter
from backend.app.security.sessions import SESSION_COOKIE_MAX_AGE
from backend.app.services.authentication import (
    AuthenticatedPrincipal,
    InvalidCredentialsError,
    InvalidCurrentPasswordError,
    InvalidSessionError,
    PasswordChangeError,
    PasswordConfirmationError,
    PasswordPolicyError,
    StaffAccountUnavailableError,
    change_staff_password,
    login as authenticate_credentials,
    normalize_login_email,
    revoke_session,
    validate_session,
)


router = APIRouter(prefix="/auth", tags=["Authentication"])
GENERIC_LOGIN_FAILURE = "Email or password is incorrect."
GENERIC_SESSION_FAILURE = "Authentication is required."


def get_auth_session_factory() -> Callable[[], Session]:
    """Provide the auth-only session factory, independently of business sessions."""
    from backend.app.database import SessionLocal

    return SessionLocal


def _auth_settings() -> AuthSettings:
    try:
        return get_auth_settings()
    except ValidationError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured.",
        ) from None


def _validate_origin(request: Request, settings: AuthSettings) -> None:
    if not settings.trusted_origins:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication origin policy is not configured.",
        )
    if settings.secure_cookies and (
        request.url.scheme != "https"
        or any(not origin.startswith("https://") for origin in settings.trusted_origins)
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Production authentication requires HTTPS and HTTPS trusted origins.",
        )
    origin = request.headers.get("origin", "").strip().rstrip("/")
    if not origin or origin not in settings.trusted_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed.",
        )
    fetch_site = request.headers.get("sec-fetch-site", "").lower()
    if fetch_site == "cross-site":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed.",
        )


def get_current_principal(
    request: Request,
    session_factory: Callable[[], Session] = Depends(get_auth_session_factory),
) -> AuthenticatedPrincipal:
    """Validate a non-temporary session; temporary credentials are gated here."""
    principal = _load_principal(request, session_factory)
    if principal.must_change_password:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password change required before normal application access.",
        )
    return principal


def get_password_change_principal(
    request: Request,
    session_factory: Callable[[], Session] = Depends(get_auth_session_factory),
) -> AuthenticatedPrincipal:
    """Validate a session while allowing the limited password-change operation."""
    _validate_origin(request, _auth_settings())
    return _load_principal(request, session_factory)


def _load_principal(
    request: Request,
    session_factory: Callable[[], Session],
) -> AuthenticatedPrincipal:
    """Load the immutable principal and close the auth session before returning."""
    settings = _auth_settings()
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail=GENERIC_SESSION_FAILURE)
    try:
        with session_factory() as session:
            principal = validate_session(session, token)
    except InvalidSessionError:
        raise HTTPException(status_code=401, detail=GENERIC_SESSION_FAILURE) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503, detail="Authentication is temporarily unavailable."
        ) from None
    return principal


def require_owner_principal(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AuthenticatedPrincipal:
    """Require the installation owner for staff-management operations."""
    if principal.role != "owner":
        raise HTTPException(status_code=403, detail="Owner access is required.")
    return principal


def require_owner_mutation_principal(
    request: Request,
    session_factory: Callable[[], Session] = Depends(get_auth_session_factory),
) -> AuthenticatedPrincipal:
    """Check Origin before touching the session for an owner-only mutation."""
    _validate_origin(request, _auth_settings())
    principal = _load_principal(request, session_factory)
    if principal.must_change_password:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password change required before normal application access.",
        )
    if principal.role != "owner":
        raise HTTPException(status_code=403, detail="Owner access is required.")
    return principal


def _set_session_cookie(response: Response, settings: AuthSettings, token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=SESSION_COOKIE_MAX_AGE,
        path="/",
        secure=settings.secure_cookies,
        httponly=True,
        samesite="lax",
    )


def _clear_session_cookie(response: Response, settings: AuthSettings) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.secure_cookies,
        httponly=True,
        samesite="lax",
    )


@router.post("/login", response_model=AuthenticatedUserResponse)
def login_endpoint(
    data: LoginRequest,
    request: Request,
    response: Response,
    session_factory: Callable[[], Session] = Depends(get_auth_session_factory),
) -> AuthenticatedUserResponse:
    settings = _auth_settings()
    _validate_origin(request, settings)
    normalized_email = normalize_login_email(data.email)
    peer = request.client.host if request.client else "unknown"
    if login_rate_limiter.is_limited(normalized_email, peer):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Try again later.",
            headers={"Retry-After": "900"},
        )

    try:
        with session_factory() as session:
            login_session = authenticate_credentials(
                session,
                email=data.email,
                password=data.password,
            )
    except InvalidCredentialsError:
        login_rate_limiter.record_failure(normalized_email, peer)
        raise HTTPException(status_code=401, detail=GENERIC_LOGIN_FAILURE) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503, detail="Authentication is temporarily unavailable."
        ) from None

    login_rate_limiter.clear_identity(normalized_email, peer)
    _set_session_cookie(response, settings, login_session.token)
    return AuthenticatedUserResponse(
        user_id=login_session.principal.user_id,
        email=login_session.principal.email,
        role=login_session.principal.role,
        must_change_password=login_session.principal.must_change_password,
    )


@router.get("/me", response_model=AuthenticatedUserResponse)
def current_user(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AuthenticatedUserResponse:
    return AuthenticatedUserResponse(
        user_id=principal.user_id,
        email=principal.email,
        role=principal.role,
        must_change_password=principal.must_change_password,
    )


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password_endpoint(
    data: StaffPasswordChangeRequest,
    request: Request,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_password_change_principal),
    session_factory: Callable[[], Session] = Depends(get_auth_session_factory),
) -> Response:
    settings = _auth_settings()
    if principal.role != "staff":
        raise HTTPException(status_code=403, detail="Staff access is required.")
    try:
        with session_factory() as session:
            change_staff_password(
                session,
                user_id=principal.user_id,
                current_password=data.current_password,
                new_password=data.new_password,
                confirmation=data.confirmation,
            )
    except InvalidCurrentPasswordError:
        raise HTTPException(status_code=401, detail="Current password is incorrect.") from None
    except StaffAccountUnavailableError:
        raise HTTPException(status_code=401, detail=GENERIC_SESSION_FAILURE) from None
    except PasswordConfirmationError:
        raise HTTPException(status_code=422, detail="New password confirmation does not match.") from None
    except PasswordPolicyError:
        raise HTTPException(status_code=422, detail="New password does not meet the password policy.") from None
    except PasswordChangeError:
        raise HTTPException(status_code=409, detail="Password change could not be completed.") from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503, detail="Password change is temporarily unavailable."
        ) from None
    _clear_session_cookie(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_endpoint(
    request: Request,
    response: Response,
    session_factory: Callable[[], Session] = Depends(get_auth_session_factory),
) -> Response:
    settings = _auth_settings()
    _validate_origin(request, settings)
    token = request.cookies.get(settings.session_cookie_name)
    try:
        with session_factory() as session:
            revoke_session(session, token)
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Logout is temporarily unavailable.") from None
    _clear_session_cookie(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
