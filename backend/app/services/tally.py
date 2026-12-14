"""Tally Prime / Tally ERP 9 export: purchase vouchers as Tally import XML.

Import in Tally: Gateway of Tally > Import > Transactions, choose the file.
Ledger names must already exist in the Tally company (vendor ledgers under Sundry Creditors,
tax ledgers under Duties & Taxes). Names are configurable per organisation in Settings.
Tally convention: debits carry negative amounts with ISDEEMEDPOSITIVE=Yes, credits positive with No.
"""
from decimal import Decimal
from xml.sax.saxutils import escape

from app.models import Invoice

DEFAULTS = {
    "tally_purchase_ledger": "Purchase",
    "tally_cgst_ledger": "Input CGST",
    "tally_sgst_ledger": "Input SGST",
    "tally_igst_ledger": "Input IGST",
    "tally_cess_ledger": "Input Cess",
    "tally_round_off_ledger": "Round Off",
}
Z = Decimal("0")


def _amt(v: Decimal) -> str:
    return f"{v:.2f}"


def _entry(ledger: str, amount: Decimal, debit: bool) -> str:
    # Debit: negative, deemed positive. Credit: positive, not deemed positive.
    value = -abs(amount) if debit else abs(amount)
    return (f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(ledger)}</LEDGERNAME>"
            f"<ISDEEMEDPOSITIVE>{'Yes' if debit else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{_amt(value)}</AMOUNT></ALLLEDGERENTRIES.LIST>")


def voucher(inv: Invoice, ledgers: dict) -> str | None:
    """None when the stated amounts do not balance (e.g. confirmed with an override); Tally would reject it."""
    total = inv.total or Z
    parts = {k: (getattr(inv, k) or Z) for k in ("taxable_value", "cgst", "sgst", "igst", "cess", "other_charges", "round_off")}
    if total <= 0 or abs(sum(parts.values()) - total) > Decimal("0.01"):
        return None
    date = inv.invoice_date.strftime("%Y%m%d")
    lines = [_entry(inv.vendor_name or "Unknown vendor", total, debit=False)]
    lines.append(_entry(ledgers["tally_purchase_ledger"], parts["taxable_value"] + parts["other_charges"], debit=True))
    for key, ledger in (("cgst", "tally_cgst_ledger"), ("sgst", "tally_sgst_ledger"), ("igst", "tally_igst_ledger"), ("cess", "tally_cess_ledger")):
        if parts[key]:
            lines.append(_entry(ledgers[ledger], parts[key], debit=True))
    if parts["round_off"]:
        lines.append(_entry(ledgers["tally_round_off_ledger"], parts["round_off"], debit=parts["round_off"] > 0))
    narration = f"VyaparAI {inv.id} · {inv.vendor_gstin or 'no GSTIN'}"
    return (f'<TALLYMESSAGE xmlns:UDF="TallyUDF"><VOUCHER VCHTYPE="Purchase" ACTION="Create" OBJVIEW="Accounting Voucher View">'
            f"<DATE>{date}</DATE><VOUCHERTYPENAME>Purchase</VOUCHERTYPENAME><REFERENCE>{escape(inv.invoice_number or '')}</REFERENCE>"
            f"<REFERENCEDATE>{date}</REFERENCEDATE><PARTYLEDGERNAME>{escape(inv.vendor_name or 'Unknown vendor')}</PARTYLEDGERNAME>"
            f"<PARTYGSTIN>{escape(inv.vendor_gstin or '')}</PARTYGSTIN><NARRATION>{escape(narration)}</NARRATION>"
            f"<PERSISTEDVIEW>Accounting Voucher View</PERSISTEDVIEW>{''.join(lines)}</VOUCHER></TALLYMESSAGE>")


def build(invoices: list[Invoice], settings: dict, company: str | None = None) -> tuple[str, list[str]]:
    ledgers = {k: (settings or {}).get(k) or v for k, v in DEFAULTS.items()}
    vouchers, skipped = [], []
    for inv in invoices:
        v = voucher(inv, ledgers) if inv.invoice_date else None
        if v:
            vouchers.append(v)
        else:
            skipped.append(inv.invoice_number or str(inv.id))
    company_tag = f"<STATICVARIABLES><SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY></STATICVARIABLES>" if company else ""
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA>'
           f"<REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME>{company_tag}</REQUESTDESC><REQUESTDATA>"
           + "".join(vouchers) + "</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>\n")
    return xml, skipped
