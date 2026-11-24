"""Viva Demonstration Script — Machine Learning Sales Forecasting.

Run this script directly in terminal to demonstrate model training,
metrics evaluation, and multi-step demand forecasting:

    uv run python demo_ml.py
"""

import sys
from datetime import datetime
from app.core.database import SessionLocal, engine, Base
from app.data.seed import seed
from app.models.sale import Sale
from app.services.ml_prediction import (
    get_model_metadata,
    get_product_stock_recommendations,
    predict_sales_ml,
    train_sales_model,
)


def print_banner(text: str):
    line = "=" * 65
    print(f"\n{line}\n  {text}\n{line}")


def main():
    print_banner("1. CHECKING DUMMY DATA / DATABASE")
    db = SessionLocal()
    try:
        sale_count = db.query(Sale).count()
        if sale_count == 0:
            print("Database is empty. Seeding ~18 months of synthetic retail sales data...")
            seed(source="synthetic")
            sale_count = db.query(Sale).count()
        print(f"✅ Total historical sales records in database: {sale_count:,}")

        tenant_id = 1  # Demo tenant (demo / demo1234)

        print_banner("2. TRAINING MACHINE LEARNING MODELS (CHRONOLOGICAL SPLIT)")
        print("Training candidate models: Random Forest Regressor vs. Gradient Boosting...")
        print("Extracting features: Calendar signals, Autoregressive Lags (1, 2, 7, 14), Rolling Stats (7, 14d)...")
        print("Holding out the latest 30 days for strict out-of-sample testing...\n")

        train_result = train_sales_model(db, tenant_id=tenant_id, test_days=30)

        print(f"🏆 Winning Model Selected : {train_result['model_type']}")
        print(f"📅 Training Samples (Days): {train_result['train_samples']}")
        print(f"📅 Testing Samples  (Days): {train_result['test_samples']}")
        
        metrics = train_result["metrics"]
        print("\n--- Out-of-Sample Validation Metrics ---")
        print(f" • MAE  (Mean Absolute Error)     : ${metrics['mae']:,.2f}")
        print(f" • RMSE (Root Mean Squared Error) : ${metrics['rmse']:,.2f}")
        print(f" • MAPE (Mean Absolute % Error)   : {metrics['mape']:.2f}%")
        print(f" • R² Score                       : {metrics['r2_score']:.4f}")

        print("\n--- Top Feature Importances (What drives sales?) ---")
        for feature, importance in list(train_result["top_feature_importances"].items())[:6]:
            bar = "█" * int(importance // 2)
            print(f" • {feature:<16}: {importance:>5.2f}% {bar}")

        print_banner("3. GENERATING 7-DAY RECURSIVE FORWARD FORECAST")
        forecast_result = predict_sales_ml(db, tenant_id=tenant_id, horizon_days=7)

        print(f"Model used: {forecast_result['model_type']}")
        print(f"{'Date & Day':<22} | {'Predicted':<12} | {'Change':<10} | {'95% Confidence Interval'}")
        print("-" * 75)
        for p in forecast_result["predictions"]:
            date_str = f"{p['date']} ({p['day_name'][:3]})"
            pred_rev = f"${p['predicted_revenue']:,.2f}"
            chg = f"{'+' if p['change_vs_prior'] >= 0 else ''}${p['change_vs_prior']:,.2f}"
            bounds = f"[ ${p['lower_bound']:,.2f} to ${p['upper_bound']:,.2f} ]"
            print(f"{date_str:<22} | {pred_rev:<12} | {chg:<10} | {bounds}")

        print_banner("4. NATURAL LANGUAGE EXECUTIVE BRIEF & RECOMMENDATIONS")
        print(forecast_result["executive_summary"])

        print_banner("5. INVENTORY REPLENISHMENT & NET REORDER (ACCOUNTING FOR ON-HAND STOCK)")
        stock_rec = get_product_stock_recommendations(db, tenant_id=tenant_id, horizon_days=14)
        print(f"Planning Horizon: 14 Days (95% Service Level Confidence)")
        print(f" • Current On-Hand Physical Stock: {stock_rec['total_on_hand_units']:,} units (${stock_rec['total_inventory_value']:,.2f} tied capital)")
        print(f" • Total Target Stock to Keep   : {stock_rec['total_recommended_units']:,} units")
        print(f" • Total Net Units to Reorder    : {stock_rec['total_net_reorder_units']:,} units (${stock_rec['total_reorder_capital']:,.2f} purchase spend)")
        print(f" • Critical Reorder Warnings     : {stock_rec['critical_reorder_count']} items")
        print(f" • Dead / Dormant Stock Items    : {stock_rec['dead_stock_count']} items\n")

        print(f"{'Product & SKU':<26} | {'Vel/d':<6} | {'Target':<7} | {'On-Hand':<8} | {'Net Buy':<8} | {'Action / Status'}")
        print("-" * 90)
        for it in stock_rec["items"][:12]:
            p_name = f"{it['product_name'][:18]} ({it['sku']})"
            vel = f"{it['daily_velocity']:.1f}"
            tgt = f"{it['recommended_stock_units']}"
            on_hand = f"{it['current_stock']}"
            net = f"+{it['net_reorder_units']}" if it['net_reorder_units'] > 0 else "0"
            print(f"{p_name:<26} | {vel:<6} | {tgt:<7} | {on_hand:<8} | {net:<8} | {it['urgency']}")

        print_banner("6. VIVA PRESENTATION READY")
        print("✅ Model trained and saved to: app/models/sales_ml_model.joblib")
        print("✅ Dual presentation ready: Interactive charts + Written executive business brief!")
        print("✅ Product-level replenishment planner accounts for current inventory on hand!")
        print("=" * 65 + "\n")

    finally:
        db.close()


if __name__ == "__main__":
    main()
