import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import OrgContext, audit, client_ip, require
from app.ml.anomaly import run_isolation_forest
from app.ml.forecast import build_forecast
from app.ml.health import compute_health
from app.models import AnomalyAlert, AssistantLog, AuditLog, Invoice
from app.schemas import AlertUpdate, AssistantIn
from app.security import rate_limiter
from app.services import analytics as A
from app.services.assistant import answer

router = APIRouter(prefix="/analytics", tags=["analytics"])
assistant_router = APIRouter(prefix="/assistant", tags=["assistant"])
audit_router = APIRouter(tags=["audit"])


@router.get("/dashboard")
def dashboard(ctx: OrgContext = Depends(require("analytics:read")), db: Session = Depends(get_db)):
    return A.dashboard(db, ctx.org_id)


@router.get("/expenses")
def expenses(ctx: OrgContext = Depends(require("analytics:read")), db: Session = Depends(get_db),
             period: str = Query(default="this_year", pattern="^(this_month|last_month|this_quarter|this_year|last_30_days|all_time)$")):
    s, e, label = A.period_bounds(period)
    return {"period": label, "spend": A.spend(db, ctx.org_id, s, e), "gst": A.gst_paid(db, ctx.org_id, s, e),
            "categories": A.by_category(db, ctx.org_id, s, e), "vendors": A.top_vendors(db, ctx.org_id, s, e, 10),
            "monthly": A.monthly_trend(db, ctx.org_id, 12), "change": A.expense_change(db, ctx.org_id)}


@router.get("/forecast")
def forecast(ctx: OrgContext = Depends(require("analytics:read")), db: Session = Depends(get_db), horizon: int = Query(default=3, ge=1, le=6)):
    out = build_forecast(db, ctx.org_id, horizon)
    db.commit()
    return out


@router.get("/anomalies")
def anomalies(ctx: OrgContext = Depends(require("analytics:read")), db: Session = Depends(get_db),
              status: str = Query(default="open", pattern="^(open|dismissed|resolved|all)$")):
    q = select(AnomalyAlert, Invoice).outerjoin(Invoice, Invoice.id == AnomalyAlert.invoice_id).where(AnomalyAlert.organization_id == ctx.org_id)
    if status != "all":
        q = q.where(AnomalyAlert.status == status)
    rows = db.execute(q.order_by(AnomalyAlert.score.desc(), AnomalyAlert.created_at.desc()).limit(200)).all()
    return {"note": "Alerts highlight unusual activity for review. An alert is not evidence of fraud.",
            "alerts": [{"id": str(a.id), "kind": a.kind, "score": float(a.score), "explanation": a.explanation, "evidence": a.evidence,
                        "recommended_action": a.recommended_action, "status": a.status, "created_at": a.created_at,
                        "invoice": {"id": str(i.id), "invoice_number": i.invoice_number, "vendor_name": i.vendor_name, "total": i.total,
                                    "invoice_date": i.invoice_date} if i else None} for a, i in rows]}


@router.post("/anomalies/scan")
def scan(request: Request, ctx: OrgContext = Depends(require("invoice:confirm")), db: Session = Depends(get_db)):
    out = run_isolation_forest(db, ctx.org_id)
    audit(db, "anomaly.scan", user_id=ctx.user.id, org_id=ctx.org_id, ip=client_ip(request), details=out)
    db.commit()
    return out


@router.patch("/anomalies/{alert_id}")
def update_alert(alert_id: uuid.UUID, body: AlertUpdate, request: Request, ctx: OrgContext = Depends(require("invoice:review")), db: Session = Depends(get_db)):
    a = db.scalar(select(AnomalyAlert).where(AnomalyAlert.id == alert_id, AnomalyAlert.organization_id == ctx.org_id))
    if not a:
        raise HTTPException(404, "Alert not found")
    a.status = body.status
    audit(db, "anomaly.update", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="anomaly", entity_id=a.id, ip=client_ip(request), details={"status": body.status})
    db.commit()
    return {"id": str(a.id), "status": a.status}


@router.get("/health-score")
def health(ctx: OrgContext = Depends(require("analytics:read")), db: Session = Depends(get_db)):
    return compute_health(db, ctx.org_id)


# ---------------------------------------------------------------- assistant
@assistant_router.post("/query")
def assistant_query(body: AssistantIn, ctx: OrgContext = Depends(require("assistant:use")), db: Session = Depends(get_db)):
    if not rate_limiter.hit(f"assistant:{ctx.user.id}", 30):
        raise HTTPException(429, "Too many questions. Please wait a minute.")
    res = answer(db, ctx.org_id, ctx.org.name, body.query, body.language)
    db.add(AssistantLog(user_id=ctx.user.id, organization_id=ctx.org_id, query=body.query, language=res["language"], tool=res["tool"],
                        answer=res["answer"], result_reference={"period": res["period"], "sources": res["sources"], "interpreter": res["interpreter"]}))
    db.commit()
    return res


@assistant_router.get("/history")
def assistant_history(ctx: OrgContext = Depends(require("assistant:use")), db: Session = Depends(get_db), limit: int = Query(default=30, le=100)):
    rows = db.scalars(select(AssistantLog).where(AssistantLog.organization_id == ctx.org_id, AssistantLog.user_id == ctx.user.id)
                      .order_by(AssistantLog.created_at.desc()).limit(limit)).all()
    return [{"id": str(r.id), "query": r.query, "answer": r.answer, "language": r.language, "tool": r.tool, "created_at": r.created_at,
             "result_reference": r.result_reference} for r in reversed(rows)]


# ---------------------------------------------------------------- audit
@audit_router.get("/audit-logs")
def audit_logs(ctx: OrgContext = Depends(require("audit:read")), db: Session = Depends(get_db), page: int = Query(default=1, ge=1),
               page_size: int = Query(default=50, ge=1, le=200), action: str | None = Query(default=None, max_length=60)):
    from app.models import User

    q = select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.user_id).where(AuditLog.organization_id == ctx.org_id)
    if action:
        q = q.where(AuditLog.action.ilike(f"{action}%"))
    rows = db.execute(q.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return [{"id": str(a.id), "action": a.action, "user": n, "entity_type": a.entity_type, "entity_id": a.entity_id, "ip_address": a.ip_address,
             "details": a.details, "created_at": a.created_at} for a, n in rows]


@router.get("/transactions")
def transactions(ctx: OrgContext = Depends(require("invoice:read")), db: Session = Depends(get_db),
                 status: str = Query(default="all", pattern="^(all|pending|partial|paid|overdue)$"),
                 page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100)):
    """Payables ledger: one row per confirmed invoice with its payment state."""
    from datetime import date as _date

    from sqlalchemy import func as _f

    from app.models import Payment

    q = select(Payment, Invoice).join(Invoice, Invoice.id == Payment.invoice_id).where(Payment.organization_id == ctx.org_id)
    if status == "overdue":
        q = q.where(Payment.status != "paid", Payment.due_date < _date.today())
    elif status != "all":
        q = q.where(Payment.status == status)
    total = db.scalar(select(_f.count()).select_from(q.subquery()))
    rows = db.execute(q.order_by(Payment.paid_date.desc().nulls_first(), Payment.due_date.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    today = _date.today()
    return {"total": total, "page": page, "page_size": page_size, "items": [{
        "invoice_id": str(i.id), "invoice_number": i.invoice_number, "vendor_name": i.vendor_name, "vendor_id": str(i.vendor_id) if i.vendor_id else None,
        "invoice_date": i.invoice_date, "due_date": p.due_date, "paid_date": p.paid_date, "amount": p.amount, "amount_paid": p.amount_paid,
        "outstanding": p.amount - p.amount_paid, "status": p.status, "reference": p.reference, "category": i.category,
        "overdue": p.status != "paid" and p.due_date is not None and p.due_date < today, "is_demo": i.is_demo} for p, i in rows]}
