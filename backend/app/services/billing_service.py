"""Consistent quote, locked checkout and durable invoice snapshots."""
from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal
import hashlib
import hmac
import json
import os
import re

from app import billing_crud as invoices, crud, customer_crud, product_unit_crud, user_crud
from app.billing_schemas import CartRequest, CheckoutRequest, Quote, QuotedItem
from app.database import transaction
from app.utils import calculations as calc


class BillingConflict(Exception):
    pass


class BillingNotFound(Exception):
    pass


class BillingForbidden(Exception):
    pass


class BillingConfigurationError(Exception):
    pass


def billing_config():
    mode = os.getenv("STATIONERY_GST_PRICE_MODE", "").lower().strip()
    state = os.getenv("STATIONERY_SHOP_STATE_CODE", "").strip()
    if mode not in {"inclusive", "exclusive"} or not re.fullmatch(r"[0-9]{2}", state, re.ASCII) or state == "00":
        raise BillingConfigurationError("Set STATIONERY_GST_PRICE_MODE and STATIONERY_SHOP_STATE_CODE before billing")
    return mode, state


def invoice_number(checkout_id):
    # A development checkout reference, unique under the existing invoice_number
    # constraint. Not a statutory/fiscal numbering sequence.
    return "POS-" + checkout_id.hex


@contextmanager
def read_snapshot(conn):
    if conn.in_transaction:
        raise RuntimeError("Billing reads require a fresh connection")
    conn.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    try:
        yield
    finally:
        conn.rollback()


def _customer_snapshot(conn, cart, shop_state, locked):
    if cart.customer_id is None:
        customer = dict(customer_id=None, customer_name="Walk-in Customer",
                        customer_gstin=None, customer_address=None)
        state = cart.place_of_supply or shop_state
    else:
        read = customer_crud.lock_customer if locked else customer_crud.read_customer
        row = read(conn, cart.customer_id)
        if row is None:
            raise BillingNotFound("Customer not found")
        if not row["is_active"]:
            raise BillingConflict("Customer is inactive")
        gstin, stored = row["gstin"], row["state_code"]
        prefix = gstin[:2] if gstin else None
        if prefix and stored and prefix != stored:
            raise BillingConflict("Customer GSTIN and state code disagree")
        state = cart.place_of_supply or stored or prefix or shop_state
        if prefix and state != prefix:
            raise BillingConflict("Place of supply differs from customer GSTIN prefix; correct customer details")
        customer = dict(customer_id=row["id"], customer_name=row["name"],
                        customer_gstin=gstin, customer_address=row["address"])
    if not re.fullmatch(r"[0-9]{2}", state, re.ASCII) or state == "00":
        raise BillingConflict("Invalid place of supply")
    return dict(**customer, place_of_supply=state)


def _prepare(conn, cart: CartRequest, locked: bool):
    """No writes. Lock parent products first, then units in deterministic order."""
    mode, shop_state = billing_config()
    customer = _customer_snapshot(conn, cart, shop_state, locked)
    product_read = crud.lock_product_by_id if locked else crud.get_product_by_id
    products = {}
    for product_id in sorted({line.product_id for line in cart.items}):
        row = product_read(conn, product_id)
        if row is None:
            raise BillingNotFound("Product not found: " + str(product_id))
        if not row["is_active"]:
            raise BillingConflict("Product is inactive: " + str(product_id))
        products[product_id] = row
    unit_read = product_unit_crud.lock_unit if locked else product_unit_crud.read_unit
    units = {}
    for product_id, unit_id in sorted((line.product_id, line.product_unit_id)
                                      for line in cart.items if line.product_unit_id is not None):
        row = unit_read(conn, product_id, unit_id)
        if row is None or row["product_id"] != product_id:
            raise BillingNotFound("Bulk unit does not belong to product or does not exist")
        if not row["is_active"]:
            raise BillingConflict("Bulk unit is inactive")
        units[(product_id, unit_id)] = row

    quantity_by_product = defaultdict(int)
    prepared = []
    for line in cart.items:
        p = products[line.product_id]
        u = units.get((line.product_id, line.product_unit_id))
        factor = u["conversion_factor"] if u else 1
        qty = line.quantity * factor
        if not 0 < qty <= 2147483647 or factor <= 0:
            raise BillingConflict("Base quantity exceeds inventory capacity")
        quantity_by_product[line.product_id] += qty
        unit_price = calc.money(u["selling_price"] if u else p["selling_price"])
        gross = calc.money(unit_price * line.quantity)
        discount = calc.discount_amount(gross, line.discount)
        prepared.append(dict(
            product_id=line.product_id, product_unit_id=line.product_unit_id,
            product_name=p["name"], sku=u["sku"] if u else p["sku"], hsn_code=p["hsn_code"],
            unit_name=u["unit_name"] if u else p["unit"], quantity=line.quantity,
            conversion_factor=factor, base_quantity=qty, unit_price=unit_price,
            tax_rate=Decimal(p["tax_rate"]), catalog_subtotal=gross, catalog_item_discount=discount,
        ))
    for pid, qty in quantity_by_product.items():
        if qty > products[pid]["stock_qty"]:
            raise BillingConflict("Insufficient stock for product " + str(pid))
    bases = [p["catalog_subtotal"]-p["catalog_item_discount"] for p in prepared]
    discount = calc.discount_amount(calc.money(sum(bases, calc.ZERO)), cart.bill_discount)
    shares = calc.allocate_discount(discount, bases)
    lines = []
    for item, share in zip(prepared, shares):
        amounts = calc.line_amounts(item["catalog_subtotal"], item["catalog_item_discount"], share,
                                    item["tax_rate"], mode, customer["place_of_supply"] == shop_state)
        lines.append(QuotedItem(**{**item, **amounts, "catalog_bill_discount": share}))
    values = dict(**calc.invoice_totals(lines, cart.round_to_rupee), **customer,
                  price_mode=mode, shop_state_code=shop_state, items=lines)
    quote = Quote(**values, quote_digest="")
    # Stable canonical JSON. A digest detects a stale quote; it is not an auth token.
    canonical = json.dumps(quote.model_dump(mode="json", exclude={"quote_digest"}), sort_keys=True,
                           ensure_ascii=True, separators=(",", ":"))
    quote = quote.model_copy(update={"quote_digest": hashlib.sha256(canonical.encode("utf-8")).hexdigest()})
    return quote, products, quantity_by_product


def quote_cart(conn, cart):
    with read_snapshot(conn):
        return _prepare(conn, cart, locked=False)[0]


def create_in_transaction(conn, actor, request: CheckoutRequest):
    """Caller owns transaction. Shared by production and rollback-only MySQL checks."""
    if not conn.in_transaction:
        raise RuntimeError("Checkout requires an active transaction")
    # Lock and re-check cashier/admin status before taking other business locks.
    account = user_crud.lock_user(conn, actor.id)
    if account is None or not account["is_active"] or account["role"] != actor.role or actor.role not in {"admin", "cashier"}:
        raise BillingForbidden("Account is no longer authorized")
    number = invoice_number(request.checkout_id)
    if invoices.find_invoice_id(conn, number) is not None:
        raise BillingConflict("Checkout already exists. Retrieve invoice by checkout ID; do not resubmit with a new ID.")
    quote, products, quantities = _prepare(conn, request.cart, locked=True)
    if not hmac.compare_digest(quote.quote_digest, request.quote_digest):
        raise BillingConflict("Cart or prices changed. Refresh quote and confirm total before checkout.")
    payment, rows = calc.payment_totals(quote.grand_total, request.payments,
                                       request.allow_credit, quote.customer_id)
    # Public quote fields only; cost snapshot sourced separately from locked product row.
    header = quote.model_dump(exclude={"items", "quote_digest", "price_mode", "shop_state_code"})
    invoice_id = invoices.insert_invoice(conn, dict(**header, **payment, invoice_number=number,
                                                      user_id=actor.id, status="completed"))
    for line in quote.items:
        data = line.model_dump()
        data.update(invoice_id=invoice_id, cost_price=products[line.product_id]["cost_price"])
        invoices.insert_item(conn, data)
    for row in rows:
        invoices.insert_payment(conn, dict(**row, invoice_id=invoice_id))
    for product_id, quantity in sorted(quantities.items()):
        before = products[product_id]["stock_qty"]
        invoices.deduct_stock(conn, product_id, before, quantity)
        crud.create_stock_movement(conn, product_id=product_id, movement_type="sale",
                                   quantity_change=-quantity, stock_before=before,
                                   stock_after=before-quantity, invoice_id=invoice_id,
                                   user_id=actor.id, remarks="POS sale")
    # Read and validate saved detail before commit.
    response = invoices.read_invoice(conn, invoice_id)
    if response is None or len(response.items) != len(quote.items) or len(response.payments) != len(rows):
        raise RuntimeError("Saved invoice failed verification")
    if response.grand_total != quote.grand_total or response.amount_paid != payment["amount_paid"]:
        raise RuntimeError("Saved invoice totals failed verification")
    return response


def checkout(conn, actor, request):
    with transaction(conn):
        return create_in_transaction(conn, actor, request)


def get_invoice(conn, invoice_id):
    with read_snapshot(conn):
        detail = invoices.read_invoice(conn, invoice_id)
        if detail is None:
            raise BillingNotFound("Invoice not found")
        return detail


def get_invoice_by_checkout(conn, checkout_id):
    with read_snapshot(conn):
        iid = invoices.find_invoice_id(conn, invoice_number(checkout_id))
        detail = invoices.read_invoice(conn, iid) if iid is not None else None
        if detail is None:
            raise BillingNotFound("Invoice not found for checkout ID")
        return detail
