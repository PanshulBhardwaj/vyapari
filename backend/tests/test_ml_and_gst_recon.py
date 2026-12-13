import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.db import SessionLocal
from app.ml.anomaly import run_isolation_forest
from app.ml.forecast import build_forecast
from app.ml.health import compute_health
from app.models import Invoice, InvoiceStatus, Payment
from tests.conftest import DEMO, Tenant


def _seed_history(org_id, months=10, per_month=4, spike=None):
    """Insert synthetic confirmed invoices directly (labelled demo)."""
    db = SessionLocal()
    today = date.today().replace(day=1)
    n = 0
    for m in range(months, 0, -1):
        d0 = (today - timedelta(days=30 * m)).replace(day=5)
        for k in range(per_month):
            total = Decimal(10000 + 500 * k + 200 * (months - m))
            if spike and m == spike and k == 0:
                total = Decimal(250000)
            n += 1
            inv = Invoice(organization_id=uuid.UUID(org_id), status=InvoiceStatus.confirmed, vendor_name=f"Vendor {k}",
                          vendor_gstin=None, invoice_number=f"H{n}", invoice_number_normalized=f"H{n}", invoice_date=d0 + timedelta(days=k * 5),
                          due_date=d0 + timedelta(days=k * 5 + 15), taxable_value=total, cgst=Decimal(0), sgst=Decimal(0), total=total, is_demo=True)
            db.add(inv)
            db.flush()
            db.add(Payment(organization_id=inv.organization_id, invoice_id=inv.id, amount=total, amount_paid=total, due_date=inv.due_date,
                           paid_date=inv.due_date - timedelta(days=1), status="paid"))
    db.commit()
    db.close()


def test_forecast_refuses_with_little_data(client, tenant):
    r = client.get("/api/analytics/forecast", headers=tenant.h).json()
    assert r["status"] == "insufficient_data" and "upcoming_payables" in r


def test_forecast_compares_against_moving_average_baseline(client, tenant):
    _seed_history(tenant.org_id, months=10)
    r = client.get("/api/analytics/forecast", headers=tenant.h).json()
    assert r["status"] == "ok" and r["is_estimate"]
    assert {"moving_average", "linear_regression"} <= set(r["metrics"])
    assert r["method"] in ("moving_average", "linear_regression")
    f = r["forecast"][0]
    assert f["lower_bound"] <= f["predicted_amount"] <= f["upper_bound"]
    # steadily increasing synthetic series: regression should beat the lagging moving average
    assert r["metrics"]["linear_regression"]["mae"] <= r["metrics"]["moving_average"]["mae"]


def test_isolation_forest_flags_spike_with_explanation(client, tenant):
    _seed_history(tenant.org_id, months=10, spike=4)
    r = client.post("/api/analytics/anomalies/scan", headers=tenant.h).json()
    assert r["status"] == "ok" and r["alerts"] >= 1
    alerts = client.get("/api/analytics/anomalies", headers=tenant.h).json()
    assert "not evidence of fraud" in alerts["note"]
    spike = [a for a in alerts["alerts"] if a["invoice"] and Decimal(a["invoice"]["total"]) == Decimal(250000)]
    assert spike and "fraud" not in spike[0]["explanation"].lower()


def test_high_value_rule_alert_on_confirm(client, tenant):
    from scripts.demo_invoices import VENDORS

    db = SessionLocal()
    for i in range(5):
        inv = Invoice(organization_id=uuid.UUID(tenant.org_id), status=InvoiceStatus.needs_review, vendor_name=VENDORS["logistics"]["name"],
                      vendor_gstin=VENDORS["logistics"]["gstin"], invoice_number=f"SFC-H{i}", invoice_number_normalized=f"SFCH{i}",
                      invoice_date=date.today() - timedelta(days=40 + 20 * i), taxable_value=Decimal(19000 + i * 300),
                      total=Decimal(19950 + i * 315), cgst=Decimal("475"), sgst=Decimal("475"), is_demo=True)
        db.add(inv)
        db.flush()
        from app.services.invoices import upsert_vendor

        upsert_vendor(db, inv)
        inv.status = InvoiceStatus.confirmed
    db.commit()
    db.close()
    inv = tenant.upload_ok("04_unusually_high_value.pdf")
    r = client.post(f"/api/invoices/{inv['id']}/confirm", json={}, headers=tenant.h).json()
    kinds = {a["kind"] for a in r["anomalies"]}
    assert "high_value_vs_vendor" in kinds


def test_health_score_is_explainable(client, tenant):
    r = client.get("/api/analytics/health-score", headers=tenant.h).json()
    assert r["status"] == "insufficient_data" and "Not a credit score" in r["disclaimer"]
    _seed_history(tenant.org_id, months=6)
    r = client.get("/api/analytics/health-score", headers=tenant.h).json()
    assert 0 <= r["score"] <= 100
    keys = {c["key"]: c for c in r["components"]}
    assert keys["payment_discipline"]["score"] == 100 and keys["gst_reconciliation"]["score"] is None
    assert all(c["reason"] for c in r["components"])


def test_gstr2b_import_and_reconciliation(client, tenant):
    ids = {}
    for name in ("01_normal_invoice.pdf", "02_gst_arithmetic_discrepancy.pdf"):
        inv = tenant.upload_ok(name)
        client.post(f"/api/invoices/{inv['id']}/confirm", json={"override_reason": "demo"}, headers=tenant.h)
        ids[name] = inv["id"]
    data = (DEMO / "gstr2b_synthetic.csv").read_bytes()
    r = client.post("/api/gst/import", files={"file": ("gstr2b.csv", data, "text/csv")}, headers=tenant.h)
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s.get("matched") == 1 and s.get("mismatch") == 1 and s.get("missing_in_books") == 3
    batch = client.get(f"/api/gst/reconciliation/{r.json()['batch_id']}", headers=tenant.h).json()
    mism = [x for x in batch["records"] if x["status"] == "mismatch"][0]
    assert set(mism["match_details"]["differences"]) == {"cgst", "total"}
    rec = batch["records"][0]["id"]
    assert client.post(f"/api/gst/reconciliation/records/{rec}/review", json={"decision": "accepted"}, headers=tenant.h).status_code == 200
    # Other tenants cannot see or review it
    other = Tenant(client)
    assert client.get(f"/api/gst/reconciliation/{r.json()['batch_id']}", headers=other.h).status_code == 404
    assert client.post(f"/api/gst/reconciliation/records/{rec}/review", json={"decision": "accepted"}, headers=other.h).status_code == 404


def test_gstr2b_bad_file_rejected(client, tenant):
    r = client.post("/api/gst/import", files={"file": ("x.csv", b"foo,bar\n1,2\n", "text/csv")}, headers=tenant.h)
    assert r.status_code == 422
