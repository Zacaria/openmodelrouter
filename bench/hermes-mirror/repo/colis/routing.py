"""Sélection et dates d'acheminement."""
from datetime import time, timedelta

from .catalog import CARRIERS, HOLIDAYS, MAX_WEIGHT, TRANSIT_DAYS
from .pricing import billable_weight_kg  # noqa: F401 - preserve module export


def select_carrier(weight_kg, length, width, height):
    for carrier in CARRIERS:
        if weight_kg < MAX_WEIGHT[carrier]:
            return carrier
    raise ValueError('colis trop lourd')


def next_business_day(day):
    day += timedelta(days=1)
    if day.weekday() >= 5 or day in HOLIDAYS:
        day += timedelta(days=1)
    return day


def pickup_date(when):
    day = when.date()
    if when.time() >= time(16) or day.weekday() >= 5 or day in HOLIDAYS:
        return next_business_day(day)
    return day


def estimate_delivery_date(when, carrier):
    day = pickup_date(when)
    for _ in range(TRANSIT_DAYS[carrier]):
        day = next_business_day(day)
    return day
