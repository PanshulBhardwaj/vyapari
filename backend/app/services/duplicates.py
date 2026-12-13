"""Duplicate invoice detection. Flags candidates for review; never deletes."""
from datetime import timedelta
from decimal import Decimal
from difflib import SequenceMatcher

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Document, DuplicateCandidate, Invoice, InvoiceStatus


def find_duplicates(db: Session, inv: Invoice) -> list[DuplicateCandidate]:
    db.execute(delete(DuplicateCandidate).where(DuplicateCandidate.invoice_id == inv.id, DuplicateCandidate.status == "open"))
    others = db.scalars(select(Invoice).where(
        Invoice.organization_id == inv.organization_id, Invoice.id != inv.id,
        Invoice.status.notin_([InvoiceStatus.rejected, InvoiceStatus.failed]))).all()
    my_doc = db.scalar(select(Document).where(Document.invoice_id == inv.id))
    checksums = {}
    if my_doc:
        for d in db.scalars(select(Document).where(Document.organization_id == inv.organization_id, Document.checksum == my_doc.checksum,
                                                   Document.invoice_id != inv.id)).all():
            checksums[d.invoice_id] = True
    dismissed = {c.duplicate_of_id for c in db.scalars(select(DuplicateCandidate).where(
        DuplicateCandidate.invoice_id == inv.id, DuplicateCandidate.status == "not_duplicate")).all()}

    found = []
    for o in others:
        if o.id in dismissed:
            continue
        reasons, score = [], 0.0
        if o.id in checksums:
            reasons.append("Identical file content (same SHA-256 checksum)")
            score = max(score, 1.0)
        same_vendor = inv.vendor_gstin and o.vendor_gstin == inv.vendor_gstin
        if same_vendor and inv.invoice_number_normalized and o.invoice_number_normalized == inv.invoice_number_normalized:
            reasons.append(f"Same vendor GSTIN and invoice number ({o.invoice_number})")
            score = max(score, 0.95)
        if same_vendor and inv.invoice_date and o.invoice_date == inv.invoice_date and inv.total is not None and o.total == inv.total:
            reasons.append("Same vendor, invoice date and total amount")
            score = max(score, 0.85)
        if (same_vendor and inv.total and o.total and inv.invoice_date and o.invoice_date
                and abs(o.total - inv.total) <= inv.total * Decimal("0.005")
                and abs((o.invoice_date - inv.invoice_date).days) <= 3
                and inv.invoice_number_normalized and o.invoice_number_normalized
                and SequenceMatcher(None, inv.invoice_number_normalized, o.invoice_number_normalized).ratio() >= 0.8):
            reasons.append("Same vendor with near-identical amount, date and invoice number")
            score = max(score, 0.75)
        if reasons:
            c = DuplicateCandidate(organization_id=inv.organization_id, invoice_id=inv.id, duplicate_of_id=o.id, score=score, reasons=reasons)
            db.add(c)
            found.append(c)
    return found
