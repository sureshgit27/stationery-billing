"""Parameterized invoice SQL. Writes require an existing transaction."""
from app.database import execute_query, fetch_all, fetch_one
from app.billing_schemas import InvoiceDetail, PublicInvoice, InvoiceList

INVOICE_COLUMNS = (
    "invoice_number", "customer_id", "user_id", "customer_name", "customer_gstin",
    "customer_address", "place_of_supply", "subtotal", "item_discount_amount",
    "bill_discount_amount", "discount_amount", "taxable_amount", "cgst_amount",
    "sgst_amount", "igst_amount", "tax_amount", "round_off", "grand_total",
    "payment_mode", "amount_paid", "change_returned", "payment_status", "status",
)
ITEM_COLUMNS = (
    "invoice_id", "product_id", "product_unit_id", "product_name", "sku", "hsn_code",
    "unit_name", "quantity", "conversion_factor", "base_quantity", "unit_price", "cost_price",
    "subtotal", "item_discount", "bill_discount_share", "taxable_amount", "tax_rate",
    "cgst_amount", "sgst_amount", "igst_amount", "tax_amount", "total_price",
)
PAYMENT_COLUMNS = (
    "invoice_id", "payment_mode", "amount", "amount_tendered", "change_returned",
    "transaction_reference",
)
PUBLIC_ITEM_COLUMNS = tuple(c for c in ITEM_COLUMNS if c != "cost_price")


def _tx(conn):
    if not conn.in_transaction:
        raise RuntimeError("Billing writes require an active transaction")


def _insert(conn, table, columns, data):
    _tx(conn)
    result = execute_query(conn, f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
                           tuple(data[column] for column in columns))
    if result.rowcount != 1 or not result.lastrowid:
        raise RuntimeError("Billing insert failed to return an ID")
    return result.lastrowid


def insert_invoice(conn, row):
    return _insert(conn, "invoices", INVOICE_COLUMNS, row)


def insert_item(conn, row):
    return _insert(conn, "invoice_items", ITEM_COLUMNS, row)


def insert_payment(conn, row):
    return _insert(conn, "payments", PAYMENT_COLUMNS, row)


def deduct_stock(conn, product_id, before, quantity):
    _tx(conn)
    if quantity <= 0 or before < quantity:
        raise RuntimeError("Invalid stock deduction")
    result = execute_query(conn, "UPDATE products SET stock_qty = %s WHERE id = %s AND stock_qty = %s AND is_active = TRUE",
                           (before-quantity, product_id, before))
    if result.rowcount != 1:
        raise RuntimeError("Stock changed unexpectedly during checkout")


def find_invoice_id(conn, invoice_number):
    row = fetch_one(conn, "SELECT id FROM invoices WHERE invoice_number = %s", (invoice_number,))
    return row["id"] if row is not None else None


def read_invoice(conn, invoice_id):
    row = fetch_one(conn, "SELECT id, " + ", ".join(INVOICE_COLUMNS) + ", created_at FROM invoices WHERE id = %s", (invoice_id,))
    if row is None:
        return None
    items = fetch_all(conn, "SELECT id, " + ", ".join(PUBLIC_ITEM_COLUMNS) + " FROM invoice_items WHERE invoice_id = %s ORDER BY id",
                      (invoice_id,))
    payments = fetch_all(conn, "SELECT id, " + ", ".join(PAYMENT_COLUMNS) + ", created_at FROM payments WHERE invoice_id = %s ORDER BY id",
                         (invoice_id,))
    return InvoiceDetail(**row, items=items, payments=payments)


def list_invoices(conn, params):
    clauses, values = [], []
    for field in ("customer_id", "status", "payment_status"):
        value = getattr(params, field)
        if value is not None:
            clauses.append(field + " = %s")
            values.append(value)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = fetch_one(conn, "SELECT COUNT(*) AS total FROM invoices" + where, tuple(values))["total"]
    rows = fetch_all(conn, "SELECT id, " + ", ".join(INVOICE_COLUMNS) + ", created_at FROM invoices" + where +
                     " ORDER BY id DESC LIMIT %s OFFSET %s",
                     (*values, params.page_size, (params.page-1)*params.page_size))
    return InvoiceList(total=total, page=params.page, page_size=params.page_size,
                       total_pages=(total+params.page_size-1)//params.page_size,
                       invoices=[PublicInvoice.model_validate(r) for r in rows])


def search_catalog(conn, query, limit):
    # Exact SKU/barcode and substring name/brand matches. Keep both matches
    # when the base and bulk namespaces collide; never auto-select one.
    pattern = "%" + query.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    sql = """
    SELECT product_id, product_unit_id, product_name, brand, sku, barcode,
           unit_name, conversion_factor, selling_price, tax_rate, available_quantity
    FROM (
        SELECT p.id AS product_id, NULL AS product_unit_id, p.name AS product_name,
               p.brand, p.sku, p.barcode, p.unit AS unit_name, 1 AS conversion_factor,
               p.selling_price, p.tax_rate, p.stock_qty AS available_quantity
        FROM products p WHERE p.is_active = TRUE
        UNION ALL
        SELECT p.id, u.id, p.name, p.brand, u.sku, u.barcode, u.unit_name,
               u.conversion_factor, u.selling_price, p.tax_rate,
               p.stock_qty DIV u.conversion_factor
        FROM products p JOIN product_units u ON u.product_id = p.id
        WHERE p.is_active = TRUE AND u.is_active = TRUE
    ) AS catalog
    WHERE sku = %s OR barcode = %s OR product_name LIKE %s ESCAPE '!'
       OR brand LIKE %s ESCAPE '!' OR sku LIKE %s ESCAPE '!'
    ORDER BY CASE WHEN sku = %s OR barcode = %s THEN 0 ELSE 1 END,
             product_name, product_id, product_unit_id
    LIMIT %s
    """
    return fetch_all(conn, sql, (query, query, pattern, pattern, pattern, query, query, limit))
