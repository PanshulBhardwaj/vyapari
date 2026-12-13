from sqlalchemy import select
from app.db import SessionLocal
from app.models import Invoice, InvoiceStatus, ProcessingJob
from app.services.pipeline import process_invoice

db = SessionLocal()
stuck = db.scalars(select(Invoice).where(Invoice.status.in_([InvoiceStatus.processing, InvoiceStatus.uploaded]))).all()
print(len(stuck), "stuck invoice(s)")
for inv in stuck:
    db.add(ProcessingJob(organization_id=inv.organization_id, invoice_id=inv.id))
    db.commit()
    print("processing", inv.id)
    process_invoice(str(inv.id))
    print("  ->", db.get(Invoice, inv.id).status, db.scalar(select(ProcessingJob.llm_provider).where(ProcessingJob.invoice_id == inv.id).order_by(ProcessingJob.created_at.desc())))
db.close()