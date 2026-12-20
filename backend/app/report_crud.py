"""Read-only aggregate SQL, with independent sale/return/payment event dates."""
from app.database import fetch_all,fetch_one
from app.report_schemas import ProductMetrics, ReceivableSummary, ReceivableReport

# Pool session timezone is UTC. Use fixed IST offset without MySQL timezone
# tables; range bounds are already converted to UTC in the service.
SALE_HEADERS = """
SELECT DATE(DATE_ADD(created_at, INTERVAL 330 MINUTE)) AS business_date,
       COUNT(*) AS invoice_count, SUM(subtotal) AS gross_subtotal,
       SUM(discount_amount) AS sale_discounts, SUM(taxable_amount) AS sale_taxable,
       SUM(tax_amount) AS sale_tax, SUM(round_off) AS sale_round_off,
       SUM(grand_total) AS gross_billed
FROM invoices WHERE created_at >= %s AND created_at < %s
GROUP BY business_date
"""
RETURN_HEADERS = """
SELECT DATE(DATE_ADD(created_at, INTERVAL 330 MINUTE)) AS business_date,
       COUNT(*) AS return_count, SUM(return_type = 'cancellation') AS cancellation_count,
       SUM(refund_amount) AS recorded_refunds
FROM `returns` WHERE created_at >= %s AND created_at < %s
GROUP BY business_date
"""
SALE_LINES = """
SELECT DATE(DATE_ADD(i.created_at, INTERVAL 330 MINUTE)) AS business_date,
       SUM(li.base_quantity) AS sold_base_qty,
       SUM(li.base_quantity * li.cost_price) AS sale_cost
FROM invoices i JOIN invoice_items li ON li.invoice_id=i.id
WHERE i.created_at >= %s AND i.created_at < %s
GROUP BY business_date
"""
RETURN_LINES = """
SELECT DATE(DATE_ADD(r.created_at, INTERVAL 330 MINUTE)) AS business_date,
       SUM(ri.base_quantity) AS returned_base_qty,
       SUM(ri.restock_quantity) AS restocked_base_qty,
       SUM(ri.taxable_amount) AS returned_taxable, SUM(ri.tax_amount) AS returned_tax,
       SUM(ri.restock_quantity * li.cost_price) AS restocked_cost
FROM `returns` r JOIN return_items ri ON ri.return_id=r.id
JOIN invoice_items li ON li.id=ri.invoice_item_id AND li.invoice_id=r.invoice_id
WHERE r.created_at >= %s AND r.created_at < %s
GROUP BY business_date
"""
PAYMENT_DAILY = """
SELECT DATE(DATE_ADD(created_at, INTERVAL 330 MINUTE)) AS business_date,
       SUM(amount) AS collected_payments
FROM payments WHERE created_at >= %s AND created_at < %s
GROUP BY business_date
"""


def daily_groups(conn,bounds):
    # No header/item/payment join multiplication: every source grouped separately.
    return [fetch_all(conn,query,bounds) for query in
            (SALE_HEADERS,RETURN_HEADERS,SALE_LINES,RETURN_LINES,PAYMENT_DAILY)]


def top_products(conn,bounds,sort,limit):
    # Only approved sort expression selected; all user values bound.
    order = {"net_revenue":"net_taxable_sales","net_quantity":"net_sold_base_qty"}[sort]
    sql = """
WITH sales AS (
    SELECT li.product_id, SUM(li.base_quantity) AS sold_base_qty,
           SUM(li.taxable_amount) AS sale_taxable,
           SUM(li.base_quantity*li.cost_price) AS sale_cost
    FROM invoice_items li JOIN invoices i ON i.id=li.invoice_id
    WHERE i.created_at >= %s AND i.created_at < %s
    GROUP BY li.product_id
), reversed_sales AS (
    SELECT li.product_id, SUM(ri.base_quantity) AS returned_base_qty,
           SUM(ri.restock_quantity) AS restocked_base_qty,
           SUM(ri.taxable_amount) AS returned_taxable,
           SUM(ri.restock_quantity*li.cost_price) AS restocked_cost
    FROM return_items ri JOIN `returns` r ON r.id=ri.return_id
    JOIN invoice_items li ON li.id=ri.invoice_item_id AND li.invoice_id=r.invoice_id
    WHERE r.created_at >= %s AND r.created_at < %s
    GROUP BY li.product_id
), ids AS (
    SELECT product_id FROM sales UNION SELECT product_id FROM reversed_sales
), amounts AS (
    SELECT p.id AS product_id, p.sku, p.name AS product_name,
           COALESCE(s.sold_base_qty,0) AS sold_base_qty,
           COALESCE(r.returned_base_qty,0) AS returned_base_qty,
           COALESCE(r.restocked_base_qty,0) AS restocked_base_qty,
           COALESCE(s.sale_taxable,0) AS sale_taxable,
           COALESCE(r.returned_taxable,0) AS returned_taxable,
           COALESCE(s.sale_cost,0) AS sale_cost, COALESCE(r.restocked_cost,0) AS restocked_cost
    FROM ids JOIN products p ON p.id=ids.product_id
    LEFT JOIN sales s ON s.product_id=p.id
    LEFT JOIN reversed_sales r ON r.product_id=p.id
)
SELECT amounts.*, sold_base_qty-returned_base_qty AS net_sold_base_qty,
       sale_taxable-returned_taxable AS net_taxable_sales,
       sale_taxable-returned_taxable-sale_cost+restocked_cost AS estimated_gross_profit
FROM amounts ORDER BY """+order+" DESC, product_id LIMIT %s"
    return [ProductMetrics.model_validate(row) for row in fetch_all(conn,sql,(*bounds,*bounds,limit))]


def payment_modes(conn,bounds):
    return fetch_all(conn,"""
       SELECT payment_mode, COUNT(*) AS payment_count, SUM(amount) AS applied_amount,
              SUM(CASE WHEN payment_mode='cash' THEN COALESCE(amount_tendered,amount) ELSE 0 END) AS cash_tendered,
              SUM(change_returned) AS change_returned
       FROM payments WHERE created_at >= %s AND created_at < %s GROUP BY payment_mode
    """,bounds)


def refunds(conn,bounds):
    return fetch_one(conn,"SELECT COALESCE(SUM(refund_amount),0) AS amount FROM `returns` WHERE created_at >= %s AND created_at < %s",bounds)["amount"]


# Under current module rules, outstanding invoices cannot have returns. The
# query reflects recorded balances, not an as-of ledger or bank reconciliation.
RECEIVABLE_WHERE=" WHERE status IN ('completed','partially_returned') AND grand_total > amount_paid"


def receivable_summary(conn):
    row=fetch_one(conn,"SELECT COUNT(*) AS open_invoice_count, COALESCE(SUM(grand_total-amount_paid),0) AS total_outstanding FROM invoices"+RECEIVABLE_WHERE)
    return ReceivableSummary.model_validate(row)


def receivables(conn,params):
    summary=receivable_summary(conn)
    rows=fetch_all(conn,"SELECT id AS invoice_id, invoice_number, customer_id, customer_name, grand_total, amount_paid, grand_total-amount_paid AS outstanding FROM invoices"+
                   RECEIVABLE_WHERE+" ORDER BY id DESC LIMIT %s OFFSET %s",(params.page_size,(params.page-1)*params.page_size))
    return ReceivableReport(**summary.model_dump(),page=params.page,page_size=params.page_size,
                            total_pages=(summary.open_invoice_count+params.page_size-1)//params.page_size,invoices=rows)


def active_customers(conn):
    return fetch_one(conn,"SELECT COUNT(*) AS total FROM customers WHERE is_active = TRUE")["total"]
