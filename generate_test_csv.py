"""Generate large, realistic sales CSV files for testing data ingestion,
ML demand forecasting, and Dead / Slow-Moving Stock detection.

Usage:
    uv run python generate_test_csv.py --output=large_sales_test.csv
"""

import argparse
import csv
import random
from datetime import datetime, timedelta, timezone

# Active Products (regular fast & medium movers)
ACTIVE_CATEGORIES = {
    "Electronics": [
        ("Wireless Earbuds", "ELEC-001", 49.99),
        ("Bluetooth Speaker", "ELEC-002", 79.99),
        ("USB-C Hub", "ELEC-003", 34.99),
        ("Mechanical Keyboard", "ELEC-004", 129.99),
        ("Smart Watch Pro", "ELEC-005", 199.99),
    ],
    "Home & Kitchen": [
        ("Blender Pro", "HOME-001", 59.99),
        ("Coffee Maker", "HOME-002", 89.99),
        ("Air Purifier", "HOME-003", 149.99),
        ("Smart Thermostat", "HOME-004", 199.99),
        ("Electric Kettle", "HOME-005", 39.99),
    ],
    "Clothing & Apparel": [
        ("Running Shoes", "CLTH-001", 99.99),
        ("Denim Jacket", "CLTH-002", 69.99),
        ("Polo Shirt", "CLTH-003", 29.99),
        ("Yoga Pants", "CLTH-004", 44.99),
        ("Winter Parka", "CLTH-005", 159.99),
    ],
    "Hardware & Tools": [
        ("Cordless Power Drill", "TOOL-001", 89.99),
        ("Safety Helmet Pro", "TOOL-002", 24.50),
        ("Socket Wrench Set", "TOOL-003", 49.99),
        ("Laser Measuring Tape", "TOOL-004", 39.99),
        ("Heavy Duty Tool Box", "TOOL-005", 64.99),
    ],
    "Sports & Outdoors": [
        ("Yoga Mat", "SPRT-001", 24.99),
        ("Camping Tent", "SPRT-002", 189.99),
        ("Cycling Helmet", "SPRT-003", 59.99),
        ("Dumbbell Set", "SPRT-004", 79.99),
        ("Hiking Backpack 40L", "SPRT-005", 89.99),
    ],
}

# Dead / Slow-Moving Products
# These items had 1 or 2 sales 6-11 months ago, but 0 sales in the last 90 days.
DEAD_STOCK_PRODUCTS = [
    ("Legacy CRT Monitor 17-inch", "DEAD-001", "Electronics", 89.99),
    ("Manual Typewriter Ribbon", "DEAD-002", "Office & Stationery", 12.50),
    ("Halogen Work Floodlight 500W", "DEAD-003", "Hardware & Tools", 34.99),
    ("Corded Landline Desk Phone", "DEAD-004", "Electronics", 29.99),
    ("Heavy Wool Trenchcoat", "DEAD-005", "Clothing & Apparel", 149.99),
    ("Cast Iron Hand Water Pump", "DEAD-006", "Hardware & Tools", 79.99),
    ("Dial-Up Fax Modem 56K", "DEAD-007", "Electronics", 19.99),
]

REGIONS = ["North", "South", "East", "West", "Central"]


def generate_sales_csv(
    output_file: str = "large_sales_test.csv",
    days: int = 365,
    target_rows: int | None = None,
):
    active_products = []
    for cat, prods in ACTIVE_CATEGORIES.items():
        for name, sku, price in prods:
            active_products.append((name, sku, cat, price))

    end_date = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start_date = end_date - timedelta(days=days)

    rows = []

    # 1. First, seed Dead Stock products strictly in the older period (between 180 and 340 days ago)
    # They have 0 sales in the last 90-120 days, causing them to trigger 'Dead / Slow Stock' alerts.
    print(f"📦 Adding {len(DEAD_STOCK_PRODUCTS)} Dead / Slow-moving stock items (dormant in last 90+ days)...")
    for name, sku, cat, price in DEAD_STOCK_PRODUCTS:
        # Give each dead stock item only 1 or 2 historical sales 200-300 days ago
        sale_days_ago = random.randint(180, 330)
        dead_dt = end_date - timedelta(days=sale_days_ago, hours=random.randint(9, 17))
        qty = random.choice([1, 2])
        rows.append([
            dead_dt.strftime("%Y-%m-%d %H:%M:%S"),
            name,
            sku,
            cat,
            qty,
            round(qty * price, 2),
            random.choice(REGIONS),
        ])

    # 2. Generate regular continuous sales across the 365 days for active products
    current_day = start_date
    while current_day <= end_date:
        is_weekend = current_day.weekday() >= 5
        num_sales = random.randint(6, 14) if is_weekend else random.randint(3, 9)

        # Holiday season bump (Nov - Dec)
        if current_day.month in (11, 12):
            num_sales = int(num_sales * 1.35)

        for _ in range(num_sales):
            if target_rows and len(rows) >= target_rows:
                break

            name, sku, cat, base_price = random.choice(active_products)
            qty = random.choices([1, 2, 3, 4, 5], weights=[45, 30, 15, 7, 3])[0]
            price = round(base_price * random.uniform(0.95, 1.05), 2)
            total_amount = round(qty * price, 2)
            sale_dt = current_day + timedelta(hours=random.randint(8, 21), minutes=random.randint(0, 59))

            rows.append([
                sale_dt.strftime("%Y-%m-%d %H:%M:%S"),
                name,
                sku,
                cat,
                qty,
                total_amount,
                random.choice(REGIONS),
            ])

        if target_rows and len(rows) >= target_rows:
            break

        current_day += timedelta(days=1)

    # Sort chronologically by date
    rows.sort(key=lambda r: r[0])

    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["sale_date", "product_name", "sku", "category", "quantity", "total_amount", "region"])
        writer.writerows(rows)

    print(f"✅ Generated {len(rows):,} transactions in '{output_file}'!")
    print(f"💀 Dead Stock included: {len(DEAD_STOCK_PRODUCTS)} items (e.g., CRT Monitor, Landline Phone, Fax Modem)")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate sales CSV test file with Dead Stock")
    parser.add_argument("--output", default="large_sales_test.csv", help="Output file path")
    parser.add_argument("--days", type=int, default=365, help="Number of past days to generate")
    parser.add_argument("--rows", type=int, default=None, help="Target row count (optional)")
    args = parser.parse_args()

    generate_sales_csv(output_file=args.output, days=args.days, target_rows=args.rows)
