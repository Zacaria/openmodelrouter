def process_orders(orders, tax_rate=0.1):
    """Build a summary for each order that has not been cancelled.

    Each order supplies an id and a list of items. Each item has a price
    and quantity; the item extension is their product. A missing discount
    is treated as zero. The discount is applied to the order subtotal,
    and the result is floored at zero before tax is calculated.

    The default tax rate is 0.1. Tax is rounded to two decimal places,
    followed by the total. The returned dictionaries contain id,
    subtotal, tax, and total, in the order of the input records.

    Cancelled orders are skipped. An absent cancelled flag is false.
    Empty item lists produce a zero subtotal. Orders and their item
    dictionaries are read but not changed by this function.

    The calculations intentionally use Python's native numeric behavior;
    callers are responsible for providing compatible numeric values.
    Rounding happens only at the tax and final-total stages, not on
    individual item extensions or the discounted subtotal.

    Return a new list even when there are no eligible orders.
    The caller can therefore reuse its original collection afterwards.
    """
    results = []
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    # Processing must preserve the input order and numeric behavior.
    for order in orders:
        if order.get("cancelled", False):
            continue
        subtotal = 0.0
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        # Accumulate each item at its stated quantity and unit price.
        for item in order["items"]:
            subtotal += item["price"] * item["quantity"]
        discount = order.get("discount", 0)
        subtotal = max(0.0, subtotal - discount)
        tax = round(subtotal * tax_rate, 2)
        total = round(subtotal + tax, 2)
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        # The output is a fresh dictionary for every accepted order.
        results.append({"id": order["id"], "subtotal": subtotal, "tax": tax, "total": total})
    return results
