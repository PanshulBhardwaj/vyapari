"""Anomaly detection = explainable business rules + robust statistics per vendor, and an
Isolation Forest over the organisation's invoice history once there is enough data.

An anomaly is a reason to look, not evidence of fraud. Wording reflects that everywhere.
"""
import math
import statistics
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import AnomalyAlert, Invoice, InvoiceStatus, ValidationResult, ValidationStatus, Vendor

MIN_VENDOR_HISTORY = 4


def _inr(v) -> str:
    from app.services.assistant import inr

    return inr(Decimal(str(round(float(v), 2))))

MIN_IFOREST_ROWS = 30
ROBUST_Z = 3.5


def _robust_z(x: float, values: list[float]) -> float:
    med = statistics.median(values)
    mad = statistics.median([abs(v - med) for v in values]) or (statistics.pstdev(values) or 1.0) / 1.4826
    return 0.6745 * (x - med) / mad if mad else 0.0


def _alert(db, inv, kind, score, explanation, evidence, action):
    db.add(AnomalyAlert(organization_id=inv.organization_id, invoice_id=inv.id, kind=kind, score=round(min(max(score, 0), 1), 4),
                        explanation=explanation, evidence=evidence, recommended_action=action))


def check_invoice(db: Session, inv: Invoice) -> None:
    """Rule/statistics checks run when an invoice is confirmed."""
    db.execute(delete(AnomalyAlert).where(AnomalyAlert.invoice_id == inv.id, AnomalyAlert.status == "open", AnomalyAlert.kind != "statistical_outlier"))
    confirmed = select(Invoice).where(Invoice.organization_id == inv.organization_id, Invoice.status == InvoiceStatus.confirmed, Invoice.id != inv.id)
    total = float(inv.total or 0)

    # 1. Unusually high value vs this vendor's history (or the organisation's, if the vendor is new)
    hist = [float(x.total) for x in db.scalars(confirmed.where(Invoice.vendor_id == inv.vendor_id)).all() if x.total] if inv.vendor_id else []
    if len(hist) >= MIN_VENDOR_HISTORY:
        z = _robust_z(total, hist)
        if z > ROBUST_Z:
            med = statistics.median(hist)
            _alert(db, inv, "high_value_vs_vendor", min(z / 10, 1),
                   f"{_inr(total)} is {total / med:.1f}× this vendor's typical invoice (median {_inr(med)} over {len(hist)} invoices).",
                   {"robust_z": round(z, 2), "vendor_median": round(med, 2), "history_count": len(hist)},
                   "Check the quantity and rate against the purchase order or delivery note before paying.")
    else:
        org_hist = [float(x.total) for x in db.scalars(confirmed).all() if x.total]
        if len(org_hist) >= 10:
            p95 = float(np.percentile(org_hist, 95))
            med = statistics.median(org_hist)
            if total > p95 and total > 3 * med:
                _alert(db, inv, "high_value_new_vendor", min(total / (p95 * 3), 1),
                       f"{_inr(total)} from a vendor with little history is above 95% of your invoices (95th percentile {_inr(p95)}).",
                       {"org_p95": round(p95, 2), "org_median": round(med, 2), "vendor_history": len(hist)},
                       "Confirm the vendor and the order were expected before approving payment.")

    # 2. Tax inconsistencies that were overridden at confirmation
    failed = db.scalars(select(ValidationResult).where(ValidationResult.invoice_id == inv.id, ValidationResult.status == ValidationStatus.failed,
                                                       ValidationResult.rule_id.in_(["GST-006", "GST-007", "GST-008", "GST-009", "GST-010", "GST-005"]))).all()
    if failed:
        _alert(db, inv, "tax_inconsistency", 0.7, "Tax amounts on this invoice do not reconcile: " + " ".join(f.explanation for f in failed[:2]),
               {"rules": [f.rule_id for f in failed]}, "Ask the vendor for a corrected invoice or credit note before claiming input tax credit.")

    # 3. Repeated invoice number from the same vendor
    if inv.vendor_gstin and inv.invoice_number_normalized:
        n = db.scalar(select(func.count()).select_from(confirmed.where(Invoice.vendor_gstin == inv.vendor_gstin,
                                                                        Invoice.invoice_number_normalized == inv.invoice_number_normalized).subquery()))
        if n:
            _alert(db, inv, "repeated_invoice_number", 0.9, f"Invoice number {inv.invoice_number} from this vendor was already recorded {n} time(s).",
                   {"previous_count": n}, "Make sure this is not a second payment for the same bill.")

    # 4. Vendor details changed (same GSTIN, different name)
    if inv.vendor_id:
        v = db.get(Vendor, inv.vendor_id)
        names = {n.strip().lower() for n in (v.known_names or []) if n}
        if len(names) > 1 and inv.vendor_name and hist:
            _alert(db, inv, "vendor_detail_change", 0.5, f"This GSTIN has appeared with {len(names)} different vendor names: {', '.join(sorted(v.known_names))}.",
                   {"names": v.known_names}, "Verify the vendor's legal name and bank details have not changed unexpectedly.")

    # 5. Purchase frequency and 6. spending jump for this vendor
    if inv.vendor_id and inv.invoice_date:
        d0 = inv.invoice_date
        rows = db.execute(select(Invoice.invoice_date, Invoice.total).where(Invoice.organization_id == inv.organization_id, Invoice.vendor_id == inv.vendor_id,
                                                                           Invoice.status == InvoiceStatus.confirmed, Invoice.invoice_date >= d0 - timedelta(days=120),
                                                                           Invoice.invoice_date <= d0)).all()
        recent = [r for r in rows if r[0] > d0 - timedelta(days=30)]
        prior = [r for r in rows if r[0] <= d0 - timedelta(days=30)]
        if len(prior) >= 3:
            avg_count = len(prior) / 3
            avg_spend = float(sum((r[1] or 0) for r in prior)) / 3
            cur_count = len(recent) + 1
            cur_spend = float(sum((r[1] or 0) for r in recent)) + total
            if cur_count >= 3 and cur_count > 3 * avg_count:
                _alert(db, inv, "purchase_frequency", min(cur_count / (6 * avg_count), 1),
                       f"{cur_count} invoices from this vendor in 30 days versus about {avg_count:.1f} per month before.",
                       {"last_30_days": cur_count, "prior_monthly_avg": round(avg_count, 2)}, "Check whether these orders were all authorised.")
            if avg_spend > 0 and cur_spend > 2.5 * avg_spend:
                _alert(db, inv, "vendor_spend_jump", min(cur_spend / (5 * avg_spend), 1),
                       f"Spending with this vendor in the last 30 days ({_inr(cur_spend)}) is {cur_spend / avg_spend:.1f}× the previous 3-month monthly average.",
                       {"last_30_days": round(cur_spend, 2), "prior_monthly_avg": round(avg_spend, 2)}, "Review whether the increase was planned.")


FEATURES = ["log_total", "tax_ratio", "vendor_z", "days_since_prev", "day_of_month"]


def run_isolation_forest(db: Session, org_id) -> dict:
    """Fit an Isolation Forest on confirmed invoices and raise alerts for the strongest outliers."""
    from sklearn.ensemble import IsolationForest

    invs = db.scalars(select(Invoice).where(Invoice.organization_id == org_id, Invoice.status == InvoiceStatus.confirmed,
                                            Invoice.total.isnot(None), Invoice.invoice_date.isnot(None)).order_by(Invoice.invoice_date)).all()
    if len(invs) < MIN_IFOREST_ROWS:
        return {"status": "insufficient_data", "rows": len(invs), "required": MIN_IFOREST_ROWS,
                "message": f"Isolation Forest needs at least {MIN_IFOREST_ROWS} confirmed invoices; rule-based checks still run on every invoice."}
    by_vendor: dict = {}
    for i in invs:
        by_vendor.setdefault(i.vendor_id, []).append(i)
    X, rows = [], []
    for i in invs:
        hist = [float(x.total) for x in by_vendor[i.vendor_id] if x.id != i.id]
        vz = _robust_z(float(i.total), hist) if len(hist) >= 3 else 0.0
        prev = [x.invoice_date for x in by_vendor[i.vendor_id] if x.invoice_date < i.invoice_date]
        dsp = (i.invoice_date - max(prev)).days if prev else 60
        tax = float((i.cgst or 0) + (i.sgst or 0) + (i.igst or 0))
        tv = float(i.taxable_value or i.total)
        X.append([math.log1p(float(i.total)), tax / tv if tv else 0, max(min(vz, 20), -20), min(dsp, 365), i.invoice_date.day])
        rows.append(i)
    X = np.array(X)
    model = IsolationForest(n_estimators=200, contamination=0.05, random_state=42).fit(X)
    raw = -model.score_samples(X)  # higher = more anomalous
    lo, hi = raw.min(), raw.max()
    norm = (raw - lo) / (hi - lo) if hi > lo else np.zeros_like(raw)
    flags = model.predict(X) == -1
    mu, sd = X.mean(axis=0), X.std(axis=0) + 1e-9
    db.execute(delete(AnomalyAlert).where(AnomalyAlert.organization_id == org_id, AnomalyAlert.kind == "statistical_outlier", AnomalyAlert.status == "open"))
    created = 0
    labels = {"log_total": "invoice amount", "tax_ratio": "tax-to-taxable ratio", "vendor_z": "deviation from vendor's usual amount",
              "days_since_prev": "gap since the vendor's previous invoice", "day_of_month": "day of month"}
    for idx in np.where(flags)[0]:
        z = (X[idx] - mu) / sd
        top = np.argsort(-np.abs(z))[:2]
        reason = "; ".join(f"{labels[FEATURES[j]]} is {'higher' if z[j] > 0 else 'lower'} than usual ({abs(z[j]):.1f} SD)" for j in top)
        inv = rows[idx]
        _alert(db, inv, "statistical_outlier", float(norm[idx]),
               f"Isolation Forest marks invoice {inv.invoice_number} as unusual compared with your other invoices: {reason}.",
               {"model": "IsolationForest", "contamination": 0.05, "feature_z": {FEATURES[j]: round(float(z[j]), 2) for j in range(len(FEATURES))}},
               "Review the supporting documents for this invoice.")
        created += 1
    return {"status": "ok", "rows": len(invs), "alerts": created}
