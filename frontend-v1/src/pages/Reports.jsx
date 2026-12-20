import React, { useState } from "react";
import { Wallet, ReceiptText, TrendingUp, Undo2 } from "lucide-react";
import {
  PageHeader,
  Refresh,
  Resource,
  useResource,
  Metric,
  Table,
  Pagination,
  Notice,
} from "../components/Common";
import { money, count, defaultPeriod, titleCase } from "../utils/domain";
import { PeriodFilter, SalesChart } from "./Dashboard";
export default function Reports() {
  const [period, setPeriod] = useState(defaultPeriod),
    [tab, setTab] = useState("sales"),
    [page, setPage] = useState(1),
    [sort, setSort] = useState("net_revenue"),
    [version, setVersion] = useState(0);
  const endpoints = {
    sales: "/reports/daily-sales",
    products: "/reports/top-products",
    payments: "/reports/payments",
    receivables: "/reports/receivables",
  };
  const state = useResource(
    endpoints[tab],
    tab === "receivables"
      ? { page, page_size: 20 }
      : tab === "products"
        ? { ...period, sort, limit: 50 }
        : period,
    version,
  );
  return (
    <>
      <PageHeader
        title="Reports"
        description="Analyze recorded sales, refunds, collections and balances."
      >
        <Refresh onClick={() => setVersion((v) => v + 1)} />
      </PageHeader>
      <section className="panel">
        <div className="tabs">
          {[
            ["sales", "Sales"],
            ["products", "Top products"],
            ["payments", "Payments"],
            ["receivables", "Receivables"],
          ].map(([id, label]) => (
            <button
              key={id}
              className={tab === id ? "active" : ""}
              onClick={() => {
                setTab(id);
                setPage(1);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        {tab !== "receivables" && (
          <div className="filters">
            <PeriodFilter period={period} setPeriod={setPeriod} />
            {tab === "products" && (
              <select value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="net_revenue">Net revenue</option>
                <option value="net_quantity">Net quantity</option>
              </select>
            )}
          </div>
        )}
        <Resource state={state}>
          {(d) =>
            tab === "sales" ? (
              <div className="report-inner">
                <div className="metrics-grid">
                  <Metric
                    label="Net billed"
                    value={money(d.totals.net_billed)}
                    icon={Wallet}
                  />
                  <Metric
                    label="Recorded refunds"
                    value={money(d.totals.recorded_refunds)}
                    icon={Undo2}
                    tone="amber"
                  />
                  <Metric
                    label="Net GST"
                    value={money(d.totals.net_tax)}
                    icon={ReceiptText}
                    tone="blue"
                  />
                  <Metric
                    label="Est. gross profit"
                    value={money(d.totals.estimated_gross_profit)}
                    icon={TrendingUp}
                    tone="purple"
                  />
                </div>
                <SalesChart rows={d.days} />
                <Table
                  rowKey="business_date"
                  rows={d.days}
                  columns={[
                    { label: "IST date", key: "business_date" },
                    { label: "Invoices", key: "invoice_count" },
                    {
                      label: "Gross billed",
                      render: (r) => money(r.gross_billed),
                    },
                    {
                      label: "Refunds",
                      render: (r) => money(r.recorded_refunds),
                    },
                    { label: "Net billed", render: (r) => money(r.net_billed) },
                    { label: "Net GST", render: (r) => money(r.net_tax) },
                    {
                      label: "Est. profit",
                      render: (r) => money(r.estimated_gross_profit),
                    },
                  ]}
                />
                <p className="muted">
                  Sales and returns are grouped by their own event dates. Gross
                  profit is estimated from historical cost, not net accounting
                  profit.
                </p>
              </div>
            ) : tab === "products" ? (
              <Table
                rowKey="product_id"
                rows={d.products}
                columns={[
                  { label: "Product", key: "product_name" },
                  { label: "SKU", key: "sku" },
                  { label: "Sold", key: "sold_base_qty" },
                  { label: "Returned", key: "returned_base_qty" },
                  { label: "Net units", key: "net_sold_base_qty" },
                  {
                    label: "Taxable sales",
                    render: (r) => money(r.net_taxable_sales),
                  },
                  {
                    label: "Est. profit",
                    render: (r) => money(r.estimated_gross_profit),
                  },
                ]}
              />
            ) : tab === "payments" ? (
              <div className="report-inner">
                <div className="metrics-grid three">
                  <Metric
                    label="Applied payments"
                    value={money(d.total_applied)}
                  />
                  <Metric
                    label="Recorded refunds"
                    value={money(d.recorded_refunds)}
                  />
                  <Metric
                    label="Net recorded collections"
                    value={money(d.net_recorded_collections)}
                  />
                </div>
                <Table
                  rowKey="payment_mode"
                  rows={d.modes}
                  columns={[
                    {
                      label: "Payment mode",
                      render: (r) => titleCase(r.payment_mode),
                    },
                    { label: "Count", key: "payment_count" },
                    {
                      label: "Applied amount",
                      render: (r) => money(r.applied_amount),
                    },
                    {
                      label: "Cash tendered",
                      render: (r) => money(r.cash_tendered),
                    },
                    {
                      label: "Change returned",
                      render: (r) => money(r.change_returned),
                    },
                  ]}
                />
                <p className="muted">
                  Refunds are recorded separately; no tender-mode or bank payout
                  confirmation is provided.
                </p>
              </div>
            ) : (
              <div className="report-inner">
                <Notice>
                  Current outstanding: {money(d.total_outstanding)} across{" "}
                  {d.open_invoice_count} invoices. This is not an as-of balance.
                </Notice>
                <Table
                  rowKey="invoice_id"
                  rows={d.invoices}
                  columns={[
                    { label: "Invoice", key: "invoice_number" },
                    { label: "Customer", key: "customer_name" },
                    { label: "Total", render: (r) => money(r.grand_total) },
                    { label: "Paid", render: (r) => money(r.amount_paid) },
                    {
                      label: "Outstanding",
                      render: (r) => money(r.outstanding),
                    },
                  ]}
                />
                <Pagination data={d} page={page} setPage={setPage} />
              </div>
            )
          }
        </Resource>
      </section>
    </>
  );
}
