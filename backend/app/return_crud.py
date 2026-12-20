"""Parameterized returns SQL. Existing invoice totals and payments are immutable."""
from app.database import fetch_one, fetch_all, execute_query
from app.return_schemas import ReturnDetail, ReturnList, ReturnRecord

RETURN_COLUMNS = ("return_number", "invoice_id", "user_id", "return_type", "reason", "refund_amount")
LINE_COLUMNS = ("return_id", "invoice_item_id", "quantity", "base_quantity", "restock_quantity",
                "taxable_amount", "tax_amount", "refund_amount")
HEADER_SELECT = "id, " + ", ".join(RETURN_COLUMNS) + ", created_at"
LINE_SELECT = "id, " + ", ".join(LINE_COLUMNS)


class ReturnHistoryError(RuntimeError):
    pass


def _tx(conn):
    if not conn.in_transaction:
        raise RuntimeError("Return write requires an active transaction")


def load_invoice(conn, invoice_id, locked):
    if locked:
        _tx(conn)
    suffix = " FOR UPDATE" if locked else ""
    invoice = fetch_one(conn, "SELECT * FROM invoices WHERE id = %s" + suffix, (invoice_id,))
    if invoice is None:
        return None
    lines = fetch_all(conn, "SELECT * FROM invoice_items WHERE invoice_id = %s ORDER BY id" + suffix, (invoice_id,))
    payments = fetch_all(conn, "SELECT amount FROM payments WHERE invoice_id = %s ORDER BY id" + suffix, (invoice_id,))
    headers = fetch_all(conn, "SELECT " + HEADER_SELECT + " FROM `returns` WHERE invoice_id = %s ORDER BY id" + suffix, (invoice_id,))
    foreign_link = fetch_one(conn, """SELECT ri.id FROM return_items ri
        JOIN invoice_items ii ON ii.id = ri.invoice_item_id
        JOIN `returns` r ON r.id = ri.return_id
        WHERE ii.invoice_id = %s AND r.invoice_id <> %s LIMIT 1""" + suffix, (invoice_id, invoice_id))
    if foreign_link is not None:
        raise ReturnHistoryError("Another invoice return references this invoice item")
    history = []
    for header in headers:
        history.extend(fetch_all(conn, "SELECT " + LINE_SELECT + " FROM return_items WHERE return_id = %s ORDER BY id" + suffix,
                                 (header["id"],)))
    return invoice, lines, payments, headers, history


def find_return_id(conn, number):
    row = fetch_one(conn, "SELECT id FROM `returns` WHERE return_number = %s", (number,))
    return row["id"] if row is not None else None


def _insert(conn, table, columns, row):
    _tx(conn)
    result = execute_query(conn, f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(['%s']*len(columns))})",
                           tuple(row[c] for c in columns))
    if result.rowcount != 1 or not result.lastrowid:
        raise RuntimeError("Return insert did not generate an ID")
    return result.lastrowid


def insert_return(conn, row):
    return _insert(conn, "`returns`", RETURN_COLUMNS, row)


def insert_item(conn, row):
    return _insert(conn, "return_items", LINE_COLUMNS, row)


def restore_stock(conn, product_id, before, after):
    _tx(conn)
    # Historical stock restoration also permits an inactive product; status
    # remains unchanged. The current product stock was locked and reconciled.
    updated = execute_query(conn, "UPDATE products SET stock_qty = %s WHERE id = %s AND stock_qty = %s",
                            (after, product_id, before))
    if updated.rowcount != 1:
        raise RuntimeError("Stock changed unexpectedly during return")


def update_invoice_status(conn, invoice_id, before, after):
    _tx(conn)
    updated = execute_query(conn, "UPDATE invoices SET status = %s WHERE id = %s AND status = %s",
                            (after, invoice_id, before))
    # Multiple partial returns can keep the same status; no UPDATE needed.
    if updated.rowcount != 1:
        raise RuntimeError("Invoice status changed unexpectedly")


def read_return(conn, return_id):
    row = fetch_one(conn, "SELECT " + HEADER_SELECT + " FROM `returns` WHERE id = %s", (return_id,))
    if row is None:
        return None
    lines = fetch_all(conn, "SELECT " + LINE_SELECT + " FROM return_items WHERE return_id = %s ORDER BY id", (return_id,))
    return ReturnDetail(**row, items=lines)


def list_returns(conn, params):
    where, values = [], []
    for field in ("invoice_id", "return_type"):
        value = getattr(params, field)
        if value is not None:
            where.append(field+" = %s")
            values.append(value)
    clause = " WHERE " + " AND ".join(where) if where else ""
    total = fetch_one(conn, "SELECT COUNT(*) AS total FROM `returns`"+clause, tuple(values))["total"]
    rows = fetch_all(conn, "SELECT "+HEADER_SELECT+" FROM `returns`"+clause+" ORDER BY id DESC LIMIT %s OFFSET %s",
                     (*values, params.page_size, (params.page-1)*params.page_size))
    return ReturnList(total=total, page=params.page, page_size=params.page_size,
                      total_pages=(total+params.page_size-1)//params.page_size,
                      returns=[ReturnRecord.model_validate(r) for r in rows])
