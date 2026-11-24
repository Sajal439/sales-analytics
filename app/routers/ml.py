"""Machine Learning router — train model, inspect metrics, and predict sales."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_token
from app.models.product import Product
from app.schemas.ml import (
    MLModelInfoResponse,
    MLPredictResponse,
    MLTrainResponse,
    ProductStockResponse,
    UpdateStockRequest,
)
from app.services.ml_prediction import (
    get_model_metadata,
    get_product_stock_recommendations,
    predict_sales_ml,
    train_sales_model,
)

router = APIRouter(
    prefix="/ml",
    tags=["Machine Learning"],
    dependencies=[Depends(decode_token)],
)


@router.post(
    "/train",
    response_model=MLTrainResponse,
    summary="Train or retrain ML sales forecasting model",
    description=(
        "Extracts lag and rolling statistics features from historical sales, "
        "performs a chronological train/test split, trains candidate ensemble models "
        "(Random Forest & Gradient Boosting), evaluates validation metrics (MAE, RMSE, R2, MAPE), "
        "and saves the winning model artifact."
    ),
)
def train_model(
    test_days: int = Query(30, ge=7, le=90, description="Holdout evaluation period in days"),
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
) -> MLTrainResponse:
    try:
        result = train_sales_model(db, tenant_id, test_days=test_days)
        return MLTrainResponse(**result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Training failed: {exc}")


@router.get(
    "/predict",
    response_model=MLPredictResponse,
    summary="Multi-step ML demand forecast with confidence intervals",
    description=(
        "Uses the trained Machine Learning model and autoregressive feedback loops "
        "to forecast daily sales revenue for the next N days. Includes 95% confidence intervals "
        "and top feature importances."
    ),
)
def predict_sales(
    horizon_days: int = Query(14, ge=1, le=60, description="Number of future days to forecast"),
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
) -> MLPredictResponse:
    try:
        result = predict_sales_ml(db, tenant_id, horizon_days=horizon_days)
        return MLPredictResponse(**result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Prediction failed: {exc}")


@router.get(
    "/model-info",
    response_model=MLModelInfoResponse,
    summary="Inspect current ML model status, metrics, and feature importances",
    description="Returns metadata about the active ML model, including test set R2, MAE, and top feature weights.",
)
def get_info(tenant_id: int = Depends(decode_token)) -> MLModelInfoResponse:
    return MLModelInfoResponse(**get_model_metadata())


@router.get(
    "/stock-recommendations",
    response_model=ProductStockResponse,
    summary="Predict product stock requirements and safety buffer",
    description=(
        "Uses historical sales velocity and statistical variance to forecast how much stock "
        "the seller should keep for each product over the planning horizon, including a 95% "
        "service level safety buffer to prevent stockouts."
    ),
)
def get_stock_recommendations(
    horizon_days: int = Query(14, ge=1, le=90, description="Planning horizon in days"),
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
) -> ProductStockResponse:
    try:
        result = get_product_stock_recommendations(db, tenant_id, horizon_days=horizon_days)
        return ProductStockResponse(**result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Stock recommendation failed: {exc}")


@router.put(
    "/update-stock/{product_id}",
    summary="Update current on-hand stock for an inventory product",
    description="Adjusts on-hand physical stock quantity in the database to recalibrate net reorder calculations.",
)
def update_product_stock(
    product_id: int,
    payload: UpdateStockRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
) -> dict:
    if payload.current_stock < 0:
        raise HTTPException(status_code=400, detail="Stock cannot be negative")

    product = (
        db.query(Product)
        .filter(Product.id == product_id, Product.tenant_id == tenant_id)
        .first()
    )
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    product.current_stock = payload.current_stock
    db.commit()
    db.refresh(product)

    return {
        "status": "success",
        "product_id": product.id,
        "sku": product.sku,
        "current_stock": product.current_stock,
        "message": f"Updated {product.name} on-hand stock to {product.current_stock} units.",
    }

