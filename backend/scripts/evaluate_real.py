"""Score extraction against REAL invoices you have labelled by hand.

    python -m scripts.evaluate_real --dir ..\\real_invoices --truth ..\\real_invoices\\ground_truth.csv

ground_truth.csv has one row per file (template: real_invoices_template.csv). Leave a cell empty when the
value is genuinely not printed on the invoice. Columns:
    file, vendor_gstin, buyer_gstin, invoice_number, invoice_date (YYYY-MM-DD), taxable_value, cgst, sgst, igst, total

Writes ../docs/EVALUATION_REAL.md with field-level exact match / precision / recall, OCR engine used,
extractor used, and a per-invoice error list. Keep real invoices OUT of git (they contain business data).
"""
import argparse
import csv
import time
from decimal import Decimal
from pathlib import Path

from app.services.extraction import extract, normalize_invoice_number, parse_date, parse_decimal
from app.services.files import EXTENSIONS, sniff_mime
from app.services.ocr import run_ocr

FIELDS = ["vendor_gstin", "buyer_gstin", "invoice_number", "invoice_date", "taxable_value", "cgst", "sgst", "igst", "total"]
MONEY = {"taxable_value", "cgst", "sgst", "igst", "total"}


def norm(field, v):
    if v in (None, ""):
        return None
    if field in MONEY:
        d = parse_decimal(v)
        return None if d is None or d == 0 and field in ("cgst", "sgst", "igst") else d.quantize(Decimal("0.01"))
    if field == "invoice_date":
        return parse_date(v)
    if field == "invoice_number":
        return normalize_invoice_number(str(v))
    return str(v).strip().upper().replace(" ", "")


def main(folder: Path, truth: Path, out: Path):
    rows = list(csv.DictReader(open(truth, encoding="utf-8-sig")))
    stats = {f: {"tp": 0, "fp": 0, "fn": 0, "tn": 0} for f in FIELDS}
    errors, engines, providers, times = [], {}, {}, []
    for row in rows:
        path = folder / row["file"].strip()
        if not path.exists():
            errors.append(f"| {row['file']} | — | file not found | |")
            continue
        data = path.read_bytes()
        mime = sniff_mime(data) or EXTENSIONS.get(path.suffix.lower().lstrip("."), "application/pdf")
        t0 = time.time()
        try:
            ocr = run_ocr(data, mime)
            ex, provider = extract(ocr.text)
        except Exception as e:  # noqa: BLE001
            errors.append(f"| {row['file']} | all | failed: {type(e).__name__}: {str(e)[:80]} | |")
            continue
        times.append(time.time() - t0)
        engines[ocr.engine] = engines.get(ocr.engine, 0) + 1
        providers[provider] = providers.get(provider, 0) + 1
        for f in FIELDS:
            g, e = norm(f, row.get(f)), norm(f, getattr(ex, f))
            if g is None and e is None:
                stats[f]["tn"] += 1
            elif g is not None and e == g:
                stats[f]["tp"] += 1
            else:
                if e is not None:
                    stats[f]["fp"] += 1
                if g is not None:
                    stats[f]["fn"] += 1
                errors.append(f"| {row['file']} | {f} | {e if e is not None else '(missing)'} | {g if g is not None else '(not printed)'} |")
    n = len(rows)
    L = ["# Extraction on real invoices", "", f"{n} hand-labelled invoices · OCR: {engines} · extractor: {providers} · "
         f"mean time {sum(times) / max(len(times), 1):.1f}s per invoice", "",
         "| Field | Exact match | Precision | Recall |", "|---|---|---|---|"]
    for f in FIELDS:
        s = stats[f]
        tot = sum(s.values()) or 1
        p = s["tp"] / (s["tp"] + s["fp"]) if s["tp"] + s["fp"] else 0
        r = s["tp"] / (s["tp"] + s["fn"]) if s["tp"] + s["fn"] else 0
        L.append(f"| {f} | {(s['tp'] + s['tn']) / tot:.1%} | {p:.1%} | {r:.1%} |")
    L += ["", "Exact match counts a field as correct when both the extraction and the label are empty.", "",
          "## Errors", "", "| File | Field | Extracted | Correct |", "|---|---|---|---|", *errors]
    out.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--truth", required=True)
    ap.add_argument("--out", default="../docs/EVALUATION_REAL.md")
    a = ap.parse_args()
    main(Path(a.dir), Path(a.truth), Path(a.out))
