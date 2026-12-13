"""End-to-end MVP workflow against the real API and PostgreSQL."""
from decimal import Decimal

from tests.conftest import Tenant, demo_file


def test_upload_extract_review_confirm_dashboard_export(client, tenant: Tenant):
    inv = tenant.upload_ok("01_normal_invoice.pdf")
    assert inv["status"] == "needs_review"
    assert inv["vendor_name"] == "Pragati Office Supplies Pvt Ltd"
    assert inv["invoice_number"] == "PGS/2627/0418"
    assert Decimal(inv["total"]) == Decimal("17888.00")
    assert len(inv["items"]) == 2
    assert inv["validation_status"] == "validated"
    conf = {e["field_name"]: e["confidence_category"] for e in inv["extraction"]}
    assert conf["vendor_gstin"] == "high" and conf["total"] in ("high", "medium")
    assert inv["document"]["ocr_engine"] == "pdf-text-layer"

    st = client.get(f"/api/invoices/{inv['id']}/processing-status", headers=tenant.h).json()
    assert st["stage"] == "done" and st["progress"] == 100 and st["llm_provider"] == "rules"

    r = client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "confirmed" and r.json()["payment"]["status"] == "pending"
    # idempotent confirm
    assert client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h).status_code == 200

    dash = client.get("/api/analytics/dashboard", headers=tenant.h).json()
    assert Decimal(dash["outstanding"]["total"]) == Decimal("17888.00")
    assert dash["vendor_count"] == 1

    vendors = client.get("/api/vendors", headers=tenant.h).json()
    assert vendors[0]["name"] == "Pragati Office Supplies Pvt Ltd" and vendors[0]["invoice_count"] == 1

    csv = client.get("/api/invoices/export?format=csv", headers=tenant.h)
    assert csv.status_code == 200 and "PGS/2627/0418" in csv.text
    xlsx = client.get("/api/invoices/export?format=xlsx", headers=tenant.h)
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"

    link = client.get(f"/api/invoices/{inv['id']}/document", headers=tenant.h).json()
    assert "storage" not in link["url"] and link["url"].startswith("/api/files/")
    f = client.get(link["url"])
    assert f.status_code == 200 and f.content == demo_file("01_normal_invoice.pdf")


def test_gst_discrepancy_blocks_confirmation_until_override(client, tenant):
    inv = tenant.upload_ok("02_gst_arithmetic_discrepancy.pdf")
    failed = {v["rule_id"] for v in inv["validations"] if v["status"] == "failed"}
    assert {"GST-007", "GST-008"} <= failed
    r = client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h)
    assert r.status_code == 422
    r = client.post(f"/api/invoices/{inv['id']}/confirm", json={"override_reason": "Vendor confirmed a credit note will follow"}, headers=tenant.h)
    assert r.status_code == 200
    assert any(a["kind"] == "tax_inconsistency" for a in r.json()["anomalies"])


def test_duplicate_with_different_filename_is_flagged_not_deleted(client, tenant):
    first = tenant.upload_ok("01_normal_invoice.pdf")
    dup = tenant.upload_ok("03_duplicate_of_01_renamed.pdf")
    assert dup["has_duplicates"]
    reasons = " ".join(" ".join(d["reasons"]) for d in dup["duplicates"])
    assert "checksum" in reasons and "invoice number" in reasons
    assert client.get(f"/api/invoices/{first['id']}", headers=tenant.h).status_code == 200  # nothing deleted
    assert client.post(f"/api/invoices/{dup['id']}/confirm", json={}, headers=tenant.h).status_code == 422
    cand = dup["duplicates"][0]["id"]
    r = client.post(f"/api/invoices/{dup['id']}/duplicates/{cand}", json={"decision": "confirmed_duplicate"}, headers=tenant.h)
    assert r.status_code == 200
    assert client.post(f"/api/invoices/{dup['id']}/reject", json={"reason": "Duplicate upload"}, headers=tenant.h).json()["status"] == "rejected"


def test_difficult_layout_requires_human_correction(client, tenant):
    inv = tenant.upload_ok("05_difficult_layout_needs_correction.pdf")
    conf = {e["field_name"]: e["confidence_category"] for e in inv["extraction"]}
    assert conf["total"] == "low" and conf["invoice_number"] == "low"
    assert client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h).status_code == 422
    patch = {
        "invoice_number": "GPI-26-0907", "invoice_date": "2026-12-01", "place_of_supply": "27", "taxable_value": "62200.00",
        "igst": "11196.00", "total": "73396.00",
        "items": [{"description": "LDPE Packaging Bags 12x18", "hsn": "3923", "quantity": "1200", "unit": "Nos", "rate": "38.50", "gst_rate": "18", "taxable_value": "46200.00"},
                  {"description": "Stretch Wrap Film 500mm", "hsn": "3920", "quantity": "25", "unit": "Roll", "rate": "640.00", "gst_rate": "18", "taxable_value": "16000.00"}],
    }
    r = client.patch(f"/api/invoices/{inv['id']}", json=patch, headers=tenant.h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["validation_status"] == "validated", [v for v in body["validations"] if v["status"] != "validated"]
    reviewed = {e["field_name"]: e for e in body["extraction"]}
    assert reviewed["total"]["reviewed_value"] == "73396.00" and reviewed["total"]["extracted_value"] is None  # history preserved
    assert client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h).status_code == 200


def test_assistant_answers_from_records_in_english_and_hinglish(client, tenant):
    inv = tenant.upload_ok("01_normal_invoice.pdf")
    client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h)
    r = client.post("/api/assistant/query", json={"query": "What is my outstanding payable amount?"}, headers=tenant.h).json()
    assert r["tool"] == "outstanding" and "₹17,888.00" in r["answer"]
    r = client.post("/api/assistant/query", json={"query": "Is mahine kitna GST pay kiya?"}, headers=tenant.h).json()
    assert r["language"] == "hinglish" and r["tool"] == "gst_paid" and "₹2,088.00" in r["answer"]
    r = client.post("/api/assistant/query", json={"query": "इस महीने कितना ख़र्च हुआ?"}, headers=tenant.h).json()
    assert r["language"] == "hi" and r["tool"] == "spend" and "₹17,888.00" in r["answer"]
    r = client.post("/api/assistant/query", json={"query": "Which invoices need attention?"}, headers=tenant.h).json()
    assert r["tool"] == "attention"
    hist = client.get("/api/assistant/history", headers=tenant.h).json()
    assert len(hist) == 4


def test_list_search_filter_sort_paginate(client, tenant):
    tenant.upload_ok("01_normal_invoice.pdf")
    tenant.upload_ok("02_gst_arithmetic_discrepancy.pdf")
    r = client.get("/api/invoices?q=OSE&page_size=1", headers=tenant.h).json()
    assert r["total"] == 1 and r["items"][0]["invoice_number"] == "OSE-2627-0233"
    r = client.get("/api/invoices?validation_status=failed", headers=tenant.h).json()
    assert r["total"] == 1
    r = client.get("/api/invoices?sort=total&order=desc", headers=tenant.h).json()
    assert Decimal(r["items"][0]["total"]) >= Decimal(r["items"][1]["total"])


def test_payment_recording_is_capped_and_idempotent(client, tenant):
    inv = tenant.upload_ok("01_normal_invoice.pdf")
    client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h)
    h = {**tenant.h, "Idempotency-Key": "pay-1"}
    assert client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "99999.00", "paid_date": "2026-12-01"}, headers=tenant.h).status_code == 422
    r1 = client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "10000.00", "paid_date": "2026-12-01"}, headers=h)
    r2 = client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "10000.00", "paid_date": "2026-12-01"}, headers=h)
    assert r1.status_code == r2.status_code == 200
    assert r2.json()["payment"]["amount_paid"] == "10000.00" and r2.json()["payment"]["status"] == "partial"
