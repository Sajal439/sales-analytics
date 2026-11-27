"""Tests for Machine Learning forecasting and training endpoints."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.models.category import Category
from app.models.product import Product
from app.models.sale import Sale


@pytest.fixture(autouse=True)
def isolate_test_model_file(monkeypatch, tmp_path):
    """Ensure pytest tests never overwrite the development/demo model file on disk."""
    test_file = tmp_path / "test_sales_ml_model.joblib"
    monkeypatch.setattr("app.services.ml_prediction.MODEL_FILE", test_file)
    yield


@pytest.fixture()
def ml_db(db, test_user):
    """Seed sufficient historical data (60 days) to train the ML model."""
    tenant_id = test_user["user_id"]
    cat = Category(name="MLCategory", tenant_id=tenant_id)
    db.add(cat)
    db.flush()

    prod = Product(
        name="MLProduct",
        sku="ML-001",
        category_id=cat.id,
        tenant_id=tenant_id,
        unit_price=50.0,
    )
    db.add(prod)
    db.flush()

    now = datetime.now(timezone.utc)
    # Seed 60 consecutive days of sales
    for i in range(60):
        sale_dt = now - timedelta(days=60 - i)
        # Add a slight weekend multiplier so the model learns weekday vs weekend patterns
        qty = 4 if sale_dt.weekday() >= 5 else 2
        amount = qty * 50.0

        db.add(
            Sale(
                product_id=prod.id,
                tenant_id=tenant_id,
                quantity=qty,
                total_amount=amount,
                region="North",
                sale_date=sale_dt,
            )
        )
    db.commit()
    return db


class TestMLEndpoints:
    def test_ml_train_success(self, client: TestClient, auth_headers: dict, ml_db):
        """Training endpoint trains model on chronological split and returns metrics."""
        response = client.post("/ml/train?test_days=14", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "model_type" in data
        assert "metrics" in data
        assert "r2_score" in data["metrics"]
        assert "mae" in data["metrics"]
        assert "top_feature_importances" in data
        assert len(data["top_feature_importances"]) > 0

    def test_ml_predict_success(self, client: TestClient, auth_headers: dict, ml_db):
        """Prediction endpoint returns future horizon with valid confidence intervals."""
        # Ensure model is trained first
        client.post("/ml/train?test_days=14", headers=auth_headers)

        response = client.get("/ml/predict?horizon_days=7", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["horizon_days"] == 7
        assert len(data["predictions"]) == 7

        for pt in data["predictions"]:
            assert pt["predicted_revenue"] >= 0
            assert pt["upper_bound"] >= pt["lower_bound"]

    def test_ml_model_info(self, client: TestClient, auth_headers: dict, ml_db):
        """Model info endpoint returns current model metadata."""
        client.post("/ml/train?test_days=14", headers=auth_headers)

        response = client.get("/ml/model-info", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["is_trained"] is True
        assert data["model_type"] is not None
        assert "mae" in data["metrics"]

    def test_ml_stock_recommendations(self, client: TestClient, auth_headers: dict, ml_db):
        """Stock recommendation endpoint returns product-level inventory suggestions accounting for on-hand stock."""
        response = client.get("/ml/stock-recommendations?horizon_days=14", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["horizon_days"] == 14
        assert "items" in data
        assert "total_on_hand_units" in data
        assert "total_net_reorder_units" in data
        assert len(data["items"]) >= 1

        item = data["items"][0]
        assert "recommended_stock_units" in item
        assert "safety_stock_units" in item
        assert "current_stock" in item
        assert "net_reorder_units" in item
        assert "reorder_cost" in item
        assert "action_badge" in item
        assert item["recommended_stock_units"] >= item["expected_demand_units"]
        expected_net = max(0, item["recommended_stock_units"] - item["current_stock"])
        assert item["net_reorder_units"] == expected_net

    def test_ml_update_stock(self, client: TestClient, auth_headers: dict, ml_db):
        """Product on-hand stock can be adjusted and affects net reorder quantities."""
        # Get current items
        res = client.get("/ml/stock-recommendations?horizon_days=14", headers=auth_headers)
        item = res.json()["items"][0]
        prod_id = item["product_id"]

        # Update stock to 150 units (surplus)
        update_res = client.put(
            f"/ml/update-stock/{prod_id}",
            json={"current_stock": 150},
            headers=auth_headers,
        )
        assert update_res.status_code == 200
        assert update_res.json()["current_stock"] == 150

        # Verify net reorder becomes 0
        new_res = client.get("/ml/stock-recommendations?horizon_days=14", headers=auth_headers)
        updated_item = next(it for it in new_res.json()["items"] if it["product_id"] == prod_id)
        assert updated_item["current_stock"] == 150
        assert updated_item["net_reorder_units"] == 0

    def test_ml_update_stock_validation(self, client: TestClient, auth_headers: dict, ml_db):
        """Negative stock rejected with 400."""
        res = client.put("/ml/update-stock/1", json={"current_stock": -5}, headers=auth_headers)
        assert res.status_code == 400

    def test_ml_requires_auth(self, client: TestClient):
        """All ML endpoints require authentication."""
        assert client.get("/ml/predict").status_code == 401
        assert client.post("/ml/train").status_code == 401
        assert client.get("/ml/model-info").status_code == 401
        assert client.get("/ml/stock-recommendations").status_code == 401
        assert client.put("/ml/update-stock/1", json={"current_stock": 10}).status_code == 401
