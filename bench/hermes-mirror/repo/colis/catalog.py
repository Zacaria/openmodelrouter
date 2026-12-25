"""Catalogue de tarifs et de transit."""
from datetime import date

ZONES = ('FR', 'EU', 'INTL', 'DOM')
CARRIERS = ('rapid', 'eco', 'heavy')
BASE_RATES = {
    'FR': {'rapid': 10, 'eco': 7, 'heavy': 18},
    'EU': {'rapid': 18, 'eco': 12, 'heavy': 25},
    'INTL': {'rapid': 30, 'eco': 22, 'heavy': 40},
    'DOM': {'rapid': 25, 'eco': 19, 'heavy': 35},
}
PER_KG = {'rapid': 2.0, 'eco': 1.0, 'heavy': 1.5}
FUEL = {'rapid': 0.12, 'eco': 0.06, 'heavy': 0.15}
MAX_WEIGHT = {'rapid': 20.0, 'eco': 30.0, 'heavy': 120.0}
TRANSIT_DAYS = {'rapid': 1, 'eco': 3, 'heavy': 5}
REMOTE_PREFIXES = ('200', '201', '202', '974', '976')
HOLIDAYS = {date.fromisoformat(d) for d in (
    '2026-01-01', '2026-04-06', '2026-05-01', '2026-05-08',
    '2026-07-14', '2026-11-11', '2026-12-25',
)}
