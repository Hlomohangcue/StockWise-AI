from fastapi import FastAPI

from backend.app.database import engine

from backend.app.api.v1.products import router as products_router
from backend.app.api.v1.inventory import router as inventory_router
from backend.app.api.v1.sales import router as sales_router


app = FastAPI(
    title="StockWise AI API",
    description="Inventory and procurement management API for African SMEs.",
    version="0.1.0",
)
app.include_router(products_router, prefix="/api/v1")
app.include_router(inventory_router, prefix="/api/v1")
app.include_router(sales_router, prefix="/api/v1")


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    """Return the API health status."""
    return {
        "status": "ok",
        "service": "stockwise-api",
    }
