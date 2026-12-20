"""Deterministic two-decimal POS calculations. No database or network access."""
from decimal import Decimal, ROUND_HALF_UP

from app.billing_schemas import Discount

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
HUNDRED = Decimal(100)
MAX_MONEY = Decimal("999999999999.99")


class CalculationError(ValueError):
    pass


def money(value):
    rounded = Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)
    if not -MAX_MONEY <= rounded <= MAX_MONEY:
        raise CalculationError("Amount exceeds supported invoice precision")
    return rounded


def discount_amount(base, discount: Discount):
    amount = money(base * discount.value / HUNDRED if discount.kind == "percent" else discount.value)
    if amount > base:
        raise CalculationError("Discount exceeds available line or bill amount")
    return amount


def allocate_discount(amount, bases):
    """Cumulative proportional allocation; exact sum and no line over-allocation."""
    total = sum(bases, ZERO)
    if amount < 0 or amount > total or any(base < 0 for base in bases):
        raise CalculationError("Invalid discount allocation")
    if not total:
        return [ZERO] * len(bases)
    cumulative, previous, shares = ZERO, ZERO, []
    for base in bases:
        cumulative += base
        allocated = money(amount * cumulative / total)
        shares.append(allocated - previous)
        previous = allocated
    if sum(shares, ZERO) != amount or any(not 0 <= share <= base for share, base in zip(shares, bases)):
        raise CalculationError("Discount allocation did not reconcile")
    return shares


def line_amounts(gross, item_discount, bill_discount, tax_rate, price_mode, intrastate):
    """Discounts in catalog price basis; saved subtotal/discounts exclude GST.

    Inclusive mode decomposes each line at cent precision, so the amount the
    customer sees after discounts equals the total, including extracted tax.
    """
    gross, item_discount, bill_discount = map(money, (gross, item_discount, bill_discount))
    after_item = gross - item_discount
    after_bill = after_item - bill_discount
    if min(gross, item_discount, bill_discount, after_bill) < 0:
        raise CalculationError("Invalid line discount")
    if not Decimal(0) <= tax_rate <= HUNDRED:
        raise CalculationError("Invalid tax rate")
    if price_mode == "inclusive":
        divisor = HUNDRED + tax_rate
        # Round extracted aggregate tax, then derive the taxable value by subtraction.
        def net(amount):
            return amount - money(amount * tax_rate / divisor)
        subtotal, mid, taxable = map(net, (gross, after_item, after_bill))
        tax = after_bill - taxable
    elif price_mode == "exclusive":
        subtotal, mid, taxable = gross, after_item, after_bill
        tax = money(taxable * tax_rate / HUNDRED)
    else:
        raise CalculationError("Invalid GST price mode")
    # Preserve the exact total tax; an odd paisa is assigned to CGST.
    cgst = money(tax / 2) if intrastate else ZERO
    sgst = tax - cgst if intrastate else ZERO
    igst = ZERO if intrastate else tax
    return dict(subtotal=subtotal, item_discount=subtotal-mid,
                bill_discount_share=mid-taxable, taxable_amount=taxable,
                tax_rate=tax_rate, cgst_amount=cgst, sgst_amount=sgst,
                igst_amount=igst, tax_amount=tax, total_price=money(taxable+tax))


def invoice_totals(lines, round_to_rupee=False):
    def total(field):
        return money(sum((getattr(line, field) for line in lines), ZERO))
    subtotal, item, bill = total("subtotal"), total("item_discount"), total("bill_discount_share")
    taxable, tax = total("taxable_amount"), total("tax_amount")
    exact = money(taxable + tax)
    grand = money(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if round_to_rupee else exact
    if subtotal - item - bill != taxable or total("total_price") != exact:
        raise CalculationError("Invoice line totals do not reconcile")
    return dict(subtotal=subtotal, item_discount_amount=item, bill_discount_amount=bill,
                discount_amount=money(item+bill), taxable_amount=taxable,
                cgst_amount=total("cgst_amount"), sgst_amount=total("sgst_amount"),
                igst_amount=total("igst_amount"), tax_amount=tax,
                round_off=grand-exact, grand_total=grand)


def payment_totals(grand, payments, allow_credit, customer_id):
    applied = money(sum((p.amount for p in payments), ZERO))
    if applied > grand:
        raise CalculationError("Payments applied exceed grand total")
    if applied < grand and (not allow_credit or customer_id is None):
        raise CalculationError("Outstanding balance requires credit approval and a customer")
    rows = []
    for p in payments:
        tendered = (p.amount_tendered if p.amount_tendered is not None else p.amount) if p.payment_mode == "cash" else None
        change = money(tendered-p.amount) if tendered is not None else ZERO
        rows.append(dict(payment_mode=p.payment_mode, amount=p.amount, amount_tendered=tendered,
                         change_returned=change, transaction_reference=p.transaction_reference))
    modes = {p.payment_mode for p in payments}
    status = "paid" if applied == grand else "partial" if applied else "unpaid"
    mode = "credit" if status != "paid" else "split" if len(modes) > 1 else next(iter(modes), "cash")
    return dict(payment_mode=mode, amount_paid=applied,
                change_returned=money(sum((row["change_returned"] for row in rows), ZERO)),
                payment_status=status), rows
