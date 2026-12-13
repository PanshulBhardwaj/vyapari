"""Generate the SYNTHETIC demo invoice set (all clearly marked as synthetic).

    python -m scripts.demo_invoices --out ../demo_data

Creates the five demo scenarios from the spec plus a matching GSTR-2B CSV.
All companies, GSTINs and amounts are invented; GSTINs are checksum-valid but fictitious.
"""
import argparse
import csv
import shutil
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.services.gst import make_gstin, q2

BUYER = {"name": "Shree Ganesh Traders (DEMO)", "gstin": make_gstin("27", "AAKFS4821M"), "state": "27", "address": "Bhiwandi, Thane, Maharashtra"}
VENDORS = {
    "stationery": {"name": "Pragati Office Supplies Pvt Ltd", "gstin": make_gstin("27", "AABCP7312K"), "addr": "Andheri East, Mumbai, Maharashtra"},
    "logistics": {"name": "Sahyadri Freight Carriers", "gstin": make_gstin("27", "ADEFS5519Q"), "addr": "Turbhe, Navi Mumbai, Maharashtra"},
    "packaging": {"name": "Gujarat Polypack Industries", "gstin": make_gstin("24", "AACCG2290L"), "addr": "Vapi, Gujarat"},
    "electricals": {"name": "Om Sai Electricals", "gstin": make_gstin("27", "BKZPS6631D"), "addr": "Kalyan, Maharashtra"},
    "software": {"name": "Cloudnest Technologies LLP", "gstin": make_gstin("29", "AAMFC1187H"), "addr": "Bengaluru, Karnataka"},
    "chemicals": {"name": "Deccan Chemicals & Solvents", "gstin": make_gstin("36", "AAGFD9043B"), "addr": "Hyderabad, Telangana"},
}


@dataclass
class Line:
    desc: str
    hsn: str
    qty: Decimal
    unit: str
    rate: Decimal
    gst: Decimal
    disc: Decimal = Decimal("0")

    @property
    def taxable(self):
        return q2(self.qty * self.rate - self.disc)


@dataclass
class Inv:
    vendor: str
    number: str
    date: date
    lines: list[Line]
    due_days: int = 30
    tax_override: dict = field(default_factory=dict)  # deliberately wrong printed taxes

    @property
    def v(self):
        return VENDORS[self.vendor]

    @property
    def intra(self):
        return self.v["gstin"][:2] == BUYER["state"]

    def amounts(self):
        taxable = q2(sum(l.taxable for l in self.lines))
        tax = q2(sum(l.taxable * l.gst / 100 for l in self.lines))
        if self.intra:
            c = s = q2(tax / 2)
            i = Decimal(0)
        else:
            c = s = Decimal(0)
            i = tax
        c = self.tax_override.get("cgst", c)
        s = self.tax_override.get("sgst", s)
        i = self.tax_override.get("igst", i)
        exact = taxable + c + s + i
        total = exact.quantize(Decimal("1"))
        return {"taxable": taxable, "cgst": c, "sgst": s, "igst": i, "round_off": total - exact, "total": total}


def money(d: Decimal) -> str:
    return f"{d:,.2f}"


def render_standard(inv: Inv, path: Path):
    a = inv.amounts()
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(f"SYNTHETIC DEMO {inv.number}")
    W, H = A4
    y = H - 50
    c.setFont("Helvetica-Bold", 14); c.drawString(40, y, "TAX INVOICE"); c.setFont("Helvetica", 7); c.drawRightString(W - 40, y, "SYNTHETIC DEMO DATA - NOT A REAL INVOICE")
    y -= 24; c.setFont("Helvetica-Bold", 12); c.drawString(40, y, inv.v["name"])
    c.setFont("Helvetica", 9)
    y -= 14; c.drawString(40, y, inv.v["addr"])
    y -= 13; c.drawString(40, y, f"GSTIN: {inv.v['gstin']}")
    y -= 22; c.drawString(40, y, f"Invoice No: {inv.number}")
    y -= 13; c.drawString(40, y, f"Invoice Date: {inv.date.strftime('%d-%m-%Y')}")
    y -= 13; c.drawString(40, y, f"Due Date: {(inv.date + timedelta(days=inv.due_days)).strftime('%d-%m-%Y')}")
    y -= 13; c.drawString(40, y, f"Place of Supply: Maharashtra (27)")
    y -= 22; c.setFont("Helvetica-Bold", 9); c.drawString(40, y, "Bill To:"); c.setFont("Helvetica", 9)
    y -= 13; c.drawString(40, y, BUYER["name"])
    y -= 13; c.drawString(40, y, BUYER["address"])
    y -= 13; c.drawString(40, y, f"Buyer GSTIN: {BUYER['gstin']}")
    y -= 26
    cols = [40, 230, 285, 320, 355, 420, 470, 510]
    c.setFont("Helvetica-Bold", 8)
    for x, h in zip(cols, ["Description", "HSN/SAC", "Qty", "Unit", "Rate", "Disc", "GST %", "Taxable Value"]):
        c.drawString(x, y, h)
    c.setFont("Helvetica", 8)
    for l in inv.lines:
        y -= 14
        for x, val in zip(cols, [l.desc, l.hsn, f"{l.qty:g}", l.unit, money(l.rate), money(l.disc), f"{l.gst:g}%", money(l.taxable)]):
            c.drawString(x, y, val)
    y -= 28
    c.setFont("Helvetica", 9)
    rows = [("Taxable Value", a["taxable"])]
    half = (inv.lines[0].gst / 2) if inv.lines else 0
    if a["cgst"] or a["sgst"]:
        rows += [(f"CGST @ {half:g}%", a["cgst"]), (f"SGST @ {half:g}%", a["sgst"])]
    if a["igst"]:
        rows += [(f"IGST @ {inv.lines[0].gst:g}%", a["igst"])]
    if a["round_off"]:
        rows += [("Round Off", a["round_off"])]
    for label, val in rows:
        c.drawString(360, y, label); c.drawRightString(W - 40, y, money(val)); y -= 14
    c.setFont("Helvetica-Bold", 10); c.drawString(360, y - 2, "Grand Total Rs."); c.drawRightString(W - 40, y - 2, money(a["total"]))
    c.setFont("Helvetica", 7); c.drawString(40, 40, "This is a computer generated SYNTHETIC invoice created for VyaparAI demonstrations.")
    c.save()


def render_difficult(inv: Inv, path: Path):
    """Unusual layout: two-line items, labels the parser does not know, no explicit taxable line."""
    a = inv.amounts()
    c = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    y = H - 60
    c.setFont("Helvetica-Bold", 16); c.drawCentredString(W / 2, y, inv.v["name"].upper())
    c.setFont("Helvetica", 8); y -= 14; c.drawCentredString(W / 2, y, f"{inv.v['addr']}  |  Regn {inv.v['gstin']}  |  SYNTHETIC DEMO")
    y -= 30; c.setFont("Helvetica", 9)
    c.drawString(40, y, f"Bill Ref. {inv.number.replace('-', ' / ')}"); c.drawRightString(W - 40, y, f"Dt. {inv.date.strftime('%d %b %Y')}")
    y -= 14; c.drawString(40, y, f"Consignee: {BUYER['name']}  ({BUYER['gstin']})")
    y -= 26
    for i, l in enumerate(inv.lines, 1):
        c.drawString(40, y, f"{i}) {l.desc}")
        y -= 12; c.drawString(60, y, f"code {l.hsn} -- {l.qty:g} {l.unit} x {money(l.rate)} = {money(l.taxable)}  (tax {l.gst:g})"); y -= 18
    y -= 10
    c.drawString(300, y, "Central levy"); c.drawRightString(W - 40, y, money(a["cgst"])); y -= 13
    c.drawString(300, y, "State levy"); c.drawRightString(W - 40, y, money(a["sgst"])); y -= 13
    c.drawString(300, y, "Integrated levy"); c.drawRightString(W - 40, y, money(a["igst"])); y -= 13
    c.setFont("Helvetica-Bold", 10); c.drawString(300, y, "Amt Payable"); c.drawRightString(W - 40, y, money(a["total"]))
    c.save()


def history(today: date) -> list[Inv]:
    """Eight months of ordinary purchases used to seed the demo organisation."""
    import random

    rnd = random.Random(7)
    out = []
    n = 1
    start = (today.replace(day=1) - timedelta(days=240)).replace(day=1)
    d = start
    while d < today.replace(day=1):
        for vendor, base, hsn, desc, gst in [("stationery", 420, "4802", "A4 Copier Paper 75 GSM", 12), ("logistics", 9500, "9965", "Road freight Bhiwandi-Pune", 5),
                                             ("packaging", 38, "3923", "LDPE Packaging Bags", 18), ("electricals", 1850, "8536", "MCB Distribution Board", 18),
                                             ("software", 12000, "9983", "Cloud ERP subscription (monthly)", 18), ("chemicals", 260, "3814", "Industrial Thinner (litre)", 18)]:
            if vendor == "chemicals" and rnd.random() < 0.35:
                continue
            qty = {"stationery": rnd.randint(20, 45), "logistics": rnd.randint(2, 5), "packaging": rnd.randint(500, 1400),
                   "electricals": rnd.randint(2, 7), "software": 1, "chemicals": rnd.randint(40, 120)}[vendor]
            rate = Decimal(base) * Decimal(str(round(rnd.uniform(0.95, 1.06), 3)))
            dd = d + timedelta(days=rnd.randint(1, 25))
            out.append(Inv(vendor, f"{vendor[:3].upper()}-{dd.year % 100}{n:04d}", dd,
                           [Line(desc, hsn, Decimal(qty), "Nos", q2(rate), Decimal(gst))], due_days=rnd.choice([15, 30, 30, 45])))
            n += 1
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def scenarios(today: date) -> list[tuple[str, Inv, str]]:
    d = max(today - timedelta(days=3), today.replace(day=1))
    normal = Inv("stationery", "PGS/2627/0418", d, [Line("A4 Copier Paper 75 GSM", "4802", Decimal(30), "Rim", Decimal("420.00"), Decimal(12)),
                                                     Line("Box Files (Pack of 10)", "4820", Decimal(5), "Pck", Decimal("650.00"), Decimal(18), Decimal("50.00"))])
    discrepancy = Inv("electricals", "OSE-2627-0233", d, [Line("MCB Distribution Board 8-way", "8536", Decimal(4), "Nos", Decimal("1850.00"), Decimal(18))],
                      tax_override={"cgst": Decimal("756.00"), "sgst": Decimal("666.00")})
    high = Inv("logistics", "SFC/2627/1187", d, [Line("Road freight Bhiwandi-Pune (full truck)", "9965", Decimal(14), "Trip", Decimal("9800.00"), Decimal(5))])
    difficult = Inv("packaging", "GPI-26-0907", d, [Line("LDPE Packaging Bags 12x18", "3923", Decimal(1200), "Nos", Decimal("38.50"), Decimal(18)),
                                                    Line("Stretch Wrap Film 500mm", "3920", Decimal(25), "Roll", Decimal("640.00"), Decimal(18))])
    return [("01_normal_invoice.pdf", normal, "standard"), ("02_gst_arithmetic_discrepancy.pdf", discrepancy, "standard"),
            ("04_unusually_high_value.pdf", high, "standard"), ("05_difficult_layout_needs_correction.pdf", difficult, "difficult")]


def main(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    today = date.today()
    scen = scenarios(today)
    for name, inv, style in scen:
        (render_standard if style == "standard" else render_difficult)(inv, out / name)
    shutil.copyfile(out / "01_normal_invoice.pdf", out / "03_duplicate_of_01_renamed.pdf")
    # GSTR-2B (synthetic): normal matches, discrepancy partially (supplier reported correct tax), plus one the books do not have.
    with open(out / "gstr2b_synthetic.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["GSTIN of supplier", "Trade/Legal name", "Invoice number", "Invoice type", "Invoice Date", "Invoice Value", "Place of supply",
                    "Taxable Value", "Integrated Tax", "Central Tax", "State/UT Tax", "Cess"])
        for name, inv, _ in scen:
            a = inv.amounts()
            if "discrepancy" in name:
                tax = q2(sum(l.taxable * l.gst / 100 for l in inv.lines))
                a = {**a, "cgst": tax / 2, "sgst": tax / 2, "total": (a["taxable"] + tax).quantize(Decimal("1"))}
            w.writerow([inv.v["gstin"], inv.v["name"], inv.number, "Regular", inv.date.strftime("%d-%m-%Y"), a["total"], "27-Maharashtra",
                        a["taxable"], a["igst"], a["cgst"], a["sgst"], 0])
        w.writerow([VENDORS["chemicals"]["gstin"], VENDORS["chemicals"]["name"], "DCS/26/5512", "Regular", (today - timedelta(days=9)).strftime("%d-%m-%Y"),
                    "21240", "27-Maharashtra", "18000.00", "3240.00", "0", "0", "0"])
    (out / "README.txt").write_text(
        "SYNTHETIC DEMO DATA - every company, GSTIN and amount here is invented for demonstration.\n\n"
        "01 normal invoice            -> validates cleanly\n"
        "02 GST arithmetic discrepancy -> CGST and SGST printed unequal / wrong; GST-007/008/009 fail\n"
        "03 duplicate of 01 (renamed)  -> flagged as a duplicate (same checksum + same vendor/invoice no.)\n"
        "04 unusually high value       -> confirm it to raise a high-value anomaly vs vendor history (seed the demo org first)\n"
        "05 difficult layout           -> parser misses line items/taxable value; correct them in the review screen\n"
        "gstr2b_synthetic.csv          -> import on the GST page after confirming the invoices\n")
    print(f"Wrote demo files to {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../demo_data")
    main(Path(ap.parse_args().out))
