SYNTHETIC DEMO DATA - every company, GSTIN and amount here is invented for demonstration.

01 normal invoice            -> validates cleanly
02 GST arithmetic discrepancy -> CGST and SGST printed unequal / wrong; GST-007/008/009 fail
03 duplicate of 01 (renamed)  -> flagged as a duplicate (same checksum + same vendor/invoice no.)
04 unusually high value       -> confirm it to raise a high-value anomaly vs vendor history (seed the demo org first)
05 difficult layout           -> parser misses line items/taxable value; correct them in the review screen
gstr2b_synthetic.csv          -> import on the GST page after confirming the invoices
