"""Historically priced returns, exact cumulative refunds and atomic stock restoration."""
from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal
import hashlib
import hmac
import json

from app import crud, return_crud as db, user_crud, inventory_crud
from app.database import transaction
from app.inventory_schemas import MAX_STOCK
from app.return_schemas import ReturnAvailability, AvailableLine, ReturnLineInput, QuotedReturnLine, ReturnQuote
from app.services.stock_service import verify_ledger, StockConflict
from app.utils.calculations import money, ZERO


class ReturnConflict(Exception):
    pass


class ReturnNotFound(Exception):
    pass


class ReturnForbidden(Exception):
    pass


def return_number(request_id):
    return "RET-" + request_id.hex


@contextmanager
def snapshot(conn):
    if conn.in_transaction:
        raise RuntimeError("Return reads require a fresh connection")
    conn.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    try:
        yield
    finally:
        conn.rollback()


def prorate(total, quantity, sold_quantity):
    if not 0 <= quantity <= sold_quantity or sold_quantity <= 0 or total < 0:
        raise ReturnConflict("Invalid historical quantity or amount")
    return money(total * Decimal(quantity) / Decimal(sold_quantity))


def _line_caps(invoice, lines):
    # Allocate invoice-level round-off across historical line totals, with
    # exact cent reconciliation. Never use current product price or GST rate.
    gross = sum((line["total_price"] for line in lines), ZERO)
    if (not lines or gross < 0 or invoice["grand_total"] < 0 or
            gross + invoice["round_off"] != invoice["grand_total"] or abs(invoice["round_off"]) > Decimal("0.50") or
            sum((l["taxable_amount"] for l in lines), ZERO) != invoice["taxable_amount"] or
            sum((l["tax_amount"] for l in lines), ZERO) != invoice["tax_amount"]):
        raise ReturnConflict("Historical invoice totals do not reconcile")
    if not gross and invoice["grand_total"] != 0:
        raise ReturnConflict("Zero historical line total has positive invoice balance")
    previous, cumulative, caps = ZERO, ZERO, {}
    for line in lines:
        if (line["quantity"] <= 0 or line["conversion_factor"] <= 0 or
                line["base_quantity"] != line["quantity"]*line["conversion_factor"] or
                min(line["taxable_amount"], line["tax_amount"], line["total_price"]) < 0 or
                line["taxable_amount"]+line["tax_amount"] != line["total_price"]):
            raise ReturnConflict("Historical invoice item is inconsistent")
        cumulative += line["total_price"]
        allocated = money(invoice["grand_total"]*cumulative/gross) if gross else ZERO
        caps[line["id"]] = allocated-previous
        previous = allocated
    if sum(caps.values(), ZERO) != invoice["grand_total"]:
        raise ReturnConflict("Refund allocation did not reconcile")
    return caps


def _history(invoice, lines, headers, history, caps):
    by_id = {l["id"]: l for l in lines}
    header_map = {r["id"]: r for r in headers}
    sums = defaultdict(lambda: ZERO)
    counts = defaultdict(int)
    quantities = defaultdict(int)
    nonrestocked = defaultdict(int)
    prior = defaultdict(lambda: {"quantity": 0, "taxable_amount": ZERO, "tax_amount": ZERO, "refund_amount": ZERO})
    # Process prior returns in return-header order and item order. Validate
    # cumulative historical refunds so legacy/inconsistent rows fail closed.
    for row in sorted(history, key=lambda r: (r["return_id"], r["id"])):
        line = by_id.get(row["invoice_item_id"])
        if line is None or row["return_id"] not in header_map:
            raise ReturnConflict("Return history references an unrelated invoice item")
        if (not 0 < row["quantity"] <= line["quantity"] or
                row["base_quantity"] != row["quantity"]*line["conversion_factor"] or
                not 0 <= row["restock_quantity"] <= row["base_quantity"] or
                min(row["taxable_amount"], row["tax_amount"], row["refund_amount"]) < 0):
            raise ReturnConflict("Historical return item is inconsistent")
        current = prior[line["id"]]
        current["quantity"] += row["quantity"]
        for field in ("taxable_amount", "tax_amount", "refund_amount"):
            current[field] += row[field]
            total = caps[line["id"]] if field == "refund_amount" else line[field]
            if current[field] != prorate(total, current["quantity"], line["quantity"]):
                raise ReturnConflict("Existing partial return amounts do not reconcile")
        sums[row["return_id"]] += row["refund_amount"]
        counts[row["return_id"]] += 1
        quantities[row["return_id"]] += row["quantity"]
        nonrestocked[row["return_id"]] += row["base_quantity"]-row["restock_quantity"]
    sold = sum((l["quantity"] for l in lines), 0)
    running = 0
    for header in sorted(headers, key=lambda r:r["id"]):
        rid = header["id"]
        running += quantities[rid]
        kind = header["return_type"]
        if (not counts[rid] or sums[rid] != header["refund_amount"] or
                (kind == "partial" and running >= sold) or
                (kind == "full" and running != sold) or
                (kind == "cancellation" and (len(headers) != 1 or running != sold or nonrestocked[rid]))):
            raise ReturnConflict("Historical return header does not reconcile")
    returned = sum((p["quantity"] for p in prior.values()), 0)
    sold = sum((l["quantity"] for l in lines), 0)
    refunded = sum((p["refund_amount"] for p in prior.values()), ZERO)
    cancelled = any(h["return_type"] == "cancellation" for h in headers)
    required_status = "cancelled" if cancelled else "returned" if returned == sold else "partially_returned" if returned else "completed"
    if (invoice["status"] != required_status or (cancelled and (len(headers) != 1 or returned != sold)) or
            not 0 <= refunded <= invoice["grand_total"]):
        raise ReturnConflict("Invoice status and existing return history disagree")
    return prior, returned, refunded


def _load(conn, invoice_id, locked):
    try:
        records = db.load_invoice(conn, invoice_id, locked)
    except db.ReturnHistoryError as exc:
        raise ReturnConflict(str(exc)) from exc
    if records is None:
        raise ReturnNotFound("Invoice not found")
    invoice, lines, payments, headers, history = records
    caps = _line_caps(invoice, lines)
    prior, returned, refunded = _history(invoice, lines, headers, history, caps)
    paid = (invoice["payment_status"] == "paid" and invoice["amount_paid"] == invoice["grand_total"]
            and sum((p["amount"] for p in payments), ZERO) == invoice["grand_total"])
    return invoice, lines, caps, prior, returned, refunded, paid


def _availability(data):
    invoice, lines, caps, prior, returned, refunded, paid = data
    items = []
    for line in lines:
        p = prior[line["id"]]
        items.append(AvailableLine(
            invoice_item_id=line["id"], product_id=line["product_id"], product_unit_id=line["product_unit_id"],
            product_name=line["product_name"], unit_name=line["unit_name"], conversion_factor=line["conversion_factor"],
            quantity_sold=line["quantity"], quantity_returned=p["quantity"],
            quantity_remaining=line["quantity"]-p["quantity"], refundable_remaining=caps[line["id"]]-p["refund_amount"],
        ))
    return ReturnAvailability(invoice_id=invoice["id"], invoice_number=invoice["invoice_number"],
                              invoice_status=invoice["status"], payment_status=invoice["payment_status"],
                              refund_supported=paid, cancellation_allowed=paid and invoice["status"]=="completed",
                              refunded_amount=refunded, refundable_remaining=invoice["grand_total"]-refunded, items=items)


def availability(conn, invoice_id):
    with snapshot(conn):
        return _availability(_load(conn, invoice_id, False))


def _prepare(conn, cart, locked):
    data = _load(conn, cart.invoice_id, locked)
    invoice, lines, caps, prior, returned, refunded, paid = data
    if not paid:
        raise ReturnConflict("Only fully paid invoices can be refunded; credit settlement must be handled separately")
    if invoice["status"] not in {"completed", "partially_returned"}:
        raise ReturnConflict("Invoice is already fully returned or cancelled")
    if cart.operation == "cancellation":
        if invoice["status"] != "completed" or returned:
            raise ReturnConflict("Cancellation requires an invoice with no earlier returns")
        selected = [ReturnLineInput(invoice_item_id=line["id"], quantity=line["quantity"],
                                    restock_quantity=line["base_quantity"]) for line in lines]
    else:
        selected = cart.items
    by_id = {line["id"]: line for line in lines}
    quoted = []
    for item in sorted(selected, key=lambda line: line.invoice_item_id):
        line = by_id.get(item.invoice_item_id)
        if line is None:
            raise ReturnNotFound("Invoice item does not belong to this invoice")
        p = prior[line["id"]]
        cumulative = p["quantity"]+item.quantity
        if cumulative > line["quantity"]:
            raise ReturnConflict("Return quantity exceeds remaining sold quantity")
        base = item.quantity*line["conversion_factor"]
        if item.restock_quantity > base:
            raise ReturnConflict("Restock quantity exceeds returned base quantity")
        amounts = {}
        for field in ("taxable_amount", "tax_amount", "refund_amount"):
            total = caps[line["id"]] if field == "refund_amount" else line[field]
            amounts[field] = prorate(total, cumulative, line["quantity"])-p[field]
        quoted.append(QuotedReturnLine(
            invoice_item_id=line["id"], product_id=line["product_id"], product_unit_id=line["product_unit_id"],
            product_name=line["product_name"], unit_name=line["unit_name"], conversion_factor=line["conversion_factor"],
            quantity=item.quantity, base_quantity=base, restock_quantity=item.restock_quantity, **amounts,
        ))
    complete = returned+sum(l.quantity for l in quoted) == sum(l["quantity"] for l in lines)
    kind = "cancellation" if cart.operation == "cancellation" else "full" if complete else "partial"
    status = "cancelled" if kind == "cancellation" else "returned" if complete else "partially_returned"
    amount = money(sum((l.refund_amount for l in quoted), ZERO))
    if refunded+amount > invoice["amount_paid"] or (complete and refunded+amount != invoice["grand_total"]):
        raise ReturnConflict("Refund exceeds or fails to reconcile historical payments")
    quote = ReturnQuote(invoice_id=invoice["id"], invoice_number=invoice["invoice_number"],
                        return_type=kind, invoice_status=invoice["status"], resulting_invoice_status=status,
                        prior_returned_quantity=returned, prior_refund_amount=refunded,
                        refund_amount=amount, items=quoted, quote_digest="")
    payload = dict(quote=quote.model_dump(mode="json", exclude={"quote_digest"}))
    # Include entire invoice-line return state, not only chosen lines.
    payload["history"] = _availability(data).model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return quote.model_copy(update={"quote_digest": hashlib.sha256(encoded).hexdigest()})


def quote_return(conn, cart):
    with snapshot(conn):
        return _prepare(conn, cart, False)


def create_in_transaction(conn, actor, request):
    if not conn.in_transaction:
        raise RuntimeError("Return requires an active transaction")
    account = user_crud.lock_user(conn, actor.id)
    if account is None or not account["is_active"] or account["role"] != "admin" or actor.role != "admin":
        raise ReturnForbidden("Administrator access required")
    number = return_number(request.request_id)
    if db.find_return_id(conn, number) is not None:
        raise ReturnConflict("Return already exists; retrieve it using the original request ID")
    quote = _prepare(conn, request.cart, True)
    if not hmac.compare_digest(quote.quote_digest, request.quote_digest):
        raise ReturnConflict("Return quote changed; refresh and confirm before recording refund")
    quantities = defaultdict(int)
    for line in quote.items:
        if line.restock_quantity:
            quantities[line.product_id] += line.restock_quantity
    products = {}
    for pid in sorted(quantities):
        product = crud.lock_product_by_id(conn, pid)
        if product is None:
            raise ReturnConflict("Historical product is missing")
        if product["stock_qty"]+quantities[pid] > MAX_STOCK:
            raise ReturnConflict("Restocking exceeds stock capacity")
        products[pid] = product
    for pid in sorted(quantities):
        try:
            verify_ledger(products[pid]["stock_qty"], inventory_crud.lock_ledger(conn, pid))
        except StockConflict as exc:
            raise ReturnConflict(str(exc)) from exc
    return_id = db.insert_return(conn, dict(return_number=number, invoice_id=quote.invoice_id, user_id=actor.id,
                                           return_type=quote.return_type, reason=request.reason, refund_amount=quote.refund_amount))
    for item in quote.items:
        db.insert_item(conn, dict(item.model_dump(), return_id=return_id))
    for pid, quantity in sorted(quantities.items()):
        before = products[pid]["stock_qty"]
        db.restore_stock(conn, pid, before, before+quantity)
        crud.create_stock_movement(conn, product_id=pid, invoice_id=quote.invoice_id, return_id=return_id,
                                   user_id=actor.id, movement_type="cancellation" if quote.return_type=="cancellation" else "return",
                                   quantity_change=quantity, stock_before=before, stock_after=before+quantity,
                                   remarks="Invoice cancellation" if quote.return_type=="cancellation" else "Invoice return")
    if quote.invoice_status != quote.resulting_invoice_status:
        db.update_invoice_status(conn, quote.invoice_id, quote.invoice_status, quote.resulting_invoice_status)
    saved = db.read_return(conn, return_id)
    if (saved is None or saved.refund_amount != quote.refund_amount or saved.return_type != quote.return_type or
            len(saved.items) != len(quote.items)):
        raise RuntimeError("Saved return did not reconcile")
    for actual, wanted in zip(saved.items, quote.items):
        expected = wanted.model_dump(include={"invoice_item_id","quantity","base_quantity","restock_quantity","taxable_amount","tax_amount","refund_amount"})
        if actual.model_dump(include=set(expected)) != expected:
            raise RuntimeError("Saved return line mismatch")
    return saved


def create_return(conn, actor, request):
    with transaction(conn):
        return create_in_transaction(conn, actor, request)


def get_return(conn, return_id):
    with snapshot(conn):
        row = db.read_return(conn, return_id)
        if row is None:
            raise ReturnNotFound("Return not found")
        return row


def by_request(conn, request_id):
    with snapshot(conn):
        rid = db.find_return_id(conn, return_number(request_id))
        row = db.read_return(conn, rid) if rid is not None else None
        if row is None:
            raise ReturnNotFound("Return not found for request ID")
        return row
