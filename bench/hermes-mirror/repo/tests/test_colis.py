import unittest
from datetime import datetime
from decimal import Decimal

from colis.ledger import reconcile_scans
from colis.pricing import quote_parcel
from colis.routing import pickup_date, select_carrier


class TestBaseline(unittest.TestCase):
    def test_quote(self):
        self.assertEqual(quote_parcel('FR', 'rapid', 1, 10, 10, 10), Decimal('11.20'))

    def test_routing(self):
        self.assertEqual(select_carrier(2, 10, 10, 10), 'rapid')
        self.assertEqual(str(pickup_date(datetime(2026, 4, 28, 10))), '2026-04-28')

    def test_ledger(self):
        scan = {'tracking_id': 'T1', 'status': 'sent', 'hub_code': 'H1', 'date': '2026-04-28', 'weight': 2, 'unit': 'kg'}
        self.assertEqual(reconcile_scans({'T1': 2}, [scan])['anomalies'], [])


if __name__ == '__main__':
    unittest.main()
