import React, { useState } from "react";
import { Package, AlertTriangle, Wallet, Plus } from "lucide-react";
import { api, errorMessage } from "../services/api";
import {
  PageHeader,
  Button,
  Refresh,
  Field,
  Modal,
  ErrorBox,
  Notice,
  Resource,
  useResource,
  Table,
  Pagination,
  Badge,
  Metric,
} from "../components/Common";
import { money, count, dateTime, titleCase } from "../utils/domain";
function Adjustment({ row, close, done }) {
  const [type, setType] = useState("purchase"),
    [qty, setQty] = useState(""),
    [unit, setUnit] = useState(""),
    [remarks, setRemarks] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const units = useResource("/products/" + row.product_id + "/units", {
    is_active: true,
  });
  async function submit(e) {
    e.preventDefault();
    setError("");
    const quantity = Number(qty);
    if (!Number.isSafeInteger(quantity) || quantity === 0) {
      setError("Enter a non-zero integer quantity.");
      return;
    }
    if (
      !window.confirm("Record this stock change for " + row.product_name + "?")
    )
      return;
    setBusy(true);
    try {
      await api.post("/inventory/movements", {
        product_id: row.product_id,
        movement_type: type,
        quantity_change: quantity,
        product_unit_id: type === "purchase" && unit ? Number(unit) : null,
        expected_stock: row.stock_qty,
        expected_last_movement_id: row.last_movement_id,
        remarks,
      });
      done();
    } catch (e) {
      setError(
        errorMessage(e) +
          " Refresh and verify the stock ledger before retrying an uncertain change.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={"Stock change · " + row.product_name}
      onClose={close}
      busy={busy}
    >
      <form className="modal-body" onSubmit={submit}>
        <ErrorBox>{error}</ErrorBox>
        <Notice>
          Current stock: {row.stock_qty} {row.base_unit}. The server checks this
          quantity and latest ledger ID before writing.
        </Notice>
        <Field label="Movement type">
          <select
            value={type}
            onChange={(e) => {
              setType(e.target.value);
              setUnit("");
            }}
          >
            <option value="purchase">Purchase / stock received</option>
            <option value="adjustment">Manual adjustment</option>
          </select>
        </Field>
        {type === "purchase" && (
          <Field label="Receiving unit">
            <select value={unit} onChange={(e) => setUnit(e.target.value)}>
              <option value="">{row.base_unit} (base)</option>
              {units.data?.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.unit_name} × {u.conversion_factor}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field
          label={
            type === "purchase"
              ? "Quantity received"
              : "Quantity change (positive or negative)"
          }
        >
          <input
            required
            type="number"
            step="1"
            min={type === "purchase" ? 1 : undefined}
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
        </Field>
        <Field label="Reason / remarks">
          <textarea
            required
            maxLength={255}
            value={remarks}
            onChange={(e) => setRemarks(e.target.value)}
          />
        </Field>
        <button className="btn primary" disabled={busy}>
          {busy ? "Recording…" : "Record stock movement"}
        </button>
      </form>
    </Modal>
  );
}
export default function Inventory() {
  const [tab, setTab] = useState("stock"),
    [page, setPage] = useState(1),
    [search, setSearch] = useState(""),
    [low, setLow] = useState(false),
    [active, setActive] = useState("true"),
    [type, setType] = useState(""),
    [mismatch, setMismatch] = useState(false),
    [version, setVersion] = useState(0),
    [selected, setSelected] = useState(null),
    [message, setMessage] = useState("");
  const summary = useResource("/inventory/summary", {}, version);
  const route =
    tab === "stock"
      ? "/inventory/products"
      : tab === "ledger"
        ? "/inventory/movements"
        : "/inventory/reconciliation";
  const params = {
    page,
    page_size: 20,
    ...(tab === "stock"
      ? {
          is_active: active === "true",
          ...(low ? { low_stock: true } : {}),
          ...(search.trim() ? { search: search.trim() } : {}),
        }
      : tab === "ledger"
        ? type
          ? { movement_type: type }
          : {}
        : { mismatches_only: mismatch }),
  };
  const state = useResource(route, params, version);
  const refresh = () => setVersion((v) => v + 1);
  return (
    <>
      <PageHeader
        title="Inventory"
        description="View stock balances, receive goods and reconcile movements."
      >
        <Refresh onClick={refresh} />
      </PageHeader>
      {message && <Notice>{message}</Notice>}
      <Resource state={summary}>
        {(s) => (
          <div className="metrics-grid three">
            <Metric
              label="Total stock"
              value={count(s.total_stock)}
              sub="Base units"
              icon={Package}
            />
            <Metric
              label="Inventory valuation"
              value={money(s.inventory_valuation)}
              icon={Wallet}
              tone="blue"
            />
            <Metric
              label="Low stock products"
              value={count(s.active_low_stock_products)}
              sub={s.active_out_of_stock_products + " out of stock"}
              icon={AlertTriangle}
              tone="amber"
            />
          </div>
        )}
      </Resource>
      <section className="panel">
        <div className="tabs">
          {[
            ["stock", "Stock levels"],
            ["ledger", "Movement ledger"],
            ["reconcile", "Reconciliation"],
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
        <div className="filters">
          {tab === "stock" ? (
            <>
              <input
                placeholder="Search stock"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
              />
              <select
                value={active}
                onChange={(e) => {
                  setActive(e.target.value);
                  setPage(1);
                }}
              >
                <option value="true">Active</option>
                <option value="false">Inactive</option>
              </select>
              <label className="check">
                <input
                  type="checkbox"
                  checked={low}
                  onChange={(e) => {
                    setLow(e.target.checked);
                    setPage(1);
                  }}
                />{" "}
                Low stock only
              </label>
            </>
          ) : tab === "ledger" ? (
            <select
              value={type}
              onChange={(e) => {
                setType(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All movement types</option>
              {[
                "opening",
                "purchase",
                "sale",
                "return",
                "cancellation",
                "adjustment",
              ].map((t) => (
                <option key={t} value={t}>
                  {titleCase(t)}
                </option>
              ))}
            </select>
          ) : (
            <label className="check">
              <input
                type="checkbox"
                checked={mismatch}
                onChange={(e) => {
                  setMismatch(e.target.checked);
                  setPage(1);
                }}
              />{" "}
              Mismatches only
            </label>
          )}
        </div>
        <Resource state={state}>
          {(d) => (
            <>
              {tab === "stock" ? (
                <Table
                  rowKey="product_id"
                  rows={d.products}
                  columns={[
                    {
                      label: "Product",
                      render: (r) => (
                        <div className="cell-main">
                          <strong>{r.product_name}</strong>
                          <small>{r.sku}</small>
                        </div>
                      ),
                    },
                    {
                      label: "Stock",
                      render: (r) => r.stock_qty + " " + r.base_unit,
                    },
                    { label: "Threshold", key: "low_stock_threshold" },
                    { label: "Value", render: (r) => money(r.stock_value) },
                    {
                      label: "Status",
                      render: (r) => (
                        <Badge tone={r.is_low_stock ? "amber" : "green"}>
                          {r.is_low_stock ? "Low stock" : "Normal"}
                        </Badge>
                      ),
                    },
                    {
                      label: "Actions",
                      render: (r) => (
                        <Button
                          variant="secondary"
                          disabled={!r.is_active}
                          onClick={() => setSelected(r)}
                        >
                          <Plus size={15} /> Stock change
                        </Button>
                      ),
                    },
                  ]}
                />
              ) : tab === "ledger" ? (
                <Table
                  rows={d.movements}
                  columns={[
                    {
                      label: "Date (IST)",
                      render: (r) => dateTime(r.created_at),
                    },
                    { label: "Product ID", key: "product_id" },
                    {
                      label: "Movement",
                      render: (r) => titleCase(r.movement_type),
                    },
                    {
                      label: "Change",
                      render: (r) => (
                        <strong
                          className={
                            r.quantity_change > 0 ? "positive" : "negative-text"
                          }
                        >
                          {r.quantity_change > 0 ? "+" : ""}
                          {r.quantity_change}
                        </strong>
                      ),
                    },
                    { label: "Before", key: "stock_before" },
                    { label: "After", key: "stock_after" },
                    { label: "Remarks", key: "remarks" },
                  ]}
                />
              ) : (
                <>
                  <Notice>{d.mismatched_products} mismatched products.</Notice>
                  <Table
                    rowKey="product_id"
                    rows={d.products}
                    columns={[
                      { label: "Product", key: "product_name" },
                      { label: "Stored stock", key: "stock_qty" },
                      { label: "Ledger stock", key: "ledger_quantity" },
                      { label: "Movement count", key: "movement_count" },
                      { label: "Broken chains", key: "broken_chain_count" },
                      {
                        label: "Status",
                        render: (r) => (
                          <Badge tone={r.in_sync ? "green" : "red"}>
                            {r.in_sync ? "In sync" : "Mismatch"}
                          </Badge>
                        ),
                      },
                    ]}
                  />
                </>
              )}
              <Pagination page={page} setPage={setPage} data={d} />
            </>
          )}
        </Resource>
      </section>
      {selected && (
        <Adjustment
          row={selected}
          close={() => {
            setSelected(null);
            refresh();
          }}
          done={() => {
            setSelected(null);
            setMessage("Stock movement recorded.");
            refresh();
          }}
        />
      )}
    </>
  );
}
