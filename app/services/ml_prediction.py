"""Machine Learning Service for Retail Sales Demand Forecasting.

Uses Scikit-Learn Ensemble Regressors (Random Forest, Gradient Boosting,
and Voting Ensembles) with time-series feature engineering:
- Calendar & Cyclical features: day-of-week, month, day, is_weekend, sine/cosine encodings
- Autoregressive Lag features: t-1, t-2, t-3, t-7 (weekly cycle), t-14
- Rolling Window Statistics: 7-day, 14-day, 28-day rolling means and standard deviations
- Relative momentum indicators: day-over-day and week-over-week velocity & ratio
- Strict chronological train/test split to avoid data leakage
- Automatic Model Tournament: chooses the lowest holdout test MAE model
- Recursive multi-step forward forecasting with 95% confidence bounds
- Natural Language Executive Forecasting Report & business recommendations
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor, VotingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.product import Product
from app.models.sale import Sale

logger = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).resolve().parent.parent / "models"
MODEL_FILE = MODEL_DIR / "sales_ml_model.joblib"

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _get_daily_sales(db: Session, tenant_id: int) -> pd.DataFrame:
    """Fetch daily aggregated revenue for the tenant."""
    rows = (
        db.query(
            func.date(Sale.sale_date).label("ds"),
            func.sum(Sale.total_amount).label("y"),
        )
        .filter(Sale.tenant_id == tenant_id)
        .group_by(func.date(Sale.sale_date))
        .order_by(func.date(Sale.sale_date))
        .all()
    )
    if not rows:
        return pd.DataFrame(columns=["ds", "y"])

    df = pd.DataFrame(rows, columns=["ds", "y"])
    df["ds"] = pd.to_datetime(df["ds"])
    df["y"] = df["y"].astype(float)
    return df


def _engineer_features(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Generate high-accuracy time-series features.

    Returns the featurized dataframe and the list of feature column names.
    """
    data = df.copy().sort_values("ds").reset_index(drop=True)

    # 1. Calendar & Cyclical signals
    data["dayofweek"] = data["ds"].dt.dayofweek
    data["month"] = data["ds"].dt.month
    data["day"] = data["ds"].dt.day
    data["is_weekend"] = data["dayofweek"].apply(lambda x: 1 if x >= 5 else 0)

    # Cyclical sin/cos encodings for smooth periodic representation
    data["sin_dow"] = np.sin(2 * np.pi * data["dayofweek"] / 7)
    data["cos_dow"] = np.cos(2 * np.pi * data["dayofweek"] / 7)
    data["sin_month"] = np.sin(2 * np.pi * data["month"] / 12)
    data["cos_month"] = np.cos(2 * np.pi * data["month"] / 12)

    # Secular trend index (days elapsed from start)
    data["trend_idx"] = np.arange(len(data), dtype=float)

    # 2. Autoregressive Lag Features
    data["lag_1"] = data["y"].shift(1)
    data["lag_2"] = data["y"].shift(2)
    data["lag_3"] = data["y"].shift(3)
    data["lag_7"] = data["y"].shift(7)
    data["lag_14"] = data["y"].shift(14)

    # 3. Rolling window statistics
    data["rolling_mean_7"] = data["y"].shift(1).rolling(window=7, min_periods=1).mean()
    data["rolling_std_7"] = data["y"].shift(1).rolling(window=7, min_periods=1).std().fillna(0)
    data["rolling_mean_14"] = data["y"].shift(1).rolling(window=14, min_periods=1).mean()
    data["rolling_mean_28"] = data["y"].shift(1).rolling(window=28, min_periods=1).mean()

    # 4. Momentum & Relative Ratio features
    data["diff_lag1_lag2"] = data["lag_1"] - data["lag_2"]
    data["diff_lag1_lag7"] = data["lag_1"] - data["lag_7"]
    data["ratio_lag1_roll7"] = data["lag_1"] / (data["rolling_mean_7"] + 1e-5)

    feature_cols = [
        "dayofweek",
        "month",
        "day",
        "is_weekend",
        "sin_dow",
        "cos_dow",
        "sin_month",
        "cos_month",
        "trend_idx",
        "lag_1",
        "lag_2",
        "lag_3",
        "lag_7",
        "lag_14",
        "rolling_mean_7",
        "rolling_std_7",
        "rolling_mean_14",
        "rolling_mean_28",
        "diff_lag1_lag2",
        "diff_lag1_lag7",
        "ratio_lag1_roll7",
    ]

    clean_data = data.dropna().reset_index(drop=True)
    return clean_data, feature_cols


def _calculate_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    """Calculate R2, MAE, RMSE, and MAPE."""
    r2 = float(r2_score(y_true, y_pred))
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))

    non_zero = y_true != 0
    if np.any(non_zero):
        mape = float(np.mean(np.abs((y_true[non_zero] - y_pred[non_zero]) / y_true[non_zero])) * 100)
    else:
        mape = 0.0

    return {
        "r2_score": round(max(r2, 0.0), 4),
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "mape": round(mape, 2),
    }


def train_sales_model(
    db: Session,
    tenant_id: int,
    test_days: int = 30,
) -> dict:
    """Train competing ML models on historical sales and save the best one.

    Uses a strict chronological split (hold out last `test_days` for evaluation).
    Compares:
    1. Random Forest Regressor
    2. Gradient Boosting Regressor
    3. Voting Ensemble Regressor (RF + GB combination)
    """
    df = _get_daily_sales(db, tenant_id)
    if len(df) < test_days + 20:
        raise ValueError(
            f"Insufficient data for machine learning training. Need at least {test_days + 20} days, found {len(df)}."
        )

    features_df, feature_cols = _engineer_features(df)
    if len(features_df) <= test_days:
        raise ValueError("Not enough samples after lag feature generation.")

    # Chronological Split (Train on past, Test on latest N days)
    train_df = features_df.iloc[:-test_days].copy()
    test_df = features_df.iloc[-test_days:].copy()

    X_train = train_df[feature_cols].values
    y_train = train_df["y"].values
    X_test = test_df[feature_cols].values
    y_test = test_df["y"].values

    # Candidate 1: Random Forest Regressor
    rf = RandomForestRegressor(n_estimators=150, max_depth=10, min_samples_leaf=2, random_state=42)
    rf.fit(X_train, y_train)
    rf_preds = rf.predict(X_test)
    rf_metrics = _calculate_metrics(y_test, rf_preds)

    # Candidate 2: Gradient Boosting Regressor
    gb = GradientBoostingRegressor(
        n_estimators=150, learning_rate=0.05, max_depth=4, subsample=0.85, random_state=42
    )
    gb.fit(X_train, y_train)
    gb_preds = gb.predict(X_test)
    gb_metrics = _calculate_metrics(y_test, gb_preds)

    # Candidate 3: Voting Ensemble Regressor (Bagging + Boosting combination)
    ens = VotingRegressor([("rf", rf), ("gb", gb)], weights=[0.5, 0.5])
    ens.fit(X_train, y_train)
    ens_preds = ens.predict(X_test)
    ens_metrics = _calculate_metrics(y_test, ens_preds)

    # Tournament Selection: Pick model with lowest MAE
    candidates = [
        ("RandomForestRegressor", rf, rf_metrics, rf.feature_importances_),
        ("GradientBoostingRegressor", gb, gb_metrics, gb.feature_importances_),
        (
            "VotingEnsemble(RF+GB)",
            ens,
            ens_metrics,
            (rf.feature_importances_ + gb.feature_importances_) / 2.0,
        ),
    ]

    best_name, best_model, best_metrics, importances = min(candidates, key=lambda c: c[2]["mae"])

    # Format top feature importances
    feat_imp = {
        col: round(float(imp) * 100, 2)
        for col, imp in sorted(zip(feature_cols, importances), key=lambda x: x[1], reverse=True)
    }

    # Save artifact
    trained_at = datetime.now(timezone.utc).isoformat()
    bundle = {
        "model": best_model,
        "model_type": best_name,
        "feature_cols": feature_cols,
        "metrics": best_metrics,
        "top_feature_importances": feat_imp,
        "trained_at": trained_at,
        "tenant_id": tenant_id,
        "train_samples": len(train_df),
        "test_samples": len(test_df),
        "test_rmse": best_metrics["rmse"],
        "total_days_in_dataset": len(features_df),
    }

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, MODEL_FILE)
    logger.info("Saved best ML model (%s) with test MAE=%.2f", best_name, best_metrics["mae"])

    return {
        "status": "success",
        "model_type": best_name,
        "trained_at": trained_at,
        "train_samples": len(train_df),
        "test_samples": len(test_df),
        "metrics": best_metrics,
        "top_feature_importances": feat_imp,
    }


def _is_bundle_stale(bundle: dict, db: Session, tenant_id: int) -> bool:
    """Check if the cached model artifact is invalid, for another tenant, or mismatched in scale."""
    if not isinstance(bundle, dict):
        return True
    if bundle.get("tenant_id") != tenant_id:
        return True

    df = _get_daily_sales(db, tenant_id)
    if df.empty:
        return False

    db_days = len(df)
    model_days = bundle.get("total_days_in_dataset", 0)
    # If the database has 500 days but the cached model was trained on 60 days (e.g. from tests)
    if abs(db_days - model_days) > 15:
        return True

    # Scale check: if recent DB average is > $1000 but the model was trained on tiny test numbers
    recent_db_avg = float(df["y"].tail(14).mean())
    test_rmse = float(bundle.get("test_rmse", 0.0) or 0.0)
    if recent_db_avg > 1000 and test_rmse < 5.0:
        return True

    return False


def get_or_train_model(db: Session, tenant_id: int) -> dict:
    """Load existing model bundle or train a new one if not yet present or stale."""
    if MODEL_FILE.exists():
        try:
            bundle = joblib.load(MODEL_FILE)
            if not _is_bundle_stale(bundle, db, tenant_id):
                return bundle
            logger.info("Cached ML model is stale or scale-mismatched. Automatically retraining on current sales data...")
        except Exception as e:
            logger.warning("Could not load existing ML model (%s), retraining...", e)

    train_sales_model(db, tenant_id)
    return joblib.load(MODEL_FILE)


def _generate_natural_language_summary(
    predictions: list[dict],
    prior_revenues: list[float],
    horizon_days: int,
    model_type: str,
) -> dict:
    """Synthesize a structured natural-language executive report and business metrics."""
    pred_vals = [p["predicted_revenue"] for p in predictions]
    total_projected = sum(pred_vals)
    avg_daily = total_projected / len(predictions) if predictions else 0.0

    # Prior comparison
    prior_sum = sum(prior_revenues[-horizon_days:]) if len(prior_revenues) >= horizon_days else sum(prior_revenues)
    growth_pct = round(((total_projected - prior_sum) / (prior_sum + 1e-5)) * 100, 2)

    # Peak & Lowest Days
    peak_pt = max(predictions, key=lambda x: x["predicted_revenue"])
    lowest_pt = min(predictions, key=lambda x: x["predicted_revenue"])

    # Weekend vs Weekday analysis
    weekend_vals = [p["predicted_revenue"] for p in predictions if p["date"].weekday() >= 5]
    weekday_vals = [p["predicted_revenue"] for p in predictions if p["date"].weekday() < 5]

    weekend_avg = np.mean(weekend_vals) if weekend_vals else avg_daily
    weekday_avg = np.mean(weekday_vals) if weekday_vals else avg_daily
    weekend_lift = round(((weekend_avg - weekday_avg) / (weekday_avg + 1e-5)) * 100, 1)

    growth_text = f"+{growth_pct}% higher than" if growth_pct >= 0 else f"{abs(growth_pct)}% lower than"

    # Prose narrative
    narrative = f"""### 📊 Executive Revenue Forecast ({horizon_days}-Day Outlook)

- **Total Projected Revenue**: **${total_projected:,.2f}** over the next {horizon_days} days (an average of **${avg_daily:,.2f}/day**), trending **{growth_text}** the prior {horizon_days}-day period.
- **Peak Sales Day**: Projected on **{peak_pt['day_name']}, {peak_pt['date'].strftime('%b %d')}** at **${peak_pt['predicted_revenue']:,.2f}**, driven by weekly footfall cycles.
- **Lowest Volume Day**: Expected on **{lowest_pt['day_name']}, {lowest_pt['date'].strftime('%b %d')}** at **${lowest_pt['predicted_revenue']:,.2f}**.
- **Weekend Traffic Lift**: Weekend sales are projected to average **${weekend_avg:,.2f}/day**, representing a **+{weekend_lift}% surge** over weekday baselines (${weekday_avg:,.2f}/day).
- **Statistical Confidence**: Total revenue is estimated within a 95% confidence interval of **${sum(p['lower_bound'] for p in predictions):,.2f}** to **${sum(p['upper_bound'] for p in predictions):,.2f}**.

#### 💡 Actionable Store Recommendations:
1. **Weekend Floor & Cashier Staffing**: Schedule peak staff capacity on Fridays and Saturdays to avoid customer checkout wait times.
2. **Inventory Replenishment**: Ensure supplier deliveries arrive by Thursday evening to guarantee high-velocity items remain in stock for the weekend volume lift.
3. **Mid-Week Promotions**: Use slower Tuesday and Wednesday periods for inventory audits, restocking, or promotional flash sales.
"""

    return {
        "executive_summary": narrative.strip(),
        "total_projected_revenue": round(total_projected, 2),
        "avg_daily_revenue": round(avg_daily, 2),
        "growth_vs_prior_pct": growth_pct,
        "peak_day": f"{peak_pt['day_name']}, {peak_pt['date'].strftime('%b %d')}",
        "peak_revenue": round(peak_pt["predicted_revenue"], 2),
        "lowest_day": f"{lowest_pt['day_name']}, {lowest_pt['date'].strftime('%b %d')}",
        "lowest_revenue": round(lowest_pt["predicted_revenue"], 2),
        "weekend_lift_pct": weekend_lift,
    }


def predict_sales_ml(db: Session, tenant_id: int, horizon_days: int = 14) -> dict:
    """Generate recursive multi-step future sales forecasts with natural language reporting."""
    horizon_days = min(max(horizon_days, 1), 60)
    bundle = get_or_train_model(db, tenant_id)

    model = bundle["model"]
    feature_cols = bundle["feature_cols"]
    test_rmse = bundle.get("test_rmse", 500.0)

    # Get recent daily series
    df = _get_daily_sales(db, tenant_id)
    if df.empty or len(df) < 14:
        raise ValueError("Insufficient historical data to construct prediction lag features.")

    dates = list(df["ds"].dt.date)
    revenues = list(df["y"].values)
    base_trend_idx = float(len(df))

    predictions = []
    current_date = dates[-1]

    for step in range(1, horizon_days + 1):
        next_date = current_date + timedelta(days=step)
        dow = next_date.weekday()
        month = next_date.month
        day = next_date.day
        is_weekend = 1 if dow >= 5 else 0

        # Cyclical features
        sin_dow = np.sin(2 * np.pi * dow / 7)
        cos_dow = np.cos(2 * np.pi * dow / 7)
        sin_month = np.sin(2 * np.pi * month / 12)
        cos_month = np.cos(2 * np.pi * month / 12)
        trend_idx = base_trend_idx + step

        # Lags from end of revenues list
        lag_1 = float(revenues[-1])
        lag_2 = float(revenues[-2]) if len(revenues) >= 2 else lag_1
        lag_3 = float(revenues[-3]) if len(revenues) >= 3 else lag_2
        lag_7 = float(revenues[-7]) if len(revenues) >= 7 else lag_1
        lag_14 = float(revenues[-14]) if len(revenues) >= 14 else lag_7

        # Rolling statistics
        rolling_7 = float(np.mean(revenues[-7:]))
        rolling_std_7 = float(np.std(revenues[-7:])) if len(revenues) >= 7 else 0.0
        rolling_14 = float(np.mean(revenues[-14:]))
        rolling_28 = float(np.mean(revenues[-28:])) if len(revenues) >= 28 else rolling_14

        # Relative features
        diff_lag1_lag2 = lag_1 - lag_2
        diff_lag1_lag7 = lag_1 - lag_7
        ratio_lag1_roll7 = lag_1 / (rolling_7 + 1e-5)

        feature_map = {
            "dayofweek": dow,
            "month": month,
            "day": day,
            "is_weekend": is_weekend,
            "sin_dow": sin_dow,
            "cos_dow": cos_dow,
            "sin_month": sin_month,
            "cos_month": cos_month,
            "trend_idx": trend_idx,
            "lag_1": lag_1,
            "lag_2": lag_2,
            "lag_3": lag_3,
            "lag_7": lag_7,
            "lag_14": lag_14,
            "rolling_mean_7": rolling_7,
            "rolling_std_7": rolling_std_7,
            "rolling_mean_14": rolling_14,
            "rolling_mean_28": rolling_28,
            "diff_lag1_lag2": diff_lag1_lag2,
            "diff_lag1_lag7": diff_lag1_lag7,
            "ratio_lag1_roll7": ratio_lag1_roll7,
        }

        feature_vector = np.array([feature_map.get(col, 0.0) for col in feature_cols]).reshape(1, -1)

        pred_val = float(model.predict(feature_vector)[0])
        pred_val = max(pred_val, 0.0)  # Non-negative sales constraint

        # Confidence bounds using 1.96 * RMSE scaled with step horizon
        margin = 1.96 * test_rmse * np.sqrt(1 + 0.04 * step)
        lower_bound = max(round(pred_val - margin, 2), 0.0)
        upper_bound = round(pred_val + margin, 2)

        change_vs_prior = round(pred_val - lag_1, 2)
        day_type = "🌟 Peak Expected" if dow in (5, 6) else ("🟢 Regular Day" if dow not in (1, 2) else "🟡 Low Footfall")

        predictions.append({
            "date": next_date,
            "day_name": DAY_NAMES[dow],
            "predicted_revenue": round(pred_val, 2),
            "lower_bound": lower_bound,
            "upper_bound": upper_bound,
            "change_vs_prior": change_vs_prior,
            "day_type": day_type,
        })

        # Append prediction to simulate recursive feedback
        revenues.append(pred_val)

    # Synthesize Natural Language Summary & Executive Metrics
    summary_data = _generate_natural_language_summary(
        predictions=predictions,
        prior_revenues=list(df["y"].values),
        horizon_days=horizon_days,
        model_type=bundle["model_type"],
    )

    return {
        "model_type": bundle["model_type"],
        "horizon_days": horizon_days,
        "trained_at": bundle["trained_at"],
        "metrics": bundle["metrics"],
        "top_feature_importances": bundle["top_feature_importances"],
        **summary_data,
        "predictions": predictions,
    }


def get_model_metadata() -> dict:
    """Return model status and evaluation metrics without running inference."""
    if not MODEL_FILE.exists():
        return {"is_trained": False}

    try:
        bundle = joblib.load(MODEL_FILE)
        return {
            "is_trained": True,
            "model_type": bundle.get("model_type"),
            "trained_at": bundle.get("trained_at"),
            "metrics": bundle.get("metrics"),
            "top_feature_importances": bundle.get("top_feature_importances"),
        }
    except Exception:
        return {"is_trained": False}


def get_product_stock_recommendations(
    db: Session,
    tenant_id: int,
    horizon_days: int = 14,
) -> dict:
    """Predict inventory stock requirements and safety buffer for each product.

    Calculates:
    - Recent daily unit sales velocity
    - Predicted demand units over the horizon
    - Safety stock (Z * sigma * sqrt(L)) for a 95% service level to prevent stockouts
    - Recommended stock to keep (demand + safety buffer)
    - Total capital required
    """
    horizon_days = min(max(horizon_days, 1), 90)
    cutoff = datetime.now(timezone.utc) - timedelta(days=60)

    # 1. Fetch all products for tenant
    prods = (
        db.query(Product, Category.name.label("category_name"))
        .join(Category, Product.category_id == Category.id)
        .filter(Product.tenant_id == tenant_id)
        .all()
    )

    if not prods:
        return {
            "horizon_days": horizon_days,
            "total_recommended_units": 0,
            "total_capital_required": 0.0,
            "high_priority_reorder_count": 0,
            "dead_stock_count": 0,
            "items": [],
        }

    # 2. Daily sales per product over last 60 days
    sales_rows = (
        db.query(
            Sale.product_id,
            func.date(Sale.sale_date).label("sale_date"),
            func.sum(Sale.quantity).label("units"),
        )
        .filter(Sale.tenant_id == tenant_id, Sale.sale_date >= cutoff)
        .group_by(Sale.product_id, func.date(Sale.sale_date))
        .all()
    )

    df_sales = pd.DataFrame(sales_rows, columns=["product_id", "sale_date", "units"])

    items = []
    total_recommended_units = 0
    total_on_hand_units = 0
    total_net_reorder_units = 0
    total_reorder_capital = 0.0
    total_inventory_value = 0.0
    critical_reorder_count = 0
    adequate_stock_count = 0
    dead_stock_count = 0

    for prod, cat_name in prods:
        sub = df_sales[df_sales["product_id"] == prod.id] if not df_sales.empty else pd.DataFrame()
        if sub.empty:
            daily_avg = 0.0
            daily_std = 0.0
        else:
            daily_avg = float(sub["units"].sum()) / 60.0
            daily_std = float(sub["units"].std()) if len(sub) > 1 else (daily_avg * 0.5)
            if np.isnan(daily_std):
                daily_std = daily_avg * 0.5

        # Predicted demand over the chosen horizon
        expected_demand = int(np.ceil(daily_avg * horizon_days))
        current_stock = int(getattr(prod, "current_stock", 0) or 0)
        unit_price = float(prod.unit_price)

        # Safety Stock Buffer: Z * sigma * sqrt(horizon) with Z=1.65 (95% service level)
        if daily_avg > 0:
            safety_stock = int(np.ceil(1.65 * daily_std * np.sqrt(horizon_days)))
            recommended_stock = expected_demand + safety_stock
            net_reorder = max(0, recommended_stock - current_stock)

            if current_stock == 0:
                urgency = "🚨 Stockout! Immediate Reorder"
                action_badge = "STOCKOUT"
                critical_reorder_count += 1
            elif current_stock < safety_stock:
                urgency = f"🔴 Critical ({current_stock} on hand < {safety_stock} buffer)"
                action_badge = "CRITICAL"
                critical_reorder_count += 1
            elif net_reorder > 0:
                urgency = f"🟡 Reorder Needed (+{net_reorder} units)"
                action_badge = "REORDER"
            else:
                adequate_stock_count += 1
                if current_stock >= int(recommended_stock * 1.5) and current_stock > 10:
                    urgency = f"⚠️ Overstocked ({current_stock} on hand vs {recommended_stock} target)"
                    action_badge = "OVERSTOCKED"
                else:
                    urgency = f"🟢 Stock Adequate ({current_stock} on hand)"
                    action_badge = "ADEQUATE"
        else:
            safety_stock = 0
            recommended_stock = 0
            net_reorder = 0
            dead_stock_count += 1
            if current_stock > 0:
                urgency = f"⚪ Dead Stock (Liquidate {current_stock} trapped units)"
                action_badge = "LIQUIDATE"
            else:
                urgency = "⚪ Inactive (Zero Stock)"
                action_badge = "INACTIVE"

        reorder_cost = round(net_reorder * unit_price, 2)
        inv_value = round(current_stock * unit_price, 2)
        estimated_cost = round(recommended_stock * unit_price, 2)

        total_recommended_units += recommended_stock
        total_on_hand_units += current_stock
        total_net_reorder_units += net_reorder
        total_reorder_capital += reorder_cost
        total_inventory_value += inv_value

        items.append({
            "product_id": prod.id,
            "product_name": prod.name,
            "sku": prod.sku,
            "category": cat_name,
            "unit_price": round(unit_price, 2),
            "daily_velocity": round(daily_avg, 2),
            "expected_demand_units": expected_demand,
            "safety_stock_units": safety_stock,
            "recommended_stock_units": recommended_stock,
            "current_stock": current_stock,
            "net_reorder_units": net_reorder,
            "reorder_cost": reorder_cost,
            "inventory_value": inv_value,
            "urgency": urgency,
            "action_badge": action_badge,
            "estimated_cost": estimated_cost,
        })

    # Sort items by net reorder units descending, then by recommended stock
    items.sort(key=lambda x: (x["net_reorder_units"], x["recommended_stock_units"]), reverse=True)

    return {
        "horizon_days": horizon_days,
        "total_recommended_units": total_recommended_units,
        "total_on_hand_units": total_on_hand_units,
        "total_net_reorder_units": total_net_reorder_units,
        "total_reorder_capital": round(total_reorder_capital, 2),
        "total_inventory_value": round(total_inventory_value, 2),
        "critical_reorder_count": critical_reorder_count,
        "adequate_stock_count": adequate_stock_count,
        "dead_stock_count": dead_stock_count,
        "total_capital_required": round(total_reorder_capital, 2),
        "high_priority_reorder_count": critical_reorder_count,
        "items": items,
    }
