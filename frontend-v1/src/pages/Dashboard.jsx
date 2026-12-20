import React, { useState } from "react";
import {
  Wallet,
  ReceiptText,
  Package,
  AlertTriangle,
  TrendingUp,
  Users,
  ArrowRight,
} from "lucide-react";
import {
  PageHeader,
  Refresh,
  Resource,
  useResource,
  Metric,
  Table,
  Button,
  Field,
  Empty,
} from "../components/Common";
import { money, count, defaultPeriod } from "../utils/domain";
export function PeriodFilter({ period, setPeriod }) {
  const [draft, setDraft] = useState(period);
  return (
    <form
      className="date-filter"
      onSubmit={(e) => {
        e.preventDefault();
        setPeriod({ ...draft });
      }}
    >
      <Field label="From">
        <input
          type="date"
          required
          value={draft.date_from}
          onChange={(e) => setDraft({ ...draft, date_from: e.target.value })}
        />
      </Field>
      <Field label="To">
        <input
          type="date"
          required
          min={draft.date_from}
          value={draft.date_to}
          onChange={(e) => setDraft({ ...draft, date_to: e.target.value })}
        />
      </Field>
      <button className="btn secondary">Apply</button>
    </form>
  );
}
export function SalesChart({ rows }) {
  const max = Math.max(0, ...rows.map((r) => Math.abs(Number(r.net_billed))));
  if (max === 0) return <Empty text="No net sales activity in this period." />;
  const negative = rows.some((r) => Number(r.net_billed) < 0);
  return (
    <div className={"trend " + (negative ? "has-negative" : "")}>
      <div className="chart-axis">
        <span>{money(max)}</span>
        <span>₹0</span>
        {negative && <span>{money(-max)}</span>}
      </div>
      <div className="bars">
        {rows.map((r) => {
          const n = Number(r.net_billed);
          return (
            <div
              className="bar-slot"
              key={r.business_date}
              title={r.business_date + ": " + money(n)}
            >
              <div className="bar-top">
                <span
                  className="bar"
                  style={{
                    height: (n > 0 ? Math.max(2, (n / max) * 100) : 0) + "%",
                  }}
                />
              </div>
              <div className="bar-bottom">
                <span
                  className="bar negative"
                  style={{
                    height: (n < 0 ? (Math.abs(n) / max) * 100 : 0) + "%",
                  }}
                />
              </div>
              <small>{r.business_date.slice(5)}</small>
            </div>
          );
        })}
      </div>
    </div>
  );
}
export default function Dashboard({ navigate }) {
  const [period, setPeriod] = useState(defaultPeriod),
    [version, setVersion] = useState(0);
  const state = useResource("/reports/dashboard", period, version);
  return (
    <>
      <PageHeader
        title="Business overview"
        description="Track sales, stock and customer balances."
      >
        <Refresh onClick={() => setVersion((v) => v + 1)} />
        <Button onClick={() => navigate("pos")}>
          New sale <ArrowRight size={17} />
        </Button>
      </PageHeader>
      <div className="panel filter-panel">
        <PeriodFilter period={period} setPeriod={setPeriod} />
        <span className="muted">Indian business dates (IST)</span>
      </div>
      <Resource state={state}>
        {(d) => (
          <>
            <div className="metrics-grid">
              <Metric
                label="Net billed sales"
                value={money(d.sales.net_billed)}
                sub={count(d.sales.invoice_count) + " invoices issued"}
                icon={Wallet}
              />
              <Metric
                label="Recorded collections"
                value={money(d.sales.net_recorded_collections)}
                sub="After recorded refunds"
                icon={ReceiptText}
                tone="blue"
              />
              <Metric
                label="Inventory value"
                value={money(d.inventory.inventory_valuation)}
                sub={count(d.inventory.total_stock) + " base units in stock"}
                icon={Package}
                tone="purple"
              />
              <Metric
                label="Outstanding balance"
                value={money(d.receivables.total_outstanding)}
                sub={d.receivables.open_invoice_count + " open invoices"}
                icon={AlertTriangle}
                tone="amber"
              />
            </div>
            <div className="dash-grid">
              <section className="panel">
                <div className="panel-head">
                  <h2>Daily net sales</h2>
                  <span className="muted">After recorded refunds</span>
                </div>
                <SalesChart rows={d.daily_sales} />
              </section>
              <section className="panel">
                <div className="panel-head">
                  <h2>Shop snapshot</h2>
                  <Button variant="ghost" onClick={() => navigate("inventory")}>
                    Inventory <ArrowRight size={15} />
                  </Button>
                </div>
                <div className="snapshot">
                  <div>
                    <Package size={19} />
                    <span>Active products</span>
                    <b>{count(d.inventory.active_products)}</b>
                  </div>
                  <div>
                    <AlertTriangle size={19} />
                    <span>Low stock products</span>
                    <b>{count(d.inventory.active_low_stock_products)}</b>
                  </div>
                  <div>
                    <Users size={19} />
                    <span>Active customers</span>
                    <b>{count(d.active_customers)}</b>
                  </div>
                  <div>
                    <TrendingUp size={19} />
                    <span>Est. gross profit</span>
                    <b>{money(d.sales.estimated_gross_profit)}</b>
                  </div>
                </div>
              </section>
            </div>
            <section className="panel">
              <div className="panel-head">
                <h2>Top products</h2>
                <Button variant="ghost" onClick={() => navigate("reports")}>
                  View reports <ArrowRight size={15} />
                </Button>
              </div>
              <Table
                rowKey="product_id"
                rows={d.top_products}
                empty="No sales in this period."
                columns={[
                  { label: "Product", key: "product_name" },
                  { label: "SKU", key: "sku" },
                  {
                    label: "Net units",
                    render: (r) => count(r.net_sold_base_qty),
                  },
                  {
                    label: "Net taxable sales",
                    render: (r) => money(r.net_taxable_sales),
                  },
                  {
                    label: "Est. gross profit",
                    render: (r) => money(r.estimated_gross_profit),
                  },
                ]}
              />
            </section>
          </>
        )}
      </Resource>
    </>
  );
}
