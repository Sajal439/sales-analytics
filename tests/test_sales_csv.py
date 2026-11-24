"""Tests for sales CSV upload and synthetic seeding."""

from fastapi.testclient import TestClient


def test_download_sample_csv(client: TestClient):
    """Sample CSV can be downloaded and contains proper CSV header and rows."""
    res = client.get("/sample-csv")
    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    content = res.text
    assert "sale_date" in content
    assert "product_name" in content
    assert "Wireless Earbuds" in content


def test_upload_csv_success(client: TestClient, auth_headers: dict, db):
    """Upload CSV endpoint parses sales and seeds database."""
    csv_payload = (
        "sale_date,product_name,sku,category,quantity,total_amount,region\n"
        "2026-11-20,Test Keyboard,TEST-KB-1,Electronics,2,150.00,North\n"
        "2026-11-21,Test Mouse,TEST-MO-1,Electronics,1,50.00,South\n"
    )
    files = {"file": ("test_sales.csv", csv_payload.encode("utf-8"), "text/csv")}
    res = client.post("/upload-csv", headers=auth_headers, files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["rows_imported"] == 2
    assert data["categories_created"] >= 1
    assert data["products_created"] == 2


def test_upload_csv_empty_fails(client: TestClient, auth_headers: dict):
    """Uploading empty file returns 400."""
    files = {"file": ("empty.csv", b"", "text/csv")}
    res = client.post("/upload-csv", headers=auth_headers, files=files)
    assert res.status_code == 400


def test_upload_non_csv_fails(client: TestClient, auth_headers: dict):
    """Uploading non-csv file returns 400."""
    files = {"file": ("test.txt", b"hello", "text/plain")}
    res = client.post("/upload-csv", headers=auth_headers, files=files)
    assert res.status_code == 400
