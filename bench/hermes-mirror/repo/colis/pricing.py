"""Calcul des devis."""
from decimal import ROUND_HALF_UP, Decimal

from .catalog import BASE_RATES, FUEL, PER_KG, REMOTE_PREFIXES


def volumetric_weight_kg(length, width, height):
    return length * width * height // 5000


def billable_weight_kg(weight_kg, length, width, height):
    return max(weight_kg, volumetric_weight_kg(length, width, height))


def quote_parcel(zone, carrier, weight_kg, length, width, height,
                 promo_percent=0, fragile=False, postal_code=''):
    weight = billable_weight_kg(weight_kg, length, width, height)
    base = Decimal(str(BASE_RATES[zone][carrier]))
    extra = Decimal(str(max(0, weight - 1))) * Decimal(str(PER_KG[carrier]))
    fuel = base * Decimal(str(FUEL[carrier]))
    flat = (Decimal('7.50') if fragile else Decimal(0))
    flat += Decimal('11.00') if postal_code.startswith(REMOTE_PREFIXES) else Decimal(0)
    total = (base + fuel + flat) * (1 - Decimal(str(promo_percent)) / 100) + extra
    return total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
