def report(rows=[]):
    rows.append({'name':'Total', 'score':sum(r['score'] for r in rows)})
    return sorted(rows, key=lambda r: -r['score'])
