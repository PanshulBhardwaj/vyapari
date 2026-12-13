"""Invoice processing pipeline, run in the background (Celery worker or a thread in dev)."""
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Document, ExtractionResult, Invoice, InvoiceStatus, ProcessingJob
from app.services import duplicates
from app.services.extraction import FIELDS, extract, score_fields
from app.services.invoices import apply_fields, run_validation
from app.services.ocr import OCRUnavailable, run_ocr
from app.services.storage import get_storage

log = logging.getLogger("vyaparai.pipeline")


def _stage(db, job: ProcessingJob, stage: str, progress: int):
    job.stage, job.progress = stage, progress
    db.commit()


def process_invoice(invoice_id: str) -> None:
    db = SessionLocal()
    try:
        inv = db.get(Invoice, uuid.UUID(invoice_id))
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.invoice_id == inv.id).order_by(ProcessingJob.created_at.desc()))
        doc = db.scalar(select(Document).where(Document.invoice_id == inv.id))
        inv.status = InvoiceStatus.processing
        _stage(db, job, "ocr", 15)

        data = get_storage().get(doc.storage_key)
        ocr = run_ocr(data, doc.mime_type)
        doc.ocr_text, doc.ocr_engine, doc.ocr_confidence = ocr.text, ocr.engine, ocr.confidence
        if len(ocr.text.strip()) < 20:
            raise ValueError("No readable text was found in this document. Try a clearer scan.")
        _stage(db, job, "extraction", 45)

        ex, provider = extract(ocr.text)
        job.llm_provider = provider
        payload = {f: getattr(ex, f) for f in FIELDS}
        items = [it.model_dump() for it in ex.items]
        apply_fields(inv, payload, items)
        conf = score_fields(ex, ocr.text, ocr.confidence)
        for f in [*FIELDS, "items"]:
            val = getattr(ex, f) if f != "items" else (f"{len(ex.items)} line item(s)" if ex.items else None)
            c, cat = conf.get(f, (0.0, "low"))
            db.add(ExtractionResult(invoice_id=inv.id, field_name=f, extracted_value=None if val is None else str(val),
                                    confidence=c, confidence_category=cat, source=provider))
        _stage(db, job, "validation", 75)

        run_validation(db, inv)
        db.flush()
        duplicates.find_duplicates(db, inv)
        # Extraction never auto-confirms: a person reviews every invoice before it counts.
        inv.status = InvoiceStatus.needs_review
        low = [f for f, (c, cat) in conf.items() if cat == "low"]
        inv.status_message = f"Check {len(low)} low-confidence field(s)" if low else "Ready for review"
        job.stage, job.progress, job.finished_at = "done", 100, datetime.now(timezone.utc)
        db.commit()
    except Exception as e:  # noqa: BLE001 - every failure must land the job in a visible state
        db.rollback()
        safe = str(e) if isinstance(e, (OCRUnavailable, ValueError)) else "Processing failed. Please retry or enter the details manually."
        log.exception("invoice %s processing failed", invoice_id)
        inv = db.get(Invoice, uuid.UUID(invoice_id))
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.invoice_id == inv.id).order_by(ProcessingJob.created_at.desc()))
        if inv:
            inv.status, inv.status_message = InvoiceStatus.failed, safe
        if job:
            job.stage, job.error, job.finished_at = "failed", safe, datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()
