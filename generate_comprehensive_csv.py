"""Generate a comprehensive retail sales CSV covering every business, ML, and inventory scenario."""

import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

random.seed(42)

OUTPUT_FILE = Path("comprehensive_sales_scenarios.csv")

# (name, sku, category, unit_price, current_stock, scenario_type)
PRODUCTS = [
    # 1. STOCKOUT (High velocity, 0 on hand)
    ("Wireless ANC Headphones", "ELEC-101", "Electronics", 129.99, 0, "high_velocity"),
    ("4K Action Camera", "ELEC-102", "Electronics", 199.99, 0, "high_velocity"),

    # 2. CRITICAL REORDER (High velocity, below 95% safety buffer)
    ("Espresso Machine Pro", "HOME-201", "Home & Kitchen", 249.99, 6, "high_velocity"),
    ("Mechanical Gaming Keyboard", "ELEC-103", "Electronics", 89.99, 5, "high_velocity"),

    # 3. REORDER NEEDED (Steady velocity, moderate stock < target)
    ("Running Shoes Air", "FASH-301", "Fashion & Apparel", 110.00, 18, "moderate"),
    ("Ergonomic Office Chair", "OFFC-401", "Office & Accessories", 220.00, 12, "moderate"),
    ("Smart Fitness Watch", "SPRT-501", "Sports & Outdoors", 149.99, 14, "moderate"),

    # 4. STOCK ADEQUATE (Well-stocked: >= target_stock and < 1.5x target_stock, 0 net reorder)
    ("Insulated Water Bottle", "SPRT-502", "Sports & Outdoors", 29.99, 42, "moderate"),
    ("Yoga Mat Pro", "SPRT-503", "Sports & Outdoors", 39.99, 40, "moderate"),
    ("Ceramic Air Fryer", "HOME-202", "Home & Kitchen", 119.99, 60, "moderate"),

    # 5. OVERSTOCKED (Low/slow velocity, huge surplus on hand)
    ("LED Desk Lamp", "OFFC-402", "Office & Accessories", 34.99, 140, "slow"),
    ("Leather Laptop Sleeve", "OFFC-403", "Office & Accessories", 45.00, 125, "slow"),
    ("Cotton Polo Shirt", "FASH-302", "Fashion & Apparel", 32.50, 150, "slow"),

    # 6. DEAD STOCK (Sold earlier in the year, 0 sales in last 75 days, trapped stock)
    ("3D TV Active Glasses", "DEAD-901", "Electronics", 49.99, 35, "dead"),
    ("DVD Car Headrest Player", "DEAD-902", "Electronics", 89.99, 22, "dead"),
    ("Micro-USB Cable 3-Pack", "DEAD-903", "Office & Accessories", 12.99, 60, "dead"),
    ("Fidget Spinner Metallic", "DEAD-904", "Sports & Outdoors", 9.99, 85, "dead"),

    # 7. INACTIVE / DISCONTINUED (0 sales in last 75 days, 0 stock)
    ("Vintage MP3 Player 8GB", "DEAD-905", "Electronics", 39.99, 0, "dead"),
]

REGIONS = ["North", "South", "East", "West"]


def main():
    end_date = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    total_days = 365
    start_date = end_date - timedelta(days=total_days)

    # Pick 5 specific anomaly spike days (bulk B2B / flash sale days)
    anomaly_offsets = {45, 110, 195, 280, 348}

    rows = []
    for day_offset in range(total_days + 1):
        current_day = start_date + timedelta(days=day_offset)
        dow = current_day.weekday()
        month = current_day.month

        # Macro multipliers
        trend_mult = 1.0 + (0.35 * (day_offset / total_days))  # +35% growth over year
        weekend_mult = 1.45 if dow >= 5 else 1.0
        if month in (11, 12):
            seasonal_mult = 1.35  # Holiday peak
        elif month in (7, 8):
            seasonal_mult = 0.80  # Summer/Monsoon dip
        else:
            seasonal_mult = 1.0

        is_anomaly = day_offset in anomaly_offsets
        days_from_end = total_days - day_offset

        for name, sku, cat, price, stock, scenario in PRODUCTS:
            # Dead stock stops selling completely 75 days before today
            if scenario == "dead":
                if days_from_end <= 75:
                    continue
                # Occasional small sale earlier in the year
                if random.random() > 0.15:
                    continue
                qty = random.randint(1, 2)
            elif scenario == "high_velocity":
                base_prob = 0.85 * weekend_mult * seasonal_mult
                if random.random() > min(base_prob, 0.98):
                    continue
                qty = int(round(random.choices([1, 2, 3, 4], weights=[30, 35, 25, 10])[0] * trend_mult))
            elif scenario == "moderate":
                base_prob = 0.55 * weekend_mult * seasonal_mult
                if random.random() > min(base_prob, 0.95):
                    continue
                qty = int(round(random.choices([1, 2, 3], weights=[50, 35, 15])[0] * trend_mult))
            else:  # slow
                if random.random() > 0.20:
                    continue
                qty = 1

            # Inject bulk corporate/flash-sale order on anomaly days
            if is_anomaly and scenario in ("high_velocity", "moderate"):
                qty *= random.randint(3, 5)

            qty = max(qty, 1)
            effective_price = price * random.uniform(0.96, 1.04)
            total_amt = round(qty * effective_price, 2)

            sale_dt = current_day + timedelta(
                hours=random.randint(9, 20),
                minutes=random.randint(0, 59),
            )

            rows.append([
                sale_dt.strftime("%Y-%m-%d %H:%M:%S"),
                name,
                sku,
                cat,
                qty,
                total_amt,
                random.choice(REGIONS),
                stock,
            ])

    # Sort chronologically
    rows.sort(key=lambda r: r[0])

    with open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "sale_date",
            "product_name",
            "sku",
            "category",
            "quantity",
            "total_amount",
            "region",
            "current_stock",
        ])
        writer.writerows(rows)

    print(f"Generated {OUTPUT_FILE} with {len(rows):,} transactions across {len(PRODUCTS)} products.")


if __name__ == "__main__":
    main()
