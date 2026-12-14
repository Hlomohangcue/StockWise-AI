from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.app.database import engine

from backend.app.api.v1.products import router as products_router
from backend.app.api.v1.inventory import router as inventory_router
from backend.app.api.v1.sales import router as sales_router
from backend.app.api.v1.auth import router as auth_router
from backend.app.api.v1.users import router as users_router
from backend.app.api.v1.reorder import router as reorder_router


app = FastAPI(
    title="StockWise AI API",
    description="Inventory and procurement management API for African SMEs.",
    version="0.1.0",
)
app.include_router(products_router, prefix="/api/v1")
app.include_router(inventory_router, prefix="/api/v1")
app.include_router(sales_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(reorder_router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def safe_auth_validation_errors(request: Request, exc: RequestValidationError):
    """Avoid echoing submitted credentials in FastAPI's validation details."""
    if request.url.path.startswith(("/api/v1/auth/", "/api/v1/users")):
        return JSONResponse(
            status_code=422,
            content={"detail": "Invalid authentication request."},
        )
    return await request_validation_exception_handler(request, exc)


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    """Return the API health status."""
    return {
        "status": "ok",
        "service": "stockwise-api",
    }
