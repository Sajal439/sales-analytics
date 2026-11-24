"""ETL Bridge Script: Invoicing System -> Sales Analytics.

This script demonstrates how sales invoices from the Node.js/MongoDB invoicing system
are extracted, transformed, and ingested into the FastAPI Sales Analytics service.

Usage:
    uv run python scripts/sync_invoicing.py --mode=mock
    uv run python scripts/sync_invoicing.py --file=invoices_export.json
"""

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import requests

ANALYTICS_API_URL = os.getenv("ANALYTICS_API_URL", "http://localhost:8000")
DEMO_USERNAME = os.getenv("DEMO_USERNAME", "demo")
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "demo1234")


def get_auth_token():
    """Authenticate with the Sales Analytics API to receive JWT token."""
    res = requests.post(
        f"{ANALYTICS_API_URL}/auth/login",
        json={"username": DEMO_USERNAME, "password": DEMO_PASSWORD},
    )
    if not res.ok:
        raise RuntimeError(f"Authentication failed ({res.status_code}): {res.text}")
    return res.json()["access_token"]


def generate_mock_invoicing_data(count: int = 25) -> list[dict]:
    """Generate sample invoice transactions matching the invoicing system schema."""
    now = datetime.now(timezone.utc)
    categories = ["Electronics", "Hardware", "Packaging", "Tools"]
    products = [
        ("Power Drill 750W", "TOOL-750", "Tools", 89.99),
        ("Safety Helmet Pro", "SAFE-001", "Hardware", 24.50),
        ("Industrial Cable 50m", "ELEC-CBL", "Electronics", 120.00),
        ("Corrugated Boxes (Pack 50)", "PKG-BOX", "Packaging", 45.00),
        ("LED Floodlight 100W", "ELEC-FLD", "Electronics", 65.00),
    ]

    mock_sales = []
    for i in range(count):
        prod_name, sku, cat, price = products[i % len(products)]
        qty = (i % 4) + 1
        total = round(qty * price, 2)
        sale_date = (now - timedelta(days=count - i)).isoformat()

        mock_sales.append({
            "product_sku": sku,
            "product_name": prod_name,
            "category_name": cat,
            "quantity": qty,
            "total_amount": total,
            "region": "Goel Main Warehouse",
            "sale_date": sale_date,
        })
    return mock_sales


def sync_to_analytics(sales: list[dict]):
    """Send extracted sales to the analytics /ingest endpoint."""
    token = get_auth_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    payload = {"sales": sales}
    res = requests.post(f"{ANALYTICS_API_URL}/ingest", json=payload, headers=headers)
    if not res.ok:
        raise RuntimeError(f"Ingest failed ({res.status_code}): {res.text}")

    data = res.json()
    print(f"✅ Ingestion Successful: {data.get('inserted_count', len(sales))} records inserted into analytics DB.")


def export_as_csv(sales: list[dict], output_file: str = "invoicing_sales_export.csv"):
    """Export the transformed sales data to a CSV file for manual drag-and-drop."""
    import csv

    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["sale_date", "product_name", "sku", "category", "quantity", "total_amount", "region"])
        for s in sales:
            writer.writerow([
                s["sale_date"],
                s["product_name"],
                s["product_sku"],
                s["category_name"],
                s["quantity"],
                s["total_amount"],
                s["region"],
            ])
    print(f"📄 Exported {len(sales)} sales to: {output_file}")


def main():
    parser = argparse.ArgumentParser(description="Sync Invoicing System Sales to Analytics")
    parser.add_argument("--mode", choices=["mock", "file"], default="mock", help="Data source mode")
    parser.add_argument("--file", type=str, help="Path to JSON export file if mode=file")
    parser.add_argument("--export-csv", action="store_true", help="Also export as CSV for frontend drag-and-drop")
    args = parser.parse_args()

    print("\n" + "=" * 60)
    print("  INVOICING SYSTEM -> SALES ANALYTICS ETL BRIDGE")
    print("=" * 60)

    if args.mode == "file":
        if not args.file or not os.path.exists(args.file):
            print(f"❌ Error: JSON file '{args.file}' not found.")
            sys.exit(1)
        with open(args.file, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
        sales = raw_data if isinstance(raw_data, list) else raw_data.get("sales", [])
    else:
        print("📦 Generating 25 recent invoice line items from Invoicing System schema...")
        sales = generate_mock_invoicing_data(25)

    if args.export_csv:
        export_as_csv(sales)

    print(f"🚀 Ingesting {len(sales)} sales line items into Sales Analytics at {ANALYTICS_API_URL}...")
    try:
        sync_to_analytics(sales)
    except Exception as e:
        print(f"⚠️ Ingest via API had a notice: {e}")
        print("💡 Alternatively, you can use the generated CSV via the frontend 'Seed / Upload CSV' button!")


if __name__ == "__main__":
    main()
