import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import OrgContext, require
from app.models import AnomalyAlert, Invoice, InvoiceStatus, Payment, ReconciliationRecord, Vendor, VendorMetric

router = APIRouter(prefix="/vendors", tags=["vendors"])
Z = Decimal(0)


def _stats(db: Session, org_id, vendor_ids=None) -> dict:
    q = (select(Invoice.vendor_id, func.count(), func.coalesce(func.sum(Invoice.total), Z), func.max(Invoice.invoice_date))
         .where(Invoice.organization_id == org_id, Invoice.status == InvoiceStatus.confirmed).group_by(Invoice.vendor_id))
    if vendor_ids is not None:
        q = q.where(Invoice.vendor_id.in_(vendor_ids))
    stats = {v: {"invoice_count": n, "total_purchase": t, "last_invoice_date": d} for v, n, t, d in db.execute(q).all()}
    out = dict(db.execute(select(Invoice.vendor_id, func.coalesce(func.sum(Payment.amount - Payment.amount_paid), Z))
                          .join(Payment, Payment.invoice_id == Invoice.id)
                          .where(Invoice.organization_id == org_id, Payment.status != "paid").group_by(Invoice.vendor_id)).all())
    for v, s in stats.items():
        s["average_invoice"] = (s["total_purchase"] / s["invoice_count"]).quantize(Decimal("0.01")) if s["invoice_count"] else Z
        s["outstanding"] = out.get(v, Z)
    return stats


@router.get("")
def list_vendors(ctx: OrgContext = Depends(require("vendor:read")), db: Session = Depends(get_db), q: str | None = Query(default=None, max_length=60),
                 sort: str = Query(default="total", pattern="^(total|name|count|outstanding)$")):
    stmt = select(Vendor).where(Vendor.organization_id == ctx.org_id)
    if q:
        stmt = stmt.where(Vendor.name.ilike(f"%{q}%") | Vendor.gstin.ilike(f"%{q}%"))
    vendors = db.scalars(stmt).all()
    stats = _stats(db, ctx.org_id)
    rows = [{"id": str(v.id), "name": v.name, "gstin": v.gstin, "category": v.category, **stats.get(v.id, {"invoice_count": 0, "total_purchase": Z,
            "average_invoice": Z, "outstanding": Z, "last_invoice_date": None})} for v in vendors]
    key = {"total": lambda r: r["total_purchase"], "name": lambda r: r["name"].lower(), "count": lambda r: r["invoice_count"],
           "outstanding": lambda r: r["outstanding"]}[sort]
    rows.sort(key=key, reverse=sort != "name")
    grand = sum((r["total_purchase"] for r in rows), Z)
    for r in rows:
        r["share"] = float(r["total_purchase"] / grand) if grand else 0.0
    return rows


def _vendor(db, ctx, vendor_id) -> Vendor:
    v = db.scalar(select(Vendor).where(Vendor.id == vendor_id, Vendor.organization_id == ctx.org_id))
    if not v:
        raise HTTPException(404, "Vendor not found")
    return v


@router.get("/{vendor_id}")
def get_vendor(vendor_id: uuid.UUID, ctx: OrgContext = Depends(require("vendor:read")), db: Session = Depends(get_db)):
    v = _vendor(db, ctx, vendor_id)
    s = _stats(db, ctx.org_id, [v.id]).get(v.id, {"invoice_count": 0, "total_purchase": Z, "average_invoice": Z, "outstanding": Z, "last_invoice_date": None})
    invoices = db.scalars(select(Invoice).where(Invoice.organization_id == ctx.org_id, Invoice.vendor_id == v.id).order_by(Invoice.invoice_date.desc().nulls_last()).limit(50)).all()
    pays = db.execute(select(Payment, Invoice).join(Invoice, Invoice.id == Payment.invoice_id)
                      .where(Invoice.organization_id == ctx.org_id, Invoice.vendor_id == v.id)).all()
    paid = [(p, i) for p, i in pays if p.status == "paid" and p.paid_date and p.due_date]
    on_time = sum(1 for p, _ in paid if p.paid_date <= p.due_date)
    avg_delay = (sum((p.paid_date - p.due_date).days for p, _ in paid) / len(paid)) if paid else None
    recon = dict(db.execute(select(ReconciliationRecord.status, func.count()).join(Invoice, Invoice.id == ReconciliationRecord.invoice_id)
                            .where(Invoice.vendor_id == v.id, ReconciliationRecord.organization_id == ctx.org_id).group_by(ReconciliationRecord.status)).all())
    alerts = db.scalar(select(func.count()).select_from(AnomalyAlert).join(Invoice, Invoice.id == AnomalyAlert.invoice_id)
                       .where(Invoice.vendor_id == v.id, AnomalyAlert.status == "open", AnomalyAlert.organization_id == ctx.org_id))
    return {"id": str(v.id), "name": v.name, "gstin": v.gstin, "category": v.category, "known_names": v.known_names, **s,
            "payment_history": {"paid_count": len(paid), "on_time_count": on_time, "average_days_late": round(avg_delay, 1) if avg_delay is not None else None},
            "reconciliation": recon, "open_alerts": alerts,
            "invoices": [{"id": str(i.id), "invoice_number": i.invoice_number, "invoice_date": i.invoice_date, "total": i.total, "status": i.status.value,
                          "validation_status": i.validation_status.value if i.validation_status else None} for i in invoices]}


@router.get("/{vendor_id}/metrics")
def vendor_metrics(vendor_id: uuid.UUID, ctx: OrgContext = Depends(require("vendor:read")), db: Session = Depends(get_db)):
    """Monthly spend for the vendor; also persisted to vendor_metrics as a snapshot."""
    v = _vendor(db, ctx, vendor_id)
    rows = db.execute(select(Invoice.invoice_date, Invoice.total).where(Invoice.organization_id == ctx.org_id, Invoice.vendor_id == v.id,
                                                                        Invoice.status == InvoiceStatus.confirmed, Invoice.invoice_date.isnot(None))).all()
    agg: dict[str, dict] = defaultdict(lambda: {"total": Z, "count": 0})
    for d, t in rows:
        k = d.strftime("%Y-%m")
        agg[k]["total"] += t or Z
        agg[k]["count"] += 1
    series = [{"period": k, **agg[k]} for k in sorted(agg)]
    for s in series:
        m = db.scalar(select(VendorMetric).where(VendorMetric.vendor_id == v.id, VendorMetric.period == s["period"]))
        payload = {"total": str(s["total"]), "count": s["count"]}
        if m:
            m.metrics = payload
        else:
            db.add(VendorMetric(vendor_id=v.id, organization_id=ctx.org_id, period=s["period"], metrics=payload))
    db.commit()
    trend = None
    if len(series) >= 3:
        recent = sum((s["total"] for s in series[-3:]), Z) / 3
        earlier = series[:-3]
        if earlier:
            base = sum((s["total"] for s in earlier), Z) / len(earlier)
            trend = {"recent_3_month_avg": recent.quantize(Decimal("0.01")), "earlier_avg": base.quantize(Decimal("0.01")),
                     "change_pct": float((recent - base) / base * 100) if base else None}
    return {"vendor_id": str(v.id), "monthly": series, "trend": trend}
