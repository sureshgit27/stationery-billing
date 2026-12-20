"""Atomic inventory receipt/adjustment; preserves existing product CRUD service."""
from contextlib import contextmanager

from app import crud, inventory_crud as inventory, product_unit_crud, user_crud
from app.database import transaction
from app.inventory_schemas import MAX_STOCK, StockChange


class StockConflict(Exception):
    pass


class StockNotFound(Exception):
    pass


class StockForbidden(Exception):
    pass


@contextmanager
def read_snapshot(conn):
    if conn.in_transaction:
        raise RuntimeError("Inventory reads require a fresh connection")
    conn.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    try:
        yield
    finally:
        conn.rollback()


def verify_ledger(stock, rows):
    previous = 0
    for row in rows:
        change, before, after = (row["quantity_change"], row["stock_before"], row["stock_after"])
        if before != previous or change == 0 or min(before, after) < 0 or after != before + change:
            raise StockConflict("Stock movement history does not reconcile; investigation required")
        previous = after
    if previous != stock:
        raise StockConflict("Product stock differs from movement history; investigation required")


def change_in_transaction(conn, actor, change: StockChange):
    if not conn.in_transaction:
        raise RuntimeError("Stock operation requires active transaction")
    account = user_crud.lock_user(conn, actor.id)
    if account is None or not account["is_active"] or account["role"] != "admin" or actor.role != "admin":
        raise StockForbidden("Administrator access required")
    product = crud.lock_product_by_id(conn, change.product_id)
    if product is None:
        raise StockNotFound("Product not found")
    if not product["is_active"]:
        raise StockConflict("Inactive product cannot receive stock changes")
    before = product["stock_qty"]
    if before != change.expected_stock:
        raise StockConflict("Stock has changed. Refresh product and confirm before retrying.")
    factor = 1
    if change.product_unit_id is not None:
        unit = product_unit_crud.lock_unit(conn, change.product_id, change.product_unit_id)
        if unit is None or unit["product_id"] != change.product_id:
            raise StockNotFound("Bulk unit does not belong to product or does not exist")
        if not unit["is_active"]:
            raise StockConflict("Inactive bulk unit cannot receive stock")
        factor = unit["conversion_factor"]
        if factor <= 0:
            raise StockConflict("Invalid bulk conversion factor")
    quantity = change.quantity_change * factor
    after = before + quantity
    if not -MAX_STOCK <= quantity <= MAX_STOCK or not 0 <= after <= MAX_STOCK:
        raise StockConflict("Stock change would create negative stock or exceed database capacity")
    ledger = inventory.lock_ledger(conn, change.product_id)
    verify_ledger(before, ledger)
    if (ledger[-1]["id"] if ledger else None) != change.expected_last_movement_id:
        raise StockConflict("Stock history has changed. Refresh product and confirm before retrying.")
    inventory.update_stock(conn, change.product_id, before, after)
    movement_id = crud.create_stock_movement(
        conn, product_id=change.product_id, movement_type=change.movement_type,
        quantity_change=quantity, stock_before=before, stock_after=after,
        user_id=actor.id, remarks=change.remarks,
    )
    movement = inventory.read_movement(conn, movement_id)
    if movement is None or (
        movement.product_id, movement.user_id, movement.invoice_id, movement.return_id,
        movement.movement_type, movement.quantity_change, movement.stock_before, movement.stock_after
    ) != (change.product_id, actor.id, None, None, change.movement_type, quantity, before, after):
        raise RuntimeError("Saved movement did not match requested stock change")
    return movement


def change_stock(conn, actor, change):
    with transaction(conn):
        return change_in_transaction(conn, actor, change)
