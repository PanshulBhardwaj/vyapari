"""GSTR-2B import (user-uploaded CSV/Excel) and matching against confirmed purchase invoices.
This is NOT a GST portal integration; it works only on files the user downloads and uploads."""
import io
import re
from decimal import Decimal
from difflib import SequenceMatcher

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import GSTImportBatch, GSTImportRow, Invoice, InvoiceStatus, ReconciliationRecord
from app.services.extraction import normalize_invoice_number, parse_date, parse_decimal
from app.services.gst import gstin_format_ok

COLUMN_SYNONYMS = {
    "supplier_gstin": ["gstin of supplier", "supplier gstin", "gstin", "ctin", "gstin/uin of supplier"],
    "supplier_name": ["trade/legal name", "trade name", "legal name", "supplier name", "name of supplier", "trade/legal name of the supplier"],
    "invoice_number": ["invoice number", "invoice no", "inv no", "document number", "invoice details invoice number", "note number", "inum"],
    "invoice_date": ["invoice date", "inv date", "document date", "invoice details invoice date", "idt"],
    "total": ["invoice value", "invoice value(₹)", "total invoice value", "invoice details invoice value", "val", "invoice value (₹)"],
    "taxable_value": ["taxable value", "taxable value (₹)", "taxable value(₹)", "txval"],
    "igst": ["integrated tax", "integrated tax(₹)", "integrated tax (₹)", "igst", "iamt"],
    "cgst": ["central tax", "central tax(₹)", "central tax (₹)", "cgst", "camt"],
    "sgst": ["state/ut tax", "state/ut tax(₹)", "state/ut tax (₹)", "sgst", "sgst/utgst", "samt"],
    "cess": ["cess", "cess(₹)", "cess (₹)", "csamt"],
}
REQUIRED = ["supplier_gstin", "invoice_number", "invoice_date"]
TOL = Decimal("1.00")


class ImportError_(ValueError):
    pass


def _norm(h) -> str:
    return re.sub(r"\s+", " ", str(h or "")).strip().lower()


def _map_columns(headers: list[str]) -> dict[str, int]:
    mapping = {}
    normed = [_norm(h) for h in headers]
    for field, syns in COLUMN_SYNONYMS.items():
        for i, h in enumerate(normed):
            if h in syns or any(h.startswith(s) for s in syns if len(s) > 4):
                if i not in mapping.values():
                    mapping[field] = i
                    break
    return mapping


def read_table(filename: str, data: bytes) -> list[list]:
    name = filename.lower()
    if name.endswith(".csv"):
        import csv

        text = data.decode("utf-8-sig", errors="replace")
        return [row for row in csv.reader(io.StringIO(text))]
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb["B2B"] if "B2B" in wb.sheetnames else wb.worksheets[0]
        return [[c for c in row] for row in ws.iter_rows(values_only=True)]
    raise ImportError_("Upload a .csv or .xlsx GSTR-2B file.")


def parse_import(filename: str, data: bytes) -> tuple[list[dict], dict]:
    if len(data) > 10 * 1024 * 1024:
        raise ImportError_("File is larger than 10 MB.")
    table = read_table(filename, data)
    header_idx, mapping = None, {}
    for i, row in enumerate(table[:15]):  # portal exports have multi-row headers
        m = _map_columns([str(c) if c is not None else "" for c in row])
        if all(k in m for k in REQUIRED):
            header_idx, mapping = i, m
            break
    if header_idx is None:
        raise ImportError_("Could not find GSTIN of supplier, invoice number and invoice date columns. Check this is a GSTR-2B B2B export.")
    rows = []
    for raw in table[header_idx + 1:]:
        get = lambda f: raw[mapping[f]] if f in mapping and mapping[f] < len(raw) else None
        g = str(get("supplier_gstin") or "").strip().upper()
        if not g or not gstin_format_ok(g):
            continue
        rows.append({
            "supplier_gstin": g, "supplier_name": (str(get("supplier_name")).strip()[:200] if get("supplier_name") else None),
            "invoice_number": str(get("invoice_number") or "").strip()[:60], "invoice_date": parse_date(get("invoice_date")),
            **{k: parse_decimal(get(k)) for k in ("taxable_value", "igst", "cgst", "sgst", "cess", "total")},
            "raw": {str(k): str(v) for k, v in zip(table[header_idx], raw) if v is not None},
        })
    if not rows:
        raise ImportError_("No valid B2B rows with a GSTIN were found.")
    return rows, {k: str(table[header_idx][v]) for k, v in mapping.items()}


def _amount_diffs(inv: Invoice, row: GSTImportRow) -> dict:
    diffs = {}
    pairs = {"taxable_value": (inv.taxable_value, row.taxable_value), "igst": (inv.igst, row.igst), "cgst": (inv.cgst, row.cgst),
             "sgst": (inv.sgst, row.sgst), "total": (inv.total, row.total)}
    for k, (a, b) in pairs.items():
        if b is None:
            continue
        a = a or Decimal(0)
        if abs(a - b) > TOL:
            diffs[k] = {"books": str(a), "gstr2b": str(b), "difference": str(a - b)}
    return diffs


def reconcile(db: Session, batch: GSTImportBatch) -> dict:
    db.execute(delete(ReconciliationRecord).where(ReconciliationRecord.batch_id == batch.id))
    rows = db.scalars(select(GSTImportRow).where(GSTImportRow.batch_id == batch.id)).all()
    dates = [r.invoice_date for r in rows if r.invoice_date]
    q = select(Invoice).where(Invoice.organization_id == batch.organization_id, Invoice.status == InvoiceStatus.confirmed)
    if dates:
        q = q.where(Invoice.invoice_date >= min(dates), Invoice.invoice_date <= max(dates))
    invoices = list(db.scalars(q).all())
    by_key = {(i.vendor_gstin, i.invoice_number_normalized): i for i in invoices}
    used: set = set()
    counts: dict[str, int] = {}

    def add(status, inv=None, row=None, score=None, details=None):
        counts[status] = counts.get(status, 0) + 1
        db.add(ReconciliationRecord(organization_id=batch.organization_id, batch_id=batch.id, invoice_id=inv.id if inv else None,
                                    import_row_id=row.id if row else None, status=status, match_score=score, match_details=details or {},
                                    external_reference=f"{row.supplier_gstin}/{row.invoice_number}" if row else None))

    for row in rows:
        inv = by_key.get((row.supplier_gstin, row.invoice_number_normalized))
        if inv and inv.id not in used:
            used.add(inv.id)
            diffs = _amount_diffs(inv, row)
            date_ok = not row.invoice_date or inv.invoice_date == row.invoice_date
            if not diffs and date_ok:
                add("matched", inv, row, 1.0, {"basis": "GSTIN + invoice number; amounts within ₹1"})
            elif "total" in diffs or "taxable_value" in diffs:
                add("mismatch", inv, row, 0.7, {"basis": "GSTIN + invoice number", "differences": diffs, "date_matches": date_ok})
            else:
                add("partially_matched", inv, row, 0.85, {"basis": "GSTIN + invoice number", "differences": diffs, "date_matches": date_ok})
            continue
        # Fuzzy candidate: same GSTIN, similar number or same amount near the same date. Needs a human decision.
        best, best_score = None, 0.0
        for c in invoices:
            if c.id in used or c.vendor_gstin != row.supplier_gstin:
                continue
            s = SequenceMatcher(None, c.invoice_number_normalized or "", row.invoice_number_normalized or "").ratio() * 0.6
            if row.total is not None and c.total is not None and abs(c.total - row.total) <= TOL:
                s += 0.3
            if row.invoice_date and c.invoice_date and abs((c.invoice_date - row.invoice_date).days) <= 3:
                s += 0.1
            if s > best_score:
                best, best_score = c, s
        if best and best_score >= 0.6:
            used.add(best.id)
            add("needs_review", best, row, round(best_score, 4), {"basis": "Suggested match (similar invoice number/amount/date)",
                                                                   "books_invoice_number": best.invoice_number, "gstr2b_invoice_number": row.invoice_number,
                                                                   "differences": _amount_diffs(best, row)})
        else:
            add("missing_in_books", None, row, None, {"note": "Supplier reported this invoice in GSTR-2B but no confirmed invoice was found in VyaparAI."})
    for inv in invoices:
        if inv.id not in used and inv.vendor_gstin:
            add("missing_in_imported", inv, None, None, {"note": "Invoice is in your books but not in this GSTR-2B. ITC may not be available until the supplier files it."})
    return counts


def store_import(db: Session, org_id, user_id, filename: str, rows: list[dict], mapping: dict) -> GSTImportBatch:
    dates = [r["invoice_date"] for r in rows if r["invoice_date"]]
    period = max(dates).strftime("%Y-%m") if dates else None
    batch = GSTImportBatch(organization_id=org_id, filename=filename[:255], period=period, row_count=len(rows), column_mapping=mapping, uploaded_by=user_id)
    db.add(batch)
    db.flush()
    for r in rows:
        db.add(GSTImportRow(batch_id=batch.id, organization_id=org_id, invoice_number_normalized=normalize_invoice_number(r["invoice_number"]), **r))
    db.flush()
    return batch
