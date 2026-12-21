from totals import calc_tot
from invoice import invoice_total
def test_total():
    assert calc_tot([1, 2]) == invoice_total([1, 2]) == 3
