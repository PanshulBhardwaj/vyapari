"""Explainable 0–100 financial health indicator.

Four equally weighted components (an initial design choice, not an industry standard).
Components without enough data are excluded and the remaining weights re-normalised.
This is an informational indicator — not a credit score, rating or lending decision.
"""
import statistics
from datetime import date, datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml.forecast import monthly_series
from app.models import FinancialScore, Invoice, InvoiceStatus, Payment, ReconciliationRecord

DISCLAIMER = "Informational business-health indicator only. Not a credit score, formal rating or lending decision."


def _payment_discipline(db, org_id):
    rows = db.execute(select(Payment.due_date, Payment.paid_date, Payment.status).where(Payment.organization_id == org_id)).all()
    due = [r for r in rows if r.due_date and (r.status == "paid" or r.due_date < date.today())]
    if len(due) < 5:
        return None, f"Needs at least 5 payments that are due or paid ({len(due)} so far)."
    on_time = sum(1 for r in due if r.status == "paid" and r.paid_date and r.paid_date <= r.due_date)
    overdue_open = sum(1 for r in due if r.status != "paid")
    ratio = on_time / len(due)
    return ratio * 100, f"{on_time} of {len(due)} due payments were paid on or before the due date; {overdue_open} are overdue and unpaid."


def _expense_stability(db, org_id):
    s = [v for _, v in monthly_series(db, org_id)][-12:]
    if len(s) < 4 or not any(s):
        return None, f"Needs at least 4 complete months of confirmed invoices ({len(s)} so far)."
    mean = statistics.mean(s)
    cv = statistics.pstdev(s) / mean if mean else 1
    return max(0.0, 100 * (1 - min(cv, 1))), f"Monthly purchase spend varies by {cv * 100:.0f}% around its average (coefficient of variation) over {len(s)} months."


def _gst_recon(db, org_id):
    rows = dict(db.execute(select(ReconciliationRecord.status, func.count()).where(ReconciliationRecord.organization_id == org_id)
                           .group_by(ReconciliationRecord.status)).all())
    n = sum(rows.values())
    if n < 5:
        return None, "Import a GSTR-2B file and run reconciliation to score this component."
    good = rows.get("matched", 0) + 0.5 * rows.get("partially_matched", 0)
    return 100 * good / n, f"{rows.get('matched', 0)} of {n} reconciliation records matched fully; {rows.get('partially_matched', 0)} partially."


def _invoice_mgmt(db, org_id):
    rows = dict(db.execute(select(Invoice.status, func.count()).where(Invoice.organization_id == org_id).group_by(Invoice.status)).all())
    n = sum(rows.values())
    if n < 5:
        return None, f"Needs at least 5 uploaded invoices ({n} so far)."
    confirmed = rows.get(InvoiceStatus.confirmed, 0)
    backlog = rows.get(InvoiceStatus.needs_review, 0) + rows.get(InvoiceStatus.failed, 0)
    clean = db.scalar(select(func.count()).select_from(Invoice).where(Invoice.organization_id == org_id, Invoice.status == InvoiceStatus.confirmed,
                                                                       Invoice.override_reason.is_(None)))
    score = 100 * (0.6 * confirmed / max(n - rows.get(InvoiceStatus.rejected, 0), 1) + 0.4 * (clean / confirmed if confirmed else 0))
    return score, f"{confirmed} confirmed, {backlog} waiting for review or failed; {clean} confirmed without overriding a validation failure."


COMPONENTS = [
    ("payment_discipline", "Payment discipline", _payment_discipline, "Pay vendors by the due date; record payments in VyaparAI as you make them."),
    ("expense_stability", "Expense stability", _expense_stability, "Spreading large purchases across months raises this component."),
    ("gst_reconciliation", "GST reconciliation", _gst_recon, "Import GSTR-2B every month and follow up mismatches with vendors."),
    ("invoice_management", "Invoice management", _invoice_mgmt, "Clear the review queue weekly and fix validation failures instead of overriding them."),
]


def compute_health(db: Session, org_id, persist: bool = True) -> dict:
    comps, avail = [], []
    for key, label, fn, tip in COMPONENTS:
        val, reason = fn(db, org_id)
        comps.append({"key": key, "label": label, "score": round(val) if val is not None else None, "reason": reason,
                      "suggestion": tip if val is None or val < 75 else None, "weight": None})
        if val is not None:
            avail.append(val)
    if not avail:
        return {"status": "insufficient_data", "score": None, "components": comps, "disclaimer": DISCLAIMER,
                "calculated_at": datetime.now(timezone.utc).isoformat()}
    w = 1 / len(avail)
    for c in comps:
        c["weight"] = round(w, 3) if c["score"] is not None else 0
    score = round(sum(avail) * w)
    out = {"status": "ok" if len(avail) == 4 else "partial", "score": score, "components": comps, "disclaimer": DISCLAIMER,
           "method": "Equal weights across available components (design choice, not an industry standard).",
           "calculated_at": datetime.now(timezone.utc).isoformat()}
    if persist:
        db.add(FinancialScore(organization_id=org_id, score=score, breakdown={"components": comps}))
        db.commit()
    return out
