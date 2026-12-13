"""Read-only financial queries. Every function takes org_id from the authorised context,
never from user or model input. Shared by the dashboard API and the AI assistant."""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from app.models import AnomalyAlert, DuplicateCandidate, Invoice, InvoiceStatus, Organization, Payment, ReconciliationRecord, Vendor

Z = Decimal("0")
CONFIRMED = InvoiceStatus.confirmed


def _month_start(d: date) -> date:
    return d.replace(day=1)


def period_bounds(name: str, today: date | None = None) -> tuple[date, date, str]:
    t = today or date.today()
    ms = _month_start(t)
    if name == "last_month":
        end = ms - timedelta(days=1)
        return _month_start(end), end, end.strftime("%B %Y")
    if name == "this_quarter":
        q0 = date(t.year, 3 * ((t.month - 1) // 3) + 1, 1)
        return q0, t, f"this quarter ({q0.strftime('%b')}–{t.strftime('%b %Y')})"
    if name == "this_year":  # Indian financial year, April–March
        fy = date(t.year if t.month >= 4 else t.year - 1, 4, 1)
        return fy, t, f"FY {fy.year}-{str(fy.year + 1)[2:]} to date"
    if name == "last_30_days":
        return t - timedelta(days=30), t, "the last 30 days"
    if name == "all_time":
        return date(2000, 1, 1), t, "all time"
    return ms, t, t.strftime("%B %Y")


def _confirmed(org_id, start: date | None = None, end: date | None = None):
    s = select(Invoice).where(Invoice.organization_id == org_id, Invoice.status == CONFIRMED)
    if start:
        s = s.where(Invoice.invoice_date >= start)
    if end:
        s = s.where(Invoice.invoice_date <= end)
    return s


def spend(db: Session, org_id, start: date, end: date) -> dict:
    sub = _confirmed(org_id, start, end).subquery()
    total, taxable, n = db.execute(select(func.coalesce(func.sum(sub.c.total), Z), func.coalesce(func.sum(sub.c.taxable_value), Z), func.count())).one()
    return {"total": total, "taxable": taxable, "count": n}


def gst_paid(db: Session, org_id, start: date, end: date) -> dict:
    sub = _confirmed(org_id, start, end).subquery()
    c, s, i, ce = db.execute(select(*(func.coalesce(func.sum(getattr(sub.c, k)), Z) for k in ("cgst", "sgst", "igst", "cess")))).one()
    return {"cgst": c, "sgst": s, "igst": i, "cess": ce, "total": c + s + i + ce}


def top_vendors(db: Session, org_id, start: date | None, end: date | None, limit: int = 5) -> list[dict]:
    sub = _confirmed(org_id, start, end).subquery()
    rows = db.execute(select(sub.c.vendor_id, func.max(sub.c.vendor_name), func.sum(sub.c.total), func.count())
                      .group_by(sub.c.vendor_id).order_by(func.sum(sub.c.total).desc()).limit(limit)).all()
    return [{"vendor_id": str(v) if v else None, "name": n, "total": t, "count": c} for v, n, t, c in rows]


def vendor_payments(db: Session, org_id, start: date, end: date, limit: int = 5) -> list[dict]:
    rows = db.execute(select(Invoice.vendor_id, func.max(Invoice.vendor_name), func.sum(Payment.amount_paid))
                      .join(Payment, Payment.invoice_id == Invoice.id)
                      .where(Invoice.organization_id == org_id, Payment.paid_date >= start, Payment.paid_date <= end, Payment.amount_paid > 0)
                      .group_by(Invoice.vendor_id).order_by(func.sum(Payment.amount_paid).desc()).limit(limit)).all()
    return [{"vendor_id": str(v) if v else None, "name": n, "paid": p} for v, n, p in rows]


def outstanding(db: Session, org_id) -> dict:
    amt, n = db.execute(select(func.coalesce(func.sum(Payment.amount - Payment.amount_paid), Z), func.count())
                        .where(Payment.organization_id == org_id, Payment.status != "paid")).one()
    overdue = db.scalar(select(func.coalesce(func.sum(Payment.amount - Payment.amount_paid), Z))
                        .where(Payment.organization_id == org_id, Payment.status != "paid", Payment.due_date < date.today()))
    return {"total": amt, "count": n, "overdue": overdue}


def upcoming_payments(db: Session, org_id, days: int = 30, limit: int = 10) -> list[dict]:
    t = date.today()
    rows = db.execute(select(Payment, Invoice).join(Invoice, Invoice.id == Payment.invoice_id)
                      .where(Payment.organization_id == org_id, Payment.status != "paid", Payment.due_date <= t + timedelta(days=days))
                      .order_by(Payment.due_date).limit(limit)).all()
    return [{"invoice_id": str(i.id), "invoice_number": i.invoice_number, "vendor": i.vendor_name, "due_date": p.due_date,
             "amount_due": p.amount - p.amount_paid, "overdue": bool(p.due_date and p.due_date < t)} for p, i in rows]


def attention(db: Session, org_id) -> dict:
    counts = dict(db.execute(select(Invoice.status, func.count()).where(Invoice.organization_id == org_id).group_by(Invoice.status)).all())
    dups = db.scalar(select(func.count(func.distinct(DuplicateCandidate.invoice_id))).where(DuplicateCandidate.organization_id == org_id,
                                                                                         DuplicateCandidate.status == "open"))
    anomalies = db.scalar(select(func.count()).select_from(AnomalyAlert).where(AnomalyAlert.organization_id == org_id, AnomalyAlert.status == "open"))
    review = db.scalars(select(Invoice).where(Invoice.organization_id == org_id, Invoice.status.in_([InvoiceStatus.needs_review, InvoiceStatus.failed]))
                        .order_by(Invoice.created_at.desc()).limit(8)).all()
    return {"needs_review": counts.get(InvoiceStatus.needs_review, 0), "failed": counts.get(InvoiceStatus.failed, 0),
            "processing": counts.get(InvoiceStatus.processing, 0) + counts.get(InvoiceStatus.uploaded, 0),
            "possible_duplicates": dups, "open_anomalies": anomalies,
            "queue": [{"id": str(i.id), "invoice_number": i.invoice_number, "vendor": i.vendor_name, "total": i.total, "status": i.status.value,
                       "message": i.status_message, "validation_status": i.validation_status.value if i.validation_status else None} for i in review]}


def by_category(db: Session, org_id, start: date | None, end: date | None) -> list[dict]:
    sub = _confirmed(org_id, start, end).subquery()
    cat = func.coalesce(sub.c.category, literal_column("'Uncategorised'")).label("cat")
    rows = db.execute(select(cat, func.sum(sub.c.total), func.count()).group_by(cat).order_by(func.sum(sub.c.total).desc())).all()
    return [{"category": c, "total": t, "count": n} for c, t, n in rows]


def monthly_trend(db: Session, org_id, months: int = 12) -> list[dict]:
    t = date.today()
    start = _month_start(t)
    for _ in range(months - 1):
        start = _month_start(start - timedelta(days=1))
    sub = _confirmed(org_id, start, t).subquery()
    ym = func.to_char(sub.c.invoice_date, "YYYY-MM")
    rows = dict((k, (tot, tax)) for k, tot, tax in db.execute(
        select(ym, func.sum(sub.c.total), func.sum(func.coalesce(sub.c.cgst, 0) + func.coalesce(sub.c.sgst, 0) + func.coalesce(sub.c.igst, 0))).group_by(ym)).all())
    out, d = [], start
    for _ in range(months):
        k = d.strftime("%Y-%m")
        tot, tax = rows.get(k, (Z, Z))
        out.append({"period": k, "label": d.strftime("%b %y"), "total": tot or Z, "gst": tax or Z})
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def expense_change(db: Session, org_id) -> dict:
    cs, ce, cl = period_bounds("this_month")
    ps, pe, pl = period_bounds("last_month")
    # Compare like-for-like: the same number of days into each month
    pe_cmp = min(pe, ps + (ce - cs))
    cur, prev = spend(db, org_id, cs, ce), spend(db, org_id, ps, pe_cmp)

    def grouped(col, s, e):
        sub = _confirmed(org_id, s, e).subquery()
        c = getattr(sub.c, col)
        return {k or "Uncategorised": v for k, v in db.execute(select(c, func.sum(sub.c.total)).group_by(c)).all()}

    drivers = []
    for col, label in (("category", "category"), ("vendor_name", "vendor")):
        a, b = grouped(col, cs, ce), grouped(col, ps, pe_cmp)
        for k in set(a) | set(b):
            delta = (a.get(k) or Z) - (b.get(k) or Z)
            if delta:
                drivers.append({"type": label, "name": k, "current": a.get(k) or Z, "previous": b.get(k) or Z, "change": delta})
    drivers.sort(key=lambda x: abs(x["change"]), reverse=True)
    return {"current": cur, "previous": prev, "current_label": cl, "previous_label": f"{pl} (days 1–{pe_cmp.day})",
            "change": cur["total"] - prev["total"], "drivers": drivers[:6]}


def gst_status(db: Session, org_id) -> dict:
    rows = dict(db.execute(select(ReconciliationRecord.status, func.count()).where(ReconciliationRecord.organization_id == org_id)
                           .group_by(ReconciliationRecord.status)).all())
    vstatus = dict(db.execute(select(Invoice.validation_status, func.count()).where(Invoice.organization_id == org_id, Invoice.status == CONFIRMED)
                              .group_by(Invoice.validation_status)).all())
    return {"reconciliation": rows, "validation": {(k.value if k else "not_run"): v for k, v in vstatus.items()}}


def dashboard(db: Session, org_id) -> dict:
    org = db.get(Organization, org_id)
    ms, me, ml = period_bounds("this_month")
    ls, le, ll = period_bounds("last_month")
    opening = (org.settings or {}).get("opening_cash_balance")
    cash = None
    if opening is not None:
        paid = db.scalar(select(func.coalesce(func.sum(Payment.amount_paid), Z)).where(Payment.organization_id == org_id))
        cash = {"value": Decimal(str(opening)) - paid, "basis": "Opening balance from settings minus vendor payments recorded in VyaparAI. "
                                                                 "Income is not tracked yet, so this is a lower bound.", "is_estimate": True}
    recent = db.scalars(select(Invoice).where(Invoice.organization_id == org_id).order_by(Invoice.created_at.desc()).limit(8)).all()
    demo = db.scalar(select(func.count()).select_from(Invoice).where(Invoice.organization_id == org_id, Invoice.is_demo.is_(True)))
    return {
        "period_label": ml,
        "spend_this_month": spend(db, org_id, ms, me), "spend_last_month": spend(db, org_id, ls, le),
        "gst_this_month": gst_paid(db, org_id, ms, me),
        "outstanding": outstanding(db, org_id), "upcoming": upcoming_payments(db, org_id, 30, 6),
        "monthly_trend": monthly_trend(db, org_id, 12), "categories": by_category(db, org_id, *period_bounds("this_year")[:2]),
        "top_vendors": top_vendors(db, org_id, *period_bounds("this_year")[:2]), "attention": attention(db, org_id),
        "gst_status": gst_status(db, org_id), "cash_position": cash,
        "income": None, "income_note": "Sales/income invoices are not recorded yet; VyaparAI currently tracks purchases and payables.",
        "recent": [{"id": str(i.id), "invoice_number": i.invoice_number, "vendor": i.vendor_name, "date": i.invoice_date, "total": i.total,
                    "status": i.status.value, "category": i.category} for i in recent],
        "vendor_count": db.scalar(select(func.count()).select_from(Vendor).where(Vendor.organization_id == org_id)),
        "contains_demo_data": bool(demo),
    }
