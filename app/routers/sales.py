"""Sales and products router — paginated sales, product catalogue, and CSV seeding."""

import csv
from datetime import datetime, timezone
from io import StringIO

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_token
from app.models.category import Category
from app.models.product import Product
from app.models.sale import Sale
from app.schemas.sales import (
    CSVUploadResponse,
    IngestRequest,
    ProductResponse,
    SaleListResponse,
    SaleResponse,
)

router = APIRouter(tags=["Sales & Products"])


@router.get("/sales", response_model=SaleListResponse)
def list_sales(
    product: str | None = Query(None, description="Filter by product name (partial match)"),
    region: str | None = Query(None, description="Filter by region"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
):
    """Paginated list of sales with optional filters."""
    query = (
        db.query(Sale, Product.name.label("product_name"), Category.name.label("category_name"))
        .join(Product, Sale.product_id == Product.id)
        .join(Category, Product.category_id == Category.id)
        .filter(Sale.tenant_id == tenant_id)
    )

    if product:
        query = query.filter(Product.name.ilike(f"%{product}%"))
    if region:
        query = query.filter(Sale.region.ilike(f"%{region}%"))

    total = query.count()
    rows = (
        query.order_by(Sale.sale_date.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    sales = [
        SaleResponse(
            id=sale.id,
            product_name=product_name,
            category=category_name,
            quantity=sale.quantity,
            total_amount=sale.total_amount,
            region=sale.region,
            sale_date=sale.sale_date,
        )
        for sale, product_name, category_name in rows
    ]

    return SaleListResponse(sales=sales, total=total, page=page, per_page=per_page)


@router.get("/products", response_model=list[ProductResponse])
def list_products(
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
):
    """Full product catalogue."""
    rows = (
        db.query(Product, Category.name.label("category_name"))
        .join(Category, Product.category_id == Category.id)
        .filter(Product.tenant_id == tenant_id)
        .order_by(Product.name)
        .all()
    )
    return [
        ProductResponse(
            id=product.id,
            name=product.name,
            sku=product.sku,
            category=category_name,
            unit_price=product.unit_price,
        )
        for product, category_name in rows
    ]


@router.post("/ingest", response_model=dict)
def ingest_sales(
    payload: IngestRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
):
    """Batch ingest sales data from an external system (e.g. Node.js backend)."""
    inserted = 0

    # Cache categories and products to avoid excessive DB queries
    categories = {c.name: c for c in db.query(Category).filter(Category.tenant_id == tenant_id).all()}
    products = {p.sku: p for p in db.query(Product).filter(Product.tenant_id == tenant_id).all()}

    for item in payload.sales:
        # Upsert category
        category = categories.get(item.category_name)
        if not category:
            category = Category(name=item.category_name, tenant_id=tenant_id)
            db.add(category)
            db.flush()
            categories[item.category_name] = category

        # Upsert product
        product = products.get(item.product_sku)
        if not product:
            unit_price = item.total_amount / item.quantity if item.quantity > 0 else 0
            product = Product(
                name=item.product_name,
                sku=item.product_sku,
                category_id=category.id,
                tenant_id=tenant_id,
                unit_price=unit_price,
            )
            db.add(product)
            db.flush()
            products[item.product_sku] = product

        # Insert sale
        sale = Sale(
            product_id=product.id,
            tenant_id=tenant_id,
            quantity=item.quantity,
            total_amount=item.total_amount,
            region=item.region,
            sale_date=item.sale_date,
        )
        db.add(sale)
        inserted += 1

    db.commit()
    return {"message": "Ingest successful", "inserted_count": inserted}


@router.get("/sample-csv", summary="Download sample CSV template for sales seeding")
def get_sample_csv() -> Response:
    """Download a pre-formatted CSV template with retail dummy data."""
    sample_data = (
        "sale_date,product_name,sku,category,quantity,total_amount,region\n"
        "2026-11-01 10:30:00,Wireless Earbuds,ELEC-001,Electronics,2,99.98,North\n"
        "2026-11-02 14:15:00,Coffee Maker,HOME-002,Home & Kitchen,1,89.99,South\n"
        "2026-11-03 16:45:00,Running Shoes,CLTH-001,Clothing & Apparel,3,299.97,East\n"
        "2026-11-04 11:20:00,Mechanical Keyboard,ELEC-004,Electronics,1,129.99,West\n"
        "2026-11-05 13:00:00,Yoga Mat,SPRT-001,Sports & Outdoors,2,49.98,North\n"
        "2026-11-06 18:30:00,Bluetooth Speaker,ELEC-002,Electronics,2,159.98,South\n"
        "2026-11-07 12:10:00,Blender Pro,HOME-001,Home & Kitchen,1,59.99,East\n"
        "2026-11-08 15:40:00,Denim Jacket,CLTH-002,Clothing & Apparel,1,69.99,West\n"
        "2026-11-09 17:25:00,Camping Tent,SPRT-002,Sports & Outdoors,1,189.99,North\n"
        "2026-11-10 19:10:00,Smart Thermostat,HOME-004,Home & Kitchen,1,199.99,South\n"
    )
    return Response(
        content=sample_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=sales_sample_template.csv"},
    )


@router.post("/upload-csv", response_model=CSVUploadResponse, summary="Seed sales data via CSV file upload")
async def upload_sales_csv(
    file: UploadFile = File(..., description="CSV file containing sales records"),
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
) -> CSVUploadResponse:
    """Parse an uploaded CSV file and ingest sales, auto-upserting categories and products."""
    filename = file.filename or ""
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files (.csv) are accepted.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded CSV file is empty.")

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("latin-1")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to decode CSV text: {exc}")

    reader = csv.DictReader(StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV does not contain a valid header row.")

    # Build field mapping by lowercasing and stripping
    raw_fields = [f.strip() for f in reader.fieldnames if f]
    field_map = {f.lower().replace(" ", "_").replace("-", "_"): f for f in raw_fields}

    def get_val(row: dict, candidates: list[str], default: str = "") -> str:
        for c in candidates:
            if c in field_map:
                val = row.get(field_map[c])
                if val is not None and str(val).strip():
                    return str(val).strip()
        return default

    # Existing categories & products cache
    categories = {c.name.lower(): c for c in db.query(Category).filter(Category.tenant_id == tenant_id).all()}
    products = {p.sku.lower(): p for p in db.query(Product).filter(Product.tenant_id == tenant_id).all()}
    products_by_name = {p.name.lower(): p for p in db.query(Product).filter(Product.tenant_id == tenant_id).all()}

    sales_to_insert = []
    new_cat_count = 0
    new_prod_count = 0

    now_utc = datetime.now(timezone.utc)

    for row in reader:
        prod_name = get_val(row, ["product_name", "product", "item_name", "item", "name"])
        if not prod_name:
            continue  # skip blank lines

        cat_name = get_val(row, ["category_name", "category", "dept", "department"], default="General")
        sku = get_val(row, ["sku", "product_sku", "item_sku", "code"])
        if not sku:
            sku = f"SKU-{abs(hash(prod_name)) % 100000:05d}"

        # Quantity
        qty_str = get_val(row, ["quantity", "qty", "count", "units"], default="1")
        try:
            qty = max(int(float(qty_str)), 1)
        except ValueError:
            qty = 1

        # Total amount or price
        amt_str = get_val(row, ["total_amount", "amount", "total", "revenue", "sales", "price"])
        try:
            total_amount = float(amt_str) if amt_str else 0.0
        except ValueError:
            total_amount = 0.0

        # Region
        region = get_val(row, ["region", "location", "store", "city", "area"], default="Online")

        # Date
        date_str = get_val(row, ["sale_date", "date", "saledate", "timestamp", "time"])
        if date_str:
            try:
                parsed_dt = pd.to_datetime(date_str)
                if parsed_dt.tzinfo is None:
                    parsed_dt = parsed_dt.tz_localize(timezone.utc)
                sale_date = parsed_dt.to_pydatetime()
            except Exception:
                sale_date = now_utc
        else:
            sale_date = now_utc

        # Upsert category
        cat_key = cat_name.lower()
        if cat_key not in categories:
            new_cat = Category(name=cat_name, tenant_id=tenant_id)
            db.add(new_cat)
            db.flush()
            categories[cat_key] = new_cat
            new_cat_count += 1
        category = categories[cat_key]

        # Upsert product
        sku_key = sku.lower()
        prod_key = prod_name.lower()
        product = products.get(sku_key) or products_by_name.get(prod_key)
        if not product:
            unit_price = round(total_amount / qty, 2) if qty > 0 and total_amount > 0 else 25.0
            stock_str = get_val(row, ["current_stock", "stock", "inventory", "stock_on_hand"])
            try:
                stock_val = max(int(float(stock_str)), 0) if stock_str else random.randint(5, 30)
            except Exception:
                stock_val = 15

            product = Product(
                name=prod_name,
                sku=sku,
                category_id=category.id,
                tenant_id=tenant_id,
                unit_price=unit_price,
                current_stock=stock_val,
            )
            db.add(product)
            db.flush()
            products[sku_key] = product
            products_by_name[prod_key] = product
            new_prod_count += 1

        if total_amount <= 0:
            total_amount = round(qty * product.unit_price, 2)

        sale = Sale(
            product_id=product.id,
            tenant_id=tenant_id,
            quantity=qty,
            total_amount=total_amount,
            region=region,
            sale_date=sale_date,
        )
        sales_to_insert.append(sale)

    if not sales_to_insert:
        raise HTTPException(status_code=400, detail="No valid sales rows found in the CSV file.")

    db.add_all(sales_to_insert)
    db.commit()

    return CSVUploadResponse(
        status="success",
        message=f"Successfully imported {len(sales_to_insert)} sales records from CSV.",
        rows_imported=len(sales_to_insert),
        categories_created=new_cat_count,
        products_created=new_prod_count,
    )


@router.post("/seed-synthetic", summary="Seed ~18 months of synthetic sales data")
def seed_synthetic_sales(
    reset: bool = Query(False, description="Clear existing sales and re-seed from scratch"),
    db: Session = Depends(get_db),
    tenant_id: int = Depends(decode_token),
) -> dict:
    """Generate ~18 months of realistic retail dummy sales data for the current tenant."""
    from app.data.seed import seed_synthetic_for_tenant

    result = seed_synthetic_for_tenant(db, tenant_id=tenant_id, clear_existing=reset)
    return result
