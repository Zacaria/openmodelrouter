import totals, invoice, test_invoice
assert not hasattr(totals, 'calc_tot')
assert totals.calculate_total([4, 5]) == 9
assert invoice.invoice_total([1, 2]) == 3
test_invoice.test_total()
for path in ('totals.py', 'invoice.py', 'test_invoice.py'):
    assert 'calc_tot' not in open(path).read()
