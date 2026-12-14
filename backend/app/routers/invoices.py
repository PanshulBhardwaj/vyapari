import csv
import io
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import jwt
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.deps import OrgContext, audit, client_ip, get_current_user, require, resolve_org_access
from app.jobs import enqueue_invoice
from app.models import (
    AnomalyAlert, Document, DuplicateCandidate, ExtractionResult, IdempotencyKey, Invoice, InvoiceStatus, Payment,
    ProcessingJob, User, ValidationResult, ValidationStatus,
)
from app.schemas import (
    ConfirmIn, DuplicateDecisionIn, DuplicateOut, ExtractionOut, InvoiceDetail, InvoicePatch, InvoiceSummary, ItemOut, JobOut, Page,
    PaymentIn, RejectIn, ValidationOut,
)
from app.security import create_file_token, decode_token
from app.services import duplicates
from app.services.files import UploadRejected, safe_filename, validate_upload
from app.services.invoices import apply_fields, run_validation, upsert_vendor
from app.services.storage import get_storage

router = APIRouter(prefix="/invoices", tags=["invoices"])
files_router = APIRouter(prefix="/files", tags=["files"])


def _get_invoice(db: Session, ctx: OrgContext, invoice_id: uuid.UUID, lock=False) -> Invoice:
    # Organisation filter in the query itself: an id from another tenant is simply "not found".
    q = select(Invoice).where(Invoice.id == invoice_id, Invoice.organization_id == ctx.org_id).options(selectinload(Invoice.items))
    if lock:
        q = q.with_for_update()
    inv = db.scalar(q)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv


def _summary(inv: Invoice, dup_ids: set, anomaly_counts: dict) -> InvoiceSummary:
    return InvoiceSummary.model_validate(inv).model_copy(update={"has_duplicates": inv.id in dup_ids, "open_anomalies": anomaly_counts.get(inv.id, 0)})


def _detail(db: Session, inv: Invoice) -> InvoiceDetail:
    dups = db.scalars(select(DuplicateCandidate).where(DuplicateCandidate.invoice_id == inv.id).order_by(DuplicateCandidate.score.desc())).all()
    dup_out = []
    for d in dups:
        other = db.get(Invoice, d.duplicate_of_id)
        dup_out.append(DuplicateOut.model_validate(d).model_copy(update={"duplicate_of_number": other.invoice_number if other else None}))
    doc = db.scalar(select(Document).where(Document.invoice_id == inv.id))
    pay = db.scalar(select(Payment).where(Payment.invoice_id == inv.id))
    alerts = db.scalars(select(AnomalyAlert).where(AnomalyAlert.invoice_id == inv.id).order_by(AnomalyAlert.created_at.desc())).all()
    extraction = db.scalars(select(ExtractionResult).where(ExtractionResult.invoice_id == inv.id).order_by(ExtractionResult.created_at)).all()
    return InvoiceDetail.model_validate(inv).model_copy(update={
        "items": [ItemOut.model_validate(i) for i in inv.items],
        "validations": [ValidationOut.model_validate(v) for v in db.scalars(select(ValidationResult).where(ValidationResult.invoice_id == inv.id)).all()],
        "extraction": [ExtractionOut.model_validate(e) for e in extraction],
        "duplicates": dup_out,
        "has_duplicates": any(d.status == "open" for d in dups),
        "document": {"id": str(doc.id), "filename": doc.original_filename, "mime_type": doc.mime_type, "size_bytes": doc.size_bytes,
                     "ocr_engine": doc.ocr_engine, "ocr_confidence": float(doc.ocr_confidence) if doc.ocr_confidence is not None else None} if doc else None,
        "payment": {"amount": str(pay.amount), "amount_paid": str(pay.amount_paid), "due_date": pay.due_date, "paid_date": pay.paid_date,
                    "status": pay.status} if pay else None,
        "anomalies": [{"id": str(a.id), "kind": a.kind, "score": float(a.score), "explanation": a.explanation, "evidence": a.evidence,
                       "recommended_action": a.recommended_action, "status": a.status} for a in alerts],
        "open_anomalies": sum(1 for a in alerts if a.status == "open"),
    })


# ---------------------------------------------------------------- upload
@router.post("/upload", status_code=202)
async def upload(request: Request, file: UploadFile = File(...), ctx: OrgContext = Depends(require("invoice:upload")),
                 db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    if idempotency_key:
        prev = db.scalar(select(IdempotencyKey).where(IdempotencyKey.user_id == ctx.user.id, IdempotencyKey.key == idempotency_key[:100],
                                                      IdempotencyKey.endpoint == f"upload:{ctx.org_id}"))
        if prev:
            return prev.response
    data = await file.read()
    name = safe_filename(file.filename or "invoice")
    try:
        mime, checksum = validate_upload(name, file.content_type, data)
    except UploadRejected as e:
        audit(db, "invoice.upload_rejected", user_id=ctx.user.id, org_id=ctx.org_id, ip=client_ip(request), details={"reason": str(e)})
        db.commit()
        raise HTTPException(422, str(e))

    exact = db.scalar(select(Document).where(Document.organization_id == ctx.org_id, Document.checksum == checksum))
    inv = Invoice(organization_id=ctx.org_id, uploaded_by=ctx.user.id, status=InvoiceStatus.uploaded)
    db.add(inv)
    db.flush()
    key = f"{ctx.org_id}/{inv.id}/{uuid.uuid4().hex}.{ {'application/pdf': 'pdf', 'image/png': 'png', 'image/jpeg': 'jpg'}[mime] }".replace(" ", "")
    get_storage().put(key, data)
    db.add(Document(organization_id=ctx.org_id, invoice_id=inv.id, storage_key=key, original_filename=name, checksum=checksum,
                    mime_type=mime, size_bytes=len(data)))
    db.add(ProcessingJob(organization_id=ctx.org_id, invoice_id=inv.id, stage="queued", progress=0))
    resp = {"invoice_id": str(inv.id), "status": "uploaded",
            "warning": "An identical file was uploaded before; it will be flagged as a possible duplicate." if exact else None}
    if idempotency_key:
        db.add(IdempotencyKey(user_id=ctx.user.id, key=idempotency_key[:100], endpoint=f"upload:{ctx.org_id}", response=resp))
    audit(db, "invoice.upload", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="invoice", entity_id=inv.id, ip=client_ip(request),
          details={"filename": name, "size": len(data), "mime": mime})
    db.commit()
    enqueue_invoice(str(inv.id))
    return resp


@router.get("/{invoice_id}/processing-status", response_model=JobOut)
def processing_status(invoice_id: uuid.UUID, ctx: OrgContext = Depends(require("invoice:read")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.invoice_id == inv.id).order_by(ProcessingJob.created_at.desc()))
    return JobOut(invoice_id=inv.id, status=inv.status.value, stage=job.stage if job else "none", progress=job.progress if job else 0,
                  error=job.error if job else None, llm_provider=job.llm_provider if job else None)


@router.post("/{invoice_id}/reprocess", status_code=202)
def reprocess(invoice_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(require("invoice:review")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id)
    if inv.status == InvoiceStatus.confirmed:
        raise HTTPException(409, "Confirmed invoices cannot be reprocessed")
    inv.status, inv.status_message = InvoiceStatus.uploaded, None
    db.add(ProcessingJob(organization_id=ctx.org_id, invoice_id=inv.id))
    audit(db, "invoice.reprocess", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="invoice", entity_id=inv.id, ip=client_ip(request))
    db.commit()
    enqueue_invoice(str(inv.id))
    return {"invoice_id": str(inv.id), "status": "uploaded"}


# ---------------------------------------------------------------- list / detail
SORTS = {"date": Invoice.invoice_date, "total": Invoice.total, "created": Invoice.created_at, "vendor": Invoice.vendor_name}


def _filtered(ctx: OrgContext, status, validation_status, q, vendor_id, date_from, date_to, category):
    stmt = select(Invoice).where(Invoice.organization_id == ctx.org_id)
    if status:
        stmt = stmt.where(Invoice.status == InvoiceStatus(status))
    if validation_status:
        stmt = stmt.where(Invoice.validation_status == ValidationStatus(validation_status))
    if vendor_id:
        stmt = stmt.where(Invoice.vendor_id == vendor_id)
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    if category:
        stmt = stmt.where(Invoice.category == category)
    if q:
        like = f"%{q[:60]}%"
        stmt = stmt.where(or_(Invoice.invoice_number.ilike(like), Invoice.vendor_name.ilike(like), Invoice.vendor_gstin.ilike(like)))
    return stmt


@router.get("", response_model=Page[InvoiceSummary])
def list_invoices(
    ctx: OrgContext = Depends(require("invoice:read")), db: Session = Depends(get_db),
    status: InvoiceStatus | None = None, validation_status: ValidationStatus | None = None, q: str | None = Query(default=None, max_length=60),
    vendor_id: uuid.UUID | None = None, date_from: date | None = None, date_to: date | None = None, category: str | None = None,
    sort: str = Query(default="created", pattern="^(date|total|created|vendor)$"), order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
):
    stmt = _filtered(ctx, status and status.value, validation_status and validation_status.value, q, vendor_id, date_from, date_to, category)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    col = SORTS[sort]
    stmt = stmt.order_by(col.desc().nulls_last() if order == "desc" else col.asc().nulls_last(), Invoice.id).offset((page - 1) * page_size).limit(page_size)
    rows = db.scalars(stmt).all()
    ids = [r.id for r in rows]
    dup_ids = set(db.scalars(select(DuplicateCandidate.invoice_id).where(DuplicateCandidate.invoice_id.in_(ids), DuplicateCandidate.status == "open")).all()) if ids else set()
    an = dict(db.execute(select(AnomalyAlert.invoice_id, func.count()).where(AnomalyAlert.invoice_id.in_(ids), AnomalyAlert.status == "open")
                         .group_by(AnomalyAlert.invoice_id)).all()) if ids else {}
    return Page(items=[_summary(r, dup_ids, an) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/export")
def export(request: Request, format: str = Query(default="csv", pattern="^(csv|xlsx|tally)$"), ctx: OrgContext = Depends(require("export")),
           db: Session = Depends(get_db), status: InvoiceStatus | None = None, date_from: date | None = None, date_to: date | None = None,
           q: str | None = Query(default=None, max_length=60)):
    if format == "tally":
        from app.services import tally

        # Only confirmed invoices are accounting entries.
        invs = db.scalars(_filtered(ctx, "confirmed", None, q, None, date_from, date_to, None).order_by(Invoice.invoice_date)).all()
        xml, skipped = tally.build(invs, ctx.org.settings or {})
        audit(db, "invoice.export", user_id=ctx.user.id, org_id=ctx.org_id, ip=client_ip(request),
              details={"format": "tally", "vouchers": len(invs) - len(skipped), "skipped": len(skipped)})
        db.commit()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        return Response(xml, media_type="application/xml", headers={
            "Content-Disposition": f'attachment; filename="vyaparai-tally-purchases-{stamp}.xml"',
            "X-Tally-Vouchers": str(len(invs) - len(skipped)), "X-Tally-Skipped": str(len(skipped)),
            "Access-Control-Expose-Headers": "X-Tally-Vouchers, X-Tally-Skipped"})
    rows = db.scalars(_filtered(ctx, status and status.value, None, q, None, date_from, date_to, None).order_by(Invoice.invoice_date.desc().nulls_last())).all()
    header = ["Invoice number", "Invoice date", "Due date", "Vendor", "Vendor GSTIN", "Category", "Taxable value", "CGST", "SGST", "IGST",
              "Cess", "Total", "Status", "Validation", "Demo data"]

    def cell(v):
        if v is None:
            return ""
        if isinstance(v, (Decimal, int)):
            return v
        s = str(v)
        # CSV/formula injection guard
        return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s

    data = [[cell(r.invoice_number), cell(r.invoice_date), cell(r.due_date), cell(r.vendor_name), cell(r.vendor_gstin), cell(r.category),
             cell(r.taxable_value), cell(r.cgst), cell(r.sgst), cell(r.igst), cell(r.cess), cell(r.total), r.status.value,
             r.validation_status.value if r.validation_status else "", "yes" if r.is_demo else "no"] for r in rows]
    audit(db, "invoice.export", user_id=ctx.user.id, org_id=ctx.org_id, ip=client_ip(request), details={"format": format, "rows": len(rows)})
    db.commit()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        w.writerows(data)
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="vyaparai-invoices-{stamp}.csv"'})
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Invoices"
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
    for row in data:
        ws.append([float(v) if isinstance(v, Decimal) else v for v in row])
    for col in "GHIJKL":
        for c in ws[col][1:]:
            c.number_format = "#,##0.00"
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="vyaparai-invoices-{stamp}.xlsx"'})


@router.get("/{invoice_id}", response_model=InvoiceDetail)
def get_invoice(invoice_id: uuid.UUID, ctx: OrgContext = Depends(require("invoice:read")), db: Session = Depends(get_db)):
    return _detail(db, _get_invoice(db, ctx, invoice_id))


# ---------------------------------------------------------------- review
@router.patch("/{invoice_id}", response_model=InvoiceDetail)
def review_update(invoice_id: uuid.UUID, body: InvoicePatch, request: Request, ctx: OrgContext = Depends(require("invoice:review")),
                  db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id, lock=True)
    if inv.status in (InvoiceStatus.confirmed, InvoiceStatus.processing, InvoiceStatus.uploaded):
        raise HTTPException(409, f"Invoice cannot be edited while {inv.status.value}")
    data = body.model_dump(exclude_unset=True, exclude={"items"})
    items = [i.model_dump() for i in body.items] if body.items is not None else None
    before = {f: getattr(inv, f) for f in data}
    changed = apply_fields(inv, data, items)
    now = datetime.now(timezone.utc)
    # Preserve extraction history: record the reviewer's value next to the original extraction.
    for f in changed:
        if f == "items":
            continue
        er = db.scalar(select(ExtractionResult).where(ExtractionResult.invoice_id == inv.id, ExtractionResult.field_name == f)
                       .order_by(ExtractionResult.created_at.desc()))
        if er:
            er.reviewed_value, er.reviewed_by, er.reviewed_at = (None if getattr(inv, f) is None else str(getattr(inv, f))), ctx.user.id, now
        else:
            db.add(ExtractionResult(invoice_id=inv.id, field_name=f, extracted_value=None, reviewed_value=str(getattr(inv, f)),
                                    reviewed_by=ctx.user.id, reviewed_at=now, source="manual"))
    run_validation(db, inv)
    db.flush()
    duplicates.find_duplicates(db, inv)
    inv.status = InvoiceStatus.needs_review
    audit(db, "invoice.review_edit", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="invoice", entity_id=inv.id, ip=client_ip(request),
          details={"fields": changed, "before": {k: str(v) if v is not None else None for k, v in before.items() if k in changed}})
    db.commit()
    return _detail(db, inv)


@router.post("/{invoice_id}/validate", response_model=InvoiceDetail)
def revalidate(invoice_id: uuid.UUID, ctx: OrgContext = Depends(require("invoice:review")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id)
    run_validation(db, inv)
    db.commit()
    return _detail(db, inv)


@router.post("/{invoice_id}/confirm", response_model=InvoiceDetail)
def confirm(invoice_id: uuid.UUID, body: ConfirmIn, request: Request, ctx: OrgContext = Depends(require("invoice:confirm")),
            db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id, lock=True)
    if inv.status == InvoiceStatus.confirmed:
        return _detail(db, inv)  # idempotent: repeated confirms are harmless
    if inv.status != InvoiceStatus.needs_review:
        raise HTTPException(409, f"Only invoices awaiting review can be confirmed (current: {inv.status.value})")
    results = run_validation(db, inv)
    missing = [f for f in ("vendor_name", "invoice_number", "invoice_date", "total") if not getattr(inv, f)]
    if missing:
        raise HTTPException(422, f"Fill in required fields before confirming: {', '.join(missing)}")
    failed = [r for r in results if r.status == "failed"]
    if failed and not body.override_reason:
        raise HTTPException(422, {"message": "Validation failures must be resolved or explicitly overridden with a reason.",
                                  "failed_rules": [f"{r.rule_id}: {r.explanation}" for r in failed]})
    open_dups = db.scalar(select(func.count()).select_from(DuplicateCandidate).where(DuplicateCandidate.invoice_id == inv.id,
                                                                                      DuplicateCandidate.status == "open"))
    if open_dups and not body.override_reason:
        raise HTTPException(422, {"message": "This invoice may be a duplicate. Mark the duplicate check as 'not a duplicate' or give an override reason."})
    upsert_vendor(db, inv)
    inv.status, inv.confirmed_by, inv.confirmed_at = InvoiceStatus.confirmed, ctx.user.id, datetime.now(timezone.utc)
    inv.override_reason = body.override_reason if (failed or open_dups) else None
    inv.status_message = None
    if not db.scalar(select(Payment).where(Payment.invoice_id == inv.id)):
        db.add(Payment(organization_id=ctx.org_id, invoice_id=inv.id, amount=inv.total, due_date=inv.due_date or inv.invoice_date, status="pending"))
    db.flush()
    from app.ml.anomaly import check_invoice

    check_invoice(db, inv)
    audit(db, "invoice.confirm", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="invoice", entity_id=inv.id, ip=client_ip(request),
          details={"override_reason": inv.override_reason, "failed_rules": [r.rule_id for r in failed]})
    db.commit()
    return _detail(db, inv)


@router.post("/{invoice_id}/reject", response_model=InvoiceDetail)
def reject(invoice_id: uuid.UUID, body: RejectIn, request: Request, ctx: OrgContext = Depends(require("invoice:review")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id, lock=True)
    if inv.status == InvoiceStatus.confirmed and not ctx.can("invoice:confirm"):
        raise HTTPException(403, "You cannot reject a confirmed invoice")
    inv.status, inv.status_message = InvoiceStatus.rejected, body.reason
    db.query(Payment).filter(Payment.invoice_id == inv.id, Payment.status == "pending").delete()
    audit(db, "invoice.reject", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="invoice", entity_id=inv.id, ip=client_ip(request),
          details={"reason": body.reason})
    db.commit()
    return _detail(db, inv)


@router.post("/{invoice_id}/duplicates/{candidate_id}", response_model=InvoiceDetail)
def decide_duplicate(invoice_id: uuid.UUID, candidate_id: uuid.UUID, body: DuplicateDecisionIn, request: Request,
                     ctx: OrgContext = Depends(require("invoice:review")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id)
    c = db.scalar(select(DuplicateCandidate).where(DuplicateCandidate.id == candidate_id, DuplicateCandidate.invoice_id == inv.id))
    if not c:
        raise HTTPException(404, "Duplicate check not found")
    c.status = body.decision
    audit(db, "invoice.duplicate_decision", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="invoice", entity_id=inv.id, ip=client_ip(request),
          details={"decision": body.decision, "other": str(c.duplicate_of_id)})
    db.commit()
    return _detail(db, inv)


@router.post("/{invoice_id}/payments", response_model=InvoiceDetail)
def record_payment(invoice_id: uuid.UUID, body: PaymentIn, request: Request, ctx: OrgContext = Depends(require("payment:write")),
                   db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    """Record a payment made to the vendor (bookkeeping). The server caps the amount at what is outstanding."""
    inv = _get_invoice(db, ctx, invoice_id, lock=True)
    if idempotency_key:
        ep = f"payment:{inv.id}"
        if db.scalar(select(IdempotencyKey).where(IdempotencyKey.user_id == ctx.user.id, IdempotencyKey.key == idempotency_key[:100], IdempotencyKey.endpoint == ep)):
            return _detail(db, inv)
        db.add(IdempotencyKey(user_id=ctx.user.id, key=idempotency_key[:100], endpoint=ep, response={}))
    if inv.status != InvoiceStatus.confirmed:
        raise HTTPException(409, "Payments can only be recorded against confirmed invoices")
    pay = db.scalar(select(Payment).where(Payment.invoice_id == inv.id).with_for_update())
    outstanding = pay.amount - pay.amount_paid
    if body.amount > outstanding:
        raise HTTPException(422, f"Amount exceeds the outstanding balance of ₹{outstanding}")
    if body.paid_date > date.today():
        raise HTTPException(422, "Payment date cannot be in the future")
    pay.amount_paid += body.amount
    pay.paid_date = body.paid_date
    pay.reference = body.reference
    pay.status = "paid" if pay.amount_paid >= pay.amount else "partial"
    audit(db, "payment.record", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="invoice", entity_id=inv.id, ip=client_ip(request),
          details={"amount": str(body.amount)})
    db.commit()
    return _detail(db, inv)


# ---------------------------------------------------------------- documents
@router.get("/{invoice_id}/document")
def document_link(invoice_id: uuid.UUID, ctx: OrgContext = Depends(require("invoice:read")), db: Session = Depends(get_db)):
    inv = _get_invoice(db, ctx, invoice_id)
    doc = db.scalar(select(Document).where(Document.invoice_id == inv.id, Document.organization_id == ctx.org_id))
    if not doc:
        raise HTTPException(404, "Document not found")
    if doc.purged_at:
        raise HTTPException(410, "The original file was deleted under your organisation's document retention policy. The extracted data is kept.")
    token = create_file_token(doc.id, ctx.org_id, ctx.user.id)
    return {"url": f"/api/files/{token}", "expires_in": 300, "mime_type": doc.mime_type, "filename": doc.original_filename}


@files_router.get("/{token}")
def download(token: str, db: Session = Depends(get_db)):
    try:
        data = decode_token(token, "file")
        doc_id, org_id, user_id = uuid.UUID(data["doc"]), uuid.UUID(data["org"]), uuid.UUID(data["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(403, "Link expired or invalid")
    user = db.get(User, user_id)
    ctx = resolve_org_access(db, user, org_id) if user else None
    doc = db.scalar(select(Document).where(Document.id == doc_id, Document.organization_id == org_id))
    # Re-check access at download time so revoked users/CAs lose access immediately.
    if not ctx or not ctx.can("invoice:read") or not doc or doc.purged_at:
        raise HTTPException(403, "Link expired or invalid")
    body = get_storage().get(doc.storage_key)
    return Response(body, media_type=doc.mime_type, headers={
        "Content-Disposition": f'inline; filename="{doc.original_filename}"', "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})
