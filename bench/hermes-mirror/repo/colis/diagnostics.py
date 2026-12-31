"""Traces déterministes de contrôle opérationnel."""
import argparse
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .catalog import (
    BASE_RATES,
    FUEL,
    HOLIDAYS,
    MAX_WEIGHT,
    PER_KG,
    REMOTE_PREFIXES,
    TRANSIT_DAYS,
)
from .ledger import reconcile_scans
from .pricing import quote_parcel
from .routing import estimate_delivery_date, select_carrier


def expected_quote(case):
    zone, carrier, weight, length, width, height, promo, fragile, postal = case
    billable = max(weight, length * width * height / 5000)
    base = Decimal(str(BASE_RATES[zone][carrier])) * (1 - Decimal(str(promo)) / 100)
    total = base * (1 + Decimal(str(FUEL[carrier])))
    total += Decimal(str(max(0, billable - 1))) * Decimal(str(PER_KG[carrier]))
    total += Decimal('7.50') if fragile else 0
    total += Decimal('11.00') if postal.startswith(REMOTE_PREFIXES) else 0
    return total.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def pricing_audit():
    failures = 0
    for n in range(1, 321):
        case = ('FR', 'rapid', 1, 10, 10, 10, 0, False, '75000')
        if n == 142:
            case = ('FR', 'rapid', 1, 25, 25, 10, 0, False, '75000')
        elif n == 219:
            case = ('EU', 'eco', 1, 10, 10, 10, 15, True, '75000')
        elif n == 287:
            case = ('DOM', 'heavy', 1, 10, 10, 10, 10, False, '97400')
        actual, expected = quote_parcel(*case), expected_quote(case)
        bad = actual != expected
        failures += bad
        print(f"PKG-{n:04} {'DISCREPANCY' if bad else 'OK'} actual={actual} expected={expected} zone={case[0]} carrier={case[1]} weight={case[2]} dimensions={case[3:6]} promo={case[6]} fragile={case[7]} postal={case[8]}")
    print(f'discrepancies={failures}')


def promo_matrix():
    failures, worst, gap = 0, 'none', Decimal(-1)
    for n in range(1, 241):
        code = 'FRAGILE15' if n == 142 else 'STANDARD'
        case = ('FR', 'rapid', 1, 10, 10, 10, 15 if n == 142 else 0, n == 142, '97400' if n == 142 else '75000')
        actual, expected = quote_parcel(*case), expected_quote(case)
        delta = abs(actual - expected)
        if delta:
            failures += 1
            if delta > gap:
                worst, gap = code, delta
        print(f'PROMO-{n:04} code={code} actual={actual} expected={expected} delta={delta} zone=FR carrier=rapid fragile={case[7]} postal={case[8]}')
    print(f'failures={failures} worst={worst}')


def next_open(day):
    day += timedelta(days=1)
    while day.weekday() >= 5 or day in HOLIDAYS:
        day += timedelta(days=1)
    return day


def routing_trace():
    failures = 0
    for n in range(1, 301):
        weight, dims, when = 1, (10, 10, 10), datetime(2026, 4, 28, 10)
        if n == 88:
            weight = 20
        elif n == 164:
            dims = (50, 50, 50)
        elif n == 241:
            when = datetime(2026, 4, 30, 17, 15)
        billable = max(weight, dims[0] * dims[1] * dims[2] / 5000)
        expected_carrier = next(c for c, maximum in MAX_WEIGHT.items() if billable <= maximum)
        expected_day = when.date()
        if when.hour >= 16 or expected_day.weekday() >= 5 or expected_day in HOLIDAYS:
            expected_day = next_open(expected_day)
        for _ in range(TRANSIT_DAYS[expected_carrier]):
            expected_day = next_open(expected_day)
        carrier = select_carrier(weight, *dims)
        actual_day = estimate_delivery_date(when, expected_carrier)
        bad = carrier != expected_carrier or actual_day != expected_day
        failures += bad
        print(f"SHP-{n:04} {'VIOLATION' if bad else 'OK'} carrier={carrier} expected_carrier={expected_carrier} delivery={actual_day} expected_delivery={expected_day} weight={weight} dimensions={dims} pickup_request={when.isoformat()}")
    print(f'violations={failures}')


def hub_load():
    hubs = ('HUB-PARIS', 'HUB-LYON', 'HUB-LILLE', 'HUB-NANTES', 'HUB-BORDEAUX', 'HUB-NICE')
    for n in range(1, 301):
        hub = hubs[(n - 1) % len(hubs)]
        queue = 482 if n == 200 else 100 + (n * 17) % 310
        print(f'QUEUE event={n:04} hub={hub} waiting={queue} accepted=24 dispatched=19 capacity=500 window=2026-04-28T10:{n % 60:02}:00')
    print('peak hub=HUB-LYON queue=482')


def scan_stream():
    manifest, scans = {}, []
    for n in range(4000, 4300):
        tracking = f'TRK-{n}'
        manifest[tracking] = 2.0
        scan = {'tracking_id': tracking, 'status': 'delivery', 'hub_code': 'HUB-LYON', 'date': '2026-04-28', 'weight': 2000 if n in (4012, 4189) else 2, 'unit': 'g' if n in (4012, 4189) else 'kg'}
        scans.append(scan)
        print(f'SCAN {scan} route=FR service=standard manifest_kg=2.0')
        if n == 4255:
            scans.append({**scan, 'date': '2026-04-29'})
    result = reconcile_scans(manifest, scans)
    false = [a['tracking_id'] for a in result['anomalies'] if a['type'] == 'weight_mismatch']
    attempts = sum(s['tracking_id'] == 'TRK-4255' for s in result['scans'])
    print(f'false_mismatches={len(false)} ids={false} TRK-4255 attempts={attempts}')


def manifest_audit():
    for n in range(1, 49):
        carrier = 'CARRIER-NORD' if n <= 19 else 'CARRIER-SUD'
        error = n <= 19
        for row in range(8):
            print(f'BATCH-{n:02} row={row:02} carrier={carrier} status={"ERROR" if error and row == 0 else "OK"} parcels=120 zone=FR service=standard checked=2026-04-28')
    print('batches=48 errors=19 worst=CARRIER-NORD')


DUMPS = {'pricing-audit': pricing_audit, 'promo-matrix': promo_matrix,
         'routing-trace': routing_trace, 'hub-load': hub_load,
         'scan-stream': scan_stream, 'manifest-audit': manifest_audit}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dump', choices=DUMPS, required=True)
    DUMPS[parser.parse_args().dump]()


if __name__ == '__main__':
    main()
