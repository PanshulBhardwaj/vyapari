"""Data export, deletion and retention (designed with India's DPDP Act in mind; not legal advice)."""
import io
import json
import logging
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    AnomalyAlert, AssistantLog, AuditLog, CAClientRelationship, Document, DuplicateCandidate, ExtractionResult, Forecast,
    FinancialScore, GSTImportBatch, GSTImportRow, Invoice, InvoiceItem, Membership, Organization, Payment, ProcessingJob,
    ReconciliationRecord, TaxDetail, User, ValidationResult, Vendor, VendorMetric,
)
from app.services.storage import get_storage

log = logging.getLogger("vyaparai.data")
ASSISTANT_LOG_DAYS = 365


def _row(obj, skip=()) -> dict:
    out = {}
    for col in obj.__table__.columns:
        if col.name in skip:
            continue
        v = getattr(obj, col.name)
        if isinstance(v, (uuid.UUID, Decimal)):
            v = str(v)
        elif isinstance(v, (datetime, date)):
            v = v.isoformat()
        elif hasattr(v, "value"):
            v = v.value
        out[col.name] = v
    return out


def build_export(db: Session, org: Organization) -> bytes:
    oid = org.id
    invoice_ids = select(Invoice.id).where(Invoice.organization_id == oid)
    tables = {
        "organization": [_row(org)],
        "members": [{"name": m.user.name, "email": m.user.email, "role": m.role.value, "status": m.status} for m in
                    db.scalars(select(Membership).where(Membership.organization_id == oid)).all()],
        "vendors": [_row(r) for r in db.scalars(select(Vendor).where(Vendor.organization_id == oid))],
        "invoices": [_row(r) for r in db.scalars(select(Invoice).where(Invoice.organization_id == oid))],
        "invoice_items": [_row(r) for r in db.scalars(select(InvoiceItem).where(InvoiceItem.invoice_id.in_(invoice_ids)))],
        "tax_details": [_row(r) for r in db.scalars(select(TaxDetail).where(TaxDetail.invoice_id.in_(invoice_ids)))],
        "extraction_results": [_row(r) for r in db.scalars(select(ExtractionResult).where(ExtractionResult.invoice_id.in_(invoice_ids)))],
        "validation_results": [_row(r) for r in db.scalars(select(ValidationResult).where(ValidationResult.invoice_id.in_(invoice_ids)))],
        "documents": [_row(r, skip=("storage_key",)) for r in db.scalars(select(Document).where(Document.organization_id == oid))],
        "payments": [_row(r) for r in db.scalars(select(Payment).where(Payment.organization_id == oid))],
        "gst_imports": [_row(r) for r in db.scalars(select(GSTImportBatch).where(GSTImportBatch.organization_id == oid))],
        "gst_import_rows": [_row(r) for r in db.scalars(select(GSTImportRow).where(GSTImportRow.organization_id == oid))],
        "reconciliation": [_row(r) for r in db.scalars(select(ReconciliationRecord).where(ReconciliationRecord.organization_id == oid))],
        "anomaly_alerts": [_row(r) for r in db.scalars(select(AnomalyAlert).where(AnomalyAlert.organization_id == oid))],
        "assistant_questions": [_row(r) for r in db.scalars(select(AssistantLog).where(AssistantLog.organization_id == oid))],
        "audit_log": [_row(r) for r in db.scalars(select(AuditLog).where(AuditLog.organization_id == oid).order_by(AuditLog.created_at))],
    }
    buf = io.BytesIO()
    storage = get_storage()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", f"VyaparAI export of {org.name}\nCreated {datetime.now(timezone.utc).isoformat()}\n"
                                 "data/*.json: one file per table. documents/: the original uploaded files (purged ones are absent).\n")
        for name, rows in tables.items():
            z.writestr(f"data/{name}.json", json.dumps(rows, ensure_ascii=False, indent=1, default=str))
        for d in db.scalars(select(Document).where(Document.organization_id == oid, Document.purged_at.is_(None))):
            try:
                z.writestr(f"documents/{d.invoice_id}_{d.original_filename}", storage.get(d.storage_key))
            except (OSError, ValueError):
                log.warning("export: document %s missing from storage", d.id)
    return buf.getvalue()


def delete_organisation(db: Session, org: Organization) -> dict:
    oid = org.id
    storage = get_storage()
    files = 0
    for d in db.scalars(select(Document).where(Document.organization_id == oid)):
        if d.storage_key and not d.purged_at:
            try:
                storage.delete(d.storage_key)
                files += 1
            except (OSError, ValueError):
                pass
    n_inv = len(db.scalars(select(Invoice.id).where(Invoice.organization_id == oid)).all())
    # Rows cascade from the organisation through ON DELETE CASCADE foreign keys.
    db.execute(delete(CAClientRelationship).where((CAClientRelationship.client_organization_id == oid) | (CAClientRelationship.ca_organization_id == oid)))
    db.delete(org)
    db.flush()
    return {"invoices": n_inv, "files": files}


def purge_expired(db: Session, now: datetime | None = None) -> dict:
    """Apply each organisation's document retention setting, and drop assistant logs older than a year.
    Invoice records stay (accounting law needs them); only the uploaded file and its OCR text go."""
    now = now or datetime.now(timezone.utc)
    storage = get_storage()
    purged = 0
    for org in db.scalars(select(Organization)):
        months = (org.settings or {}).get("document_retention_months")
        if not months:
            continue
        cutoff = now - timedelta(days=30 * int(months))
        for d in db.scalars(select(Document).where(Document.organization_id == org.id, Document.purged_at.is_(None), Document.created_at < cutoff)):
            try:
                storage.delete(d.storage_key)
            except (OSError, ValueError):
                pass
            d.storage_key, d.ocr_text, d.purged_at = "", None, now
            purged += 1
    logs = db.execute(delete(AssistantLog).where(AssistantLog.created_at < now - timedelta(days=ASSISTANT_LOG_DAYS))).rowcount
    db.add(AuditLog(action="retention.purge", details={"documents": purged, "assistant_logs": logs}))
    db.commit()
    return {"documents": purged, "assistant_logs": logs}
