"""Rapprochement des scans transporteurs."""


def reconcile_scans(manifest, scans):
    seen, accepted, anomalies = set(), [], []
    for scan in scans:
        key = (scan['tracking_id'], scan['status'])
        if key in seen:
            anomalies.append({'tracking_id': scan['tracking_id'], 'type': 'duplicate_scan'})
            continue
        seen.add(key)
        accepted.append(scan)
        weight = scan['weight']
        expected = manifest[scan['tracking_id']]
        if abs(weight - expected) / expected > 0.05:
            anomalies.append({'tracking_id': scan['tracking_id'], 'type': 'weight_mismatch'})
    return {'scans': accepted, 'anomalies': anomalies}
