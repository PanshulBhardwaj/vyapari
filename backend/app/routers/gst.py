import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import OrgContext, audit, client_ip, require
from app.models import GSTImportBatch, GSTImportRow, Invoice, ReconciliationRecord
from app.schemas import ReconReviewIn
from app.services.reconciliation import ImportError_, parse_import, reconcile, store_import

router = APIRouter(prefix="/gst", tags=["gst"])


def _batch(db, ctx, batch_id) -> GSTImportBatch:
    b = db.scalar(select(GSTImportBatch).where(GSTImportBatch.id == batch_id, GSTImportBatch.organization_id == ctx.org_id))
    if not b:
        raise HTTPException(404, "Import not found")
    return b


def _record_out(db, r: ReconciliationRecord) -> dict:
    row = db.get(GSTImportRow, r.import_row_id) if r.import_row_id else None
    inv = db.get(Invoice, r.invoice_id) if r.invoice_id else None
    return {
        "id": str(r.id), "status": r.status, "match_score": float(r.match_score) if r.match_score is not None else None,
        "match_details": r.match_details, "review_status": r.review_status, "review_note": r.review_note,
        "invoice": {"id": str(inv.id), "invoice_number": inv.invoice_number, "vendor_name": inv.vendor_name, "vendor_gstin": inv.vendor_gstin,
                    "invoice_date": inv.invoice_date, "taxable_value": inv.taxable_value, "total": inv.total} if inv else None,
        "gstr2b": {"supplier_gstin": row.supplier_gstin, "supplier_name": row.supplier_name, "invoice_number": row.invoice_number,
                   "invoice_date": row.invoice_date, "taxable_value": row.taxable_value, "igst": row.igst, "cgst": row.cgst, "sgst": row.sgst,
                   "total": row.total} if row else None,
    }


@router.post("/import", status_code=201)
async def import_gstr2b(request: Request, file: UploadFile = File(...), ctx: OrgContext = Depends(require("gst:write")), db: Session = Depends(get_db)):
    data = await file.read()
    name = (file.filename or "gstr2b.csv").split("/")[-1].split("\\")[-1]
    try:
        rows, mapping = parse_import(name, data)
    except ImportError_ as e:
        raise HTTPException(422, str(e))
    except Exception:
        raise HTTPException(422, "The file could not be read. Upload the GSTR-2B B2B sheet as .xlsx or .csv.")
    batch = store_import(db, ctx.org_id, ctx.user.id, name, rows, mapping)
    counts = reconcile(db, batch)
    audit(db, "gst.import", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="gst_import", entity_id=batch.id, ip=client_ip(request),
          details={"rows": len(rows), "summary": counts})
    db.commit()
    return {"batch_id": str(batch.id), "rows": len(rows), "period": batch.period, "column_mapping": mapping, "summary": counts}


@router.get("/reconciliation")
def list_batches(ctx: OrgContext = Depends(require("gst:read")), db: Session = Depends(get_db)):
    batches = db.scalars(select(GSTImportBatch).where(GSTImportBatch.organization_id == ctx.org_id).order_by(GSTImportBatch.created_at.desc())).all()
    out = []
    for b in batches:
        summary = dict(db.execute(select(ReconciliationRecord.status, func.count()).where(ReconciliationRecord.batch_id == b.id)
                                  .group_by(ReconciliationRecord.status)).all())
        out.append({"id": str(b.id), "filename": b.filename, "period": b.period, "row_count": b.row_count, "created_at": b.created_at, "summary": summary})
    return out


@router.get("/reconciliation/{batch_id}")
def get_batch(batch_id: uuid.UUID, status: str | None = None, ctx: OrgContext = Depends(require("gst:read")), db: Session = Depends(get_db)):
    b = _batch(db, ctx, batch_id)
    q = select(ReconciliationRecord).where(ReconciliationRecord.batch_id == b.id, ReconciliationRecord.organization_id == ctx.org_id)
    if status:
        q = q.where(ReconciliationRecord.status == status)
    records = db.scalars(q.order_by(ReconciliationRecord.status, ReconciliationRecord.created_at)).all()
    summary = dict(db.execute(select(ReconciliationRecord.status, func.count()).where(ReconciliationRecord.batch_id == b.id)
                              .group_by(ReconciliationRecord.status)).all())
    return {"id": str(b.id), "filename": b.filename, "period": b.period, "row_count": b.row_count, "summary": summary,
            "column_mapping": b.column_mapping, "records": [_record_out(db, r) for r in records]}


@router.post("/reconciliation/{batch_id}/rerun")
def rerun(batch_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(require("gst:write")), db: Session = Depends(get_db)):
    b = _batch(db, ctx, batch_id)
    counts = reconcile(db, b)
    audit(db, "gst.reconcile", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="gst_import", entity_id=b.id, ip=client_ip(request), details=counts)
    db.commit()
    return {"summary": counts}


@router.post("/reconciliation/records/{record_id}/review")
def review_record(record_id: uuid.UUID, body: ReconReviewIn, request: Request, ctx: OrgContext = Depends(require("gst:write")), db: Session = Depends(get_db)):
    r = db.scalar(select(ReconciliationRecord).where(ReconciliationRecord.id == record_id, ReconciliationRecord.organization_id == ctx.org_id))
    if not r:
        raise HTTPException(404, "Record not found")
    if body.invoice_id:
        inv = db.scalar(select(Invoice).where(Invoice.id == body.invoice_id, Invoice.organization_id == ctx.org_id))
        if not inv:
            raise HTTPException(404, "Invoice not found")
        r.invoice_id = inv.id
    r.review_status, r.review_note, r.reviewed_by = body.decision, body.note, ctx.user.id
    # A person accepting a suggested match is what turns it into a match; it is never automatic.
    if body.decision == "accepted" and r.status == "needs_review":
        r.status = "matched" if not (r.match_details or {}).get("differences") else "partially_matched"
    elif body.decision == "rejected" and r.status == "needs_review":
        r.status, r.invoice_id = "missing_in_books", None
    audit(db, "gst.review", user_id=ctx.user.id, org_id=ctx.org_id, entity_type="reconciliation_record", entity_id=r.id, ip=client_ip(request),
          details={"decision": body.decision})
    db.commit()
    return _record_out(db, r)
