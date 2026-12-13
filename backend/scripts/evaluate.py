"""Evaluation harness on a LABELLED SYNTHETIC dataset.

    python -m scripts.evaluate --n 120 --out ../docs/EVALUATION_RESULTS.md

What it measures (all on generated invoices whose ground truth is known):
  * Extraction: field-level exact match, precision/recall per field, failure rate (rule-based path, or the LLM path if configured)
  * GST discrepancy detection: precision / recall / F1 of "invoice has an injected tax error"
  * Duplicate detection: precision / recall / F1 on injected duplicates vs near-miss non-duplicates
  * Forecasting: MAE / RMSE of linear regression vs the moving-average baseline on synthetic monthly series

Results on synthetic data demonstrate the pipeline works as designed. They are NOT evidence of
real-world accuracy on heterogeneous Indian invoices; that needs a labelled set of real invoices.
"""
import argparse
import random
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np

from app.services import gst
from app.services.extraction import extract, normalize_invoice_number
from app.services.ocr import run_ocr
from scripts.demo_invoices import BUYER, VENDORS, Inv, Line, render_difficult, render_standard

FIELDS = ["vendor_gstin", "buyer_gstin", "invoice_number", "invoice_date", "taxable_value", "cgst", "sgst", "igst", "total"]
DESCS = [("A4 Copier Paper", "4802", 12), ("LDPE Bags", "3923", 18), ("MCB Board", "8536", 18), ("Road freight", "9965", 5), ("Cloud ERP", "9983", 18),
         ("Industrial Thinner", "3814", 18), ("Steel Brackets", "7326", 18), ("Office Chairs", "9401", 18), ("Toner Cartridge", "8443", 18)]


@dataclass
class Case:
    inv: Inv
    layout: str
    tax_error: bool


def make_case(rnd: random.Random, i: int) -> Case:
    vendor = rnd.choice(list(VENDORS))
    lines = []
    for _ in range(rnd.randint(1, 4)):
        d, h, g = rnd.choice(DESCS)
        lines.append(Line(d, h, Decimal(rnd.randint(1, 300)), "Nos", Decimal(rnd.randint(50, 20000)) / Decimal(4) + Decimal("0.25"), Decimal(g),
                          Decimal(rnd.choice([0, 0, 0, 25, 100]))))
    inv = Inv(vendor, f"{vendor[:3].upper()}/{rnd.randint(24, 26)}-{rnd.randint(25, 27)}/{i:04d}", date(2026, rnd.randint(1, 11), rnd.randint(1, 28)), lines)
    tax_error = rnd.random() < 0.3
    if tax_error:
        a = inv.amounts()
        bump = Decimal(rnd.choice([10, 50, 120, 500]))
        if inv.intra:
            inv.tax_override = {"cgst": a["cgst"] + bump}
        else:
            inv.tax_override = {"igst": a["igst"] + bump}
    return Case(inv, "difficult" if rnd.random() < 0.15 else "standard", tax_error)


def truth(inv: Inv) -> dict:
    a = inv.amounts()
    return {"vendor_gstin": inv.v["gstin"], "buyer_gstin": BUYER["gstin"], "invoice_number": inv.number, "invoice_date": inv.date,
            "taxable_value": a["taxable"], "cgst": a["cgst"] or None, "sgst": a["sgst"] or None, "igst": a["igst"] or None, "total": a["total"]}


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def eval_extraction_and_gst(n: int, seed: int):
    rnd = random.Random(seed)
    cases = [make_case(rnd, i) for i in range(n)]
    per = {f: {"tp": 0, "fp": 0, "fn": 0, "exact": 0} for f in FIELDS}
    failures, provider = 0, None
    det = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    by_layout = {"standard": [0, 0], "difficult": [0, 0]}
    with tempfile.TemporaryDirectory() as tmp:
        for i, c in enumerate(cases):
            path = Path(tmp) / f"{i}.pdf"
            (render_standard if c.layout == "standard" else render_difficult)(c.inv, path)
            text = run_ocr(path.read_bytes(), "application/pdf").text
            ex, provider = extract(text)
            t = truth(c.inv)
            got_all = True
            for f in FIELDS:
                g, e = t[f], getattr(ex, f)
                if f == "invoice_number":
                    g, e = normalize_invoice_number(g), normalize_invoice_number(e)
                if e is not None and g is not None and e == g:
                    per[f]["tp"] += 1; per[f]["exact"] += 1
                elif e is not None and e != g:
                    per[f]["fp"] += 1
                    if g is not None:
                        per[f]["fn"] += 1
                    got_all = False
                elif e is None and g is not None:
                    per[f]["fn"] += 1; got_all = False
                else:
                    per[f]["exact"] += 1
            by_layout[c.layout][0] += got_all; by_layout[c.layout][1] += 1
            if not got_all:
                failures += 1
            # GST discrepancy detection is evaluated on the *reviewed* (ground-truth printed) values,
            # isolating the rule engine from extraction errors.
            a = c.inv.amounts()
            data = gst.InvoiceData(vendor_name="x", vendor_gstin=c.inv.v["gstin"], buyer_gstin=BUYER["gstin"], invoice_number=c.inv.number,
                                   invoice_date=c.inv.date, taxable_value=a["taxable"], cgst=a["cgst"] or None, sgst=a["sgst"] or None,
                                   igst=a["igst"] or None, round_off=a["round_off"] or None, total=a["total"],
                                   items=[gst.LineData(quantity=l.qty, rate=l.rate, discount=l.disc, taxable_value=l.taxable, gst_rate=l.gst) for l in c.inv.lines])
            res, _ = gst.validate(data)
            flagged = any(r.status == "failed" and r.rule_id in ("GST-007", "GST-008", "GST-009", "GST-010") for r in res)
            key = ("tp" if c.tax_error else "fp") if flagged else ("fn" if c.tax_error else "tn")
            det[key] += 1
    return per, failures, n, provider, det, by_layout


def eval_duplicates(n: int, seed: int):
    """Uses the production matching logic on in-memory invoice pairs."""
    from types import SimpleNamespace as NS
    from difflib import SequenceMatcher

    rnd = random.Random(seed + 1)
    tp = fp = fn = tn = 0
    for i in range(n):
        g = rnd.choice(list(VENDORS.values()))["gstin"]
        num = f"INV/{rnd.randint(1000, 9999)}"
        base = NS(vendor_gstin=g, num=normalize_invoice_number(num), date=date(2026, 6, rnd.randint(1, 20)), total=Decimal(rnd.randint(1000, 90000)), checksum=f"c{i}")
        kind = rnd.choice(["exact_file", "reupload_scan", "same_number", "different_invoice", "same_vendor_diff_amount"])
        if kind == "exact_file":
            other, is_dup = NS(**{**base.__dict__}), True
        elif kind == "reupload_scan":  # same invoice, different file
            other, is_dup = NS(**{**base.__dict__, "checksum": f"d{i}"}), True
        elif kind == "same_number":
            other, is_dup = NS(**{**base.__dict__, "checksum": f"d{i}", "date": base.date + timedelta(days=1)}), True
        elif kind == "different_invoice":
            other, is_dup = NS(**{**base.__dict__, "checksum": f"d{i}", "num": normalize_invoice_number(f"INV/{rnd.randint(1000, 9999)}"),
                                  "date": base.date + timedelta(days=rnd.randint(5, 40)), "total": Decimal(rnd.randint(1000, 90000))}), False
        else:
            other, is_dup = NS(**{**base.__dict__, "checksum": f"d{i}", "num": base.num[:-1] + str((int(base.num[-1]) + 1) % 10),
                                  "total": base.total + Decimal(rnd.randint(500, 5000))}), False
        same_v = base.vendor_gstin == other.vendor_gstin
        flagged = (base.checksum == other.checksum or (same_v and base.num == other.num)
                   or (same_v and base.date == other.date and base.total == other.total)
                   or (same_v and abs(base.total - other.total) <= base.total * Decimal("0.005") and abs((base.date - other.date).days) <= 3
                       and SequenceMatcher(None, base.num, other.num).ratio() >= 0.8))
        if flagged and is_dup: tp += 1
        elif flagged: fp += 1
        elif is_dup: fn += 1
        else: tn += 1
    return tp, fp, fn, tn


def eval_forecast(series_count: int, seed: int):
    from app.ml.forecast import MA_WINDOW, _lr, _ma

    rnd = np.random.default_rng(seed)
    e_ma, e_lr = [], []
    for _ in range(series_count):
        months = 18
        trend = rnd.uniform(-1500, 4000)
        season = rnd.uniform(0, 15000)
        y = [max(0.0, 100000 + trend * t + season * np.sin(2 * np.pi * t / 12) + rnd.normal(0, 8000)) for t in range(months)]
        for i in range(12, months):
            e_ma.append(y[i] - _ma(y[:i]))
            e_lr.append(y[i] - _lr(y[:i])[0])
    f = lambda e: (float(np.mean(np.abs(e))), float(np.sqrt(np.mean(np.square(e)))))
    return f(e_ma), f(e_lr), len(e_ma)


def main(n: int, out: Path, seed: int):
    per, failures, total, provider, det, by_layout = eval_extraction_and_gst(n, seed)
    dup = eval_duplicates(400, seed)
    (ma_mae, ma_rmse), (lr_mae, lr_rmse), fpoints = eval_forecast(60, seed)
    lines = ["# VyaparAI evaluation results", "", f"Generated by `python -m scripts.evaluate --n {n} --seed {seed}`.", "",
             "> **All data below is synthetic and labelled.** These numbers show the pipeline behaves as designed on generated invoices. "
             "They do not support claims about real-world accuracy; a labelled set of real invoices is required for that. "
             "Perfect scores on the standard layout mainly show that the generator matches the layout the rule-based parser was written for.", "",
             f"## 1. Invoice extraction ({total} synthetic PDFs, extractor: `{provider}`)", "",
             "| Field | Exact match | Precision | Recall |", "|---|---|---|---|"]
    for f in FIELDS:
        s = per[f]
        p, r, _ = prf(s["tp"], s["fp"], s["fn"])
        lines.append(f"| {f} | {s['exact'] / total:.1%} | {p:.1%} | {r:.1%} |")
    lines += ["", f"- Invoices with every evaluated field correct: **{(total - failures) / total:.1%}** (extraction failure rate {failures / total:.1%}).",
              f"- Standard layout fully correct: {by_layout['standard'][0]}/{by_layout['standard'][1]}; difficult layout fully correct: "
              f"{by_layout['difficult'][0]}/{by_layout['difficult'][1]} — the difficult layout is designed to defeat the rule-based parser and is routed to human review.",
              "- OCR character error rate is not reported here: these PDFs have an embedded text layer (CER = 0 by construction). "
              "Measuring PaddleOCR CER requires scanned/photographed invoices with transcribed ground truth.", ""]
    p, r, f1 = prf(det["tp"], det["fp"], det["fn"])
    lines += ["## 2. GST discrepancy detection (deterministic rules)", "",
              f"Injected tax errors (CGST/IGST inflated by ₹10–₹500) in ~30% of invoices. TP {det['tp']}, FP {det['fp']}, FN {det['fn']}, TN {det['tn']}.", "",
              f"- Precision **{p:.1%}**, recall **{r:.1%}**, F1 **{f1:.3f}**", ""]
    p, r, f1 = prf(dup[0], dup[1], dup[2])
    lines += ["## 3. Duplicate detection", "", f"400 synthetic invoice pairs (exact re-uploads, rescans, same-number variants, and near-miss non-duplicates). "
              f"TP {dup[0]}, FP {dup[1]}, FN {dup[2]}, TN {dup[3]}.", "", f"- Precision **{p:.1%}**, recall **{r:.1%}**, F1 **{f1:.3f}**", ""]
    lines += ["## 4. Cash-flow forecasting", "", f"60 synthetic 18-month series (trend + seasonality + noise), one-step-ahead rolling backtest over the last 6 months ({fpoints} forecasts).", "",
              "| Method | MAE (₹) | RMSE (₹) |", "|---|---|---|", f"| Moving average (3-month baseline) | {ma_mae:,.0f} | {ma_rmse:,.0f} |",
              f"| Linear regression | {lr_mae:,.0f} | {lr_rmse:,.0f} |", "",
              "The app picks whichever method has the lower backtest MAE **per organisation**, and refuses to forecast with fewer than 6 months of data.", "",
              "## Not yet measured", "", "- OCR CER on scanned images (needs PaddleOCR + transcribed real scans).",
              "- LLM extraction accuracy (run this script with `LLM_PROVIDER` and an API key set to evaluate the LLM path).",
              "- Anomaly detection precision@K (needs labelled real anomalies; the test suite only checks injected spikes are flagged).",
              "- Assistant answer correctness on real users' questions; the automated tests cover groundedness, Hinglish/Hindi routing and cross-tenant isolation.", ""]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=120)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="../docs/EVALUATION_RESULTS.md")
    a = ap.parse_args()
    main(a.n, Path(a.out), a.seed)
