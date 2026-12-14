from datetime import date
from decimal import Decimal as D

from app.services import gst
from app.services.extraction import normalize_invoice_number, parse_date, parse_decimal


def inv(**kw):
    base = dict(vendor_name="V", vendor_gstin=gst.make_gstin("27", "AABCP7312K"), buyer_gstin=gst.make_gstin("27", "AAKFS4821M"),
                invoice_number="A1", invoice_date=date(2026, 5, 1), taxable_value=D("1000.00"), cgst=D("90.00"), sgst=D("90.00"),
                total=D("1180.00"), items=[gst.LineData(quantity=D(10), rate=D(100), taxable_value=D(1000), gst_rate=D(18))])
    base.update(kw)
    return gst.InvoiceData(**base)


def statuses(i):
    res, _ = gst.validate(i)
    return {r.rule_id: r.status for r in res}


def test_gstin_checksum_known_valid_and_invalid():
    g = gst.make_gstin("27", "AABCP7312K")
    assert gst.gstin_checksum_ok(g)
    bad = g[:-1] + ("A" if g[-1] != "A" else "B")
    assert gst.gstin_format_ok(bad) and not gst.gstin_checksum_ok(bad)
    assert not gst.gstin_format_ok("27ABC")
    # Publicly documented sample GSTIN with a valid check digit
    assert gst.gstin_checksum_ok("27AAPFU0939F1ZV")


def test_clean_intra_state_invoice_validates():
    s = statuses(inv())
    assert all(v == "validated" for v in s.values()), s
    assert gst.overall_status(gst.validate(inv())[0]) == "validated"


def test_igst_on_intra_state_fails():
    s = statuses(inv(cgst=None, sgst=None, igst=D("180.00")))
    assert s["GST-007"] == "failed"


def test_cgst_on_inter_state_fails():
    s = statuses(inv(vendor_gstin=gst.make_gstin("24", "AACCG2290L")))
    assert s["GST-007"] == "failed"


def test_unequal_cgst_sgst_and_wrong_tax_detected():
    s = statuses(inv(cgst=D("120.00"), sgst=D("90.00"), total=D("1210.00")))
    assert s["GST-007"] == "failed" and s["GST-008"] == "failed"


def test_total_mismatch_detected_and_tolerance_respected():
    assert statuses(inv(total=D("1250.00")))["GST-009"] == "failed"
    assert statuses(inv(total=D("1180.40")))["GST-009"] == "validated"  # within ₹1 rounding


def test_line_arithmetic_and_invalid_rate():
    i = inv(items=[gst.LineData(quantity=D(10), rate=D(100), taxable_value=D(900), gst_rate=D(17))])
    s = statuses(i)
    assert s["GST-004"] == "failed" and s["GST-005"] == "failed"


def test_negative_or_zero_quantity_flagged():
    i = inv(items=[gst.LineData(quantity=D(-1), rate=D(100), taxable_value=D(-100), gst_rate=D(18))])
    assert statuses(i)["GST-004"] == "failed"


def test_missing_fields_and_unknown_supply_type():
    s = statuses(inv(vendor_gstin=None, invoice_number=None))
    assert s["GST-001"] == "needs_review" and s["GST-003"] == "failed" and s["GST-007"] == "needs_review"


def test_recomputation_ignores_stated_totals():
    _, comp = gst.validate(inv(total=D("1.00"), taxable_value=D("1.00")))
    assert comp.taxable_value == D("1000.00") and comp.tax == D("180.00") and comp.total == D("1180.00")


def test_parsers():
    assert parse_decimal("₹1,23,456.70") == D("123456.70")
    assert parse_decimal("(12.50)") == D("-12.50")
    assert parse_decimal("abc") is None
    assert parse_date("05-11-2026") == date(2026, 11, 5)
    assert parse_date("5 Nov 2026") == date(2026, 11, 5)
    assert normalize_invoice_number("INV/2026-0042") == normalize_invoice_number("inv 2026 0042") == "20260042"


def test_hindi_voice_transcripts_route_to_the_right_query():
    from app.services.assistant import detect_language, interpret

    cases = {"इस महीने कितना जीएसटी पे किया": "gst_paid", "पिछले महीने सबसे ज्यादा खर्च किस वेंडर पर हुआ": "top_vendor",
             "मेरा कितना पेमेंट बाकी है": "outstanding", "आने वाले पेमेंट कौन से हैं": "upcoming", "खर्चा क्यों बढ़ा": "expense_change",
             "किन बिलों पर ध्यान देना है": "attention", "इस महीने कितना खर्चा हुआ": "spend"}
    for q, tool in cases.items():
        assert interpret(q)[0] == tool, q
        assert detect_language(q, "auto") == "hi"
