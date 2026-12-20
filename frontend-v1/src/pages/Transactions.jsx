import React, { useState, useMemo, useEffect } from "react";
import { Printer, Undo2, Search, Eye, CheckCircle2 } from "lucide-react";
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
  Empty,
} from "../components/Common";
import { money, dateTime, titleCase, buildReturnCart } from "../utils/domain";
import { useCommit, PendingNotice } from "../components/Commit";
export function InvoiceView({ invoice, close, goReturn }) {
  return (
    <Modal title="Invoice detail" onClose={close} wide>
      <div className="modal-body receipt" id="receipt-print">
        <div className="receipt-head">
          <div>
            <h2>Stationery Billing</h2>
            <p>Sales receipt</p>
          </div>
          <div>
            <b>{invoice.invoice_number}</b>
            <p>{dateTime(invoice.created_at)}</p>
          </div>
        </div>
        <div className="receipt-info">
          <div>
            <span>Customer</span>
            <strong>{invoice.customer_name}</strong>
            {invoice.customer_address && <p>{invoice.customer_address}</p>}
            {invoice.customer_gstin && <p>GSTIN: {invoice.customer_gstin}</p>}
          </div>
          <div>
            <span>Invoice status</span>
            <Badge tone={invoice.status === "completed" ? "green" : "amber"}>
              {titleCase(invoice.status)}
            </Badge>
            <small>{titleCase(invoice.payment_status)}</small>
          </div>
        </div>
        <Table
          rows={invoice.items}
          columns={[
            {
              label: "Item",
              render: (r) => (
                <div className="cell-main">
                  <strong>{r.product_name}</strong>
                  <small>
                    {r.sku} · HSN {r.hsn_code || "—"}
                  </small>
                </div>
              ),
            },
            { label: "Qty", render: (r) => r.quantity + " " + r.unit_name },
            { label: "Unit price", render: (r) => money(r.unit_price) },
            { label: "GST", render: (r) => money(r.tax_amount) },
            { label: "Total", render: (r) => money(r.total_price) },
          ]}
        />
        <div className="bill-totals invoice-totals">
          {[
            ["Subtotal", "subtotal"],
            ["Discount", "discount_amount"],
            ["Taxable amount", "taxable_amount"],
            ["CGST", "cgst_amount"],
            ["SGST", "sgst_amount"],
            ["IGST", "igst_amount"],
            ["Round off", "round_off"],
            ["Paid", "amount_paid"],
            ["Change returned", "change_returned"],
          ].map(([label, key]) => (
            <div key={key}>
              <span>{label}</span>
              <b>{money(invoice[key])}</b>
            </div>
          ))}
          <div className="bill-total">
            <span>Invoice total</span>
            <b>{money(invoice.grand_total)}</b>
          </div>
        </div>
        <h3>Payment records</h3>
        <Table
          rows={invoice.payments}
          columns={[
            { label: "Mode", render: (r) => titleCase(r.payment_mode) },
            { label: "Applied", render: (r) => money(r.amount) },
            { label: "Reference", key: "transaction_reference" },
          ]}
          empty="No applied payments."
        />
        <p className="muted">
          Operational sales receipt; statutory invoice format and shop
          registration details require final configuration.
        </p>
        <div className="modal-actions no-print">
          {goReturn && (
            <Button variant="secondary" onClick={() => goReturn(invoice.id)}>
              <Undo2 size={16} /> Return / cancel
            </Button>
          )}
          <Button onClick={() => window.print()}>
            <Printer size={17} /> Print receipt
          </Button>
        </div>
      </div>
    </Modal>
  );
}
export function Invoices({ admin, goReturn }) {
  const [page, setPage] = useState(1),
    [status, setStatus] = useState(""),
    [payment, setPayment] = useState(""),
    [version, setVersion] = useState(0),
    [selected, setSelected] = useState(null);
  const state = useResource(
    "/billing/invoices",
    {
      page,
      page_size: 20,
      ...(status ? { status } : {}),
      ...(payment ? { payment_status: payment } : {}),
    },
    version,
  );
  const detail = useResource(selected ? "/billing/invoices/" + selected : null);
  return (
    <>
      <PageHeader
        title="Invoices"
        description="Review completed sales and historical payment details."
      >
        <Refresh onClick={() => setVersion((v) => v + 1)} />
      </PageHeader>
      <section className="panel">
        <div className="filters">
          <Field label="Invoice status">
            <select
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All statuses</option>
              {["completed", "partially_returned", "returned", "cancelled"].map(
                (x) => (
                  <option key={x} value={x}>
                    {titleCase(x)}
                  </option>
                ),
              )}
            </select>
          </Field>
          <Field label="Payment status">
            <select
              value={payment}
              onChange={(e) => {
                setPayment(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All payments</option>
              {["paid", "partial", "unpaid"].map((x) => (
                <option key={x} value={x}>
                  {titleCase(x)}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Resource state={state}>
          {(d) => (
            <>
              <Table
                rows={d.invoices}
                columns={[
                  {
                    label: "Invoice",
                    render: (r) => (
                      <div className="cell-main">
                        <strong>{r.invoice_number}</strong>
                        <small>{dateTime(r.created_at)}</small>
                      </div>
                    ),
                  },
                  { label: "Customer", key: "customer_name" },
                  { label: "Total", render: (r) => money(r.grand_total) },
                  { label: "Paid", render: (r) => money(r.amount_paid) },
                  {
                    label: "Payment",
                    render: (r) => (
                      <Badge
                        tone={r.payment_status === "paid" ? "green" : "amber"}
                      >
                        {titleCase(r.payment_status)}
                      </Badge>
                    ),
                  },
                  {
                    label: "Status",
                    render: (r) => <Badge>{titleCase(r.status)}</Badge>,
                  },
                  {
                    label: "Actions",
                    render: (r) => (
                      <Button
                        variant="secondary"
                        onClick={() => setSelected(r.id)}
                      >
                        <Eye size={16} /> View
                      </Button>
                    ),
                  },
                ]}
              />
              <Pagination data={d} page={page} setPage={setPage} />
            </>
          )}
        </Resource>
      </section>
      {selected &&
        (detail.data ? (
          <InvoiceView
            invoice={detail.data}
            close={() => setSelected(null)}
            goReturn={admin ? goReturn : undefined}
          />
        ) : (
          <Modal title="Invoice detail" onClose={() => setSelected(null)}>
            <div className="modal-body">
              <Resource state={detail}>{() => null}</Resource>
            </div>
          </Modal>
        ))}
    </>
  );
}
function ReturnDetail({ detail, close }) {
  return (
    <Modal wide title={"Return · " + detail.return_number} onClose={close}>
      <div className="modal-body">
        <Notice>
          Recorded refund: {money(detail.refund_amount)} ·{" "}
          {titleCase(detail.return_type)}
        </Notice>
        <p>
          Invoice ID: {detail.invoice_id} · {dateTime(detail.created_at)}
        </p>
        <p>Reason: {detail.reason}</p>
        <Table
          rows={detail.items}
          columns={[
            { label: "Invoice item", key: "invoice_item_id" },
            { label: "Returned", key: "quantity" },
            { label: "Base quantity", key: "base_quantity" },
            { label: "Restocked", key: "restock_quantity" },
            { label: "Refund", render: (r) => money(r.refund_amount) },
          ]}
        />
        <p className="muted">
          Recorded refund does not confirm external payout.
        </p>
      </div>
    </Modal>
  );
}
export function Returns({ user, initialInvoiceId }) {
  const [tab, setTab] = useState(initialInvoiceId ? "create" : "history"),
    [invoiceId, setInvoiceId] = useState(initialInvoiceId || ""),
    [lines, setLines] = useState({}),
    [operation, setOperation] = useState("return"),
    [reason, setReason] = useState(""),
    [quote, setQuote] = useState(null),
    [quoteKey, setQuoteKey] = useState(""),
    [busyQuote, setBusyQuote] = useState(false),
    [error, setError] = useState(""),
    [version, setVersion] = useState(0),
    [page, setPage] = useState(1),
    [invoiceSearch, setInvoiceSearch] = useState(""),
    [detail, setDetail] = useState(null);
  const history = useResource("/returns", { page, page_size: 20 }, version),
    invoices = useResource(
      tab === "create" ? "/billing/invoices" : null,
      { page: 1, page_size: 100 },
      version,
    ),
    available = useResource(
      tab === "create" && invoiceId
        ? "/returns/invoices/" + invoiceId + "/availability"
        : null,
      {},
      version,
    ),
    saved = useResource(
      detail && !detail.items ? "/returns/" + detail.id : null,
    );
  const commit = useCommit(
    user,
    "return",
    "/returns",
    "/returns/by-request",
    "request_id",
    (data) => {
      setDetail(data);
      setQuote(null);
      setLines({});
      setReason("");
      setVersion((v) => v + 1);
      setTab("history");
    },
  );
  const locked = commit.pending || commit.busy || busyQuote;
  useEffect(() => {
    setLines({});
    setQuote(null);
    setOperation("return");
    setError("");
  }, [invoiceId]);
  const formKey = JSON.stringify({ invoiceId, operation, lines });
  const validQuote = quoteKey === formKey ? quote : null;
  function selectLine(line, field, value) {
    setLines((prev) => {
      const old = prev[line.invoice_item_id] || {
        quantity: 0,
        restock_quantity: 0,
      };
      let next = { ...old, [field]: value };
      if (field === "quantity")
        next.restock_quantity = Number(value) * line.conversion_factor;
      return { ...prev, [line.invoice_item_id]: next };
    });
  }
  async function getQuote() {
    setError("");
    setQuote(null);
    setBusyQuote(true);
    try {
      const cart = buildReturnCart(
        Number(invoiceId),
        operation,
        lines,
        available.data.items,
      );
      const result = await api.post("/returns/quote", cart);
      setQuote(result);
      setQuoteKey(formKey);
    } catch (e) {
      setError(e.response ? errorMessage(e) : e.message || "Quote failed.");
    } finally {
      setBusyQuote(false);
    }
  }
  function save(e) {
    e.preventDefault();
    setError("");
    try {
      if (!validQuote)
        throw Error("Generate a current refund quote before saving.");
      if (!reason.trim()) throw Error("Enter a return reason.");
      if (
        !window.confirm(
          "Record this " +
            operation +
            " and refund of " +
            money(validQuote.refund_amount) +
            "?",
        )
      )
        return;
      commit.commit({
        cart: buildReturnCart(
          Number(invoiceId),
          operation,
          lines,
          available.data.items,
        ),
        quote_digest: validQuote.quote_digest,
        reason: reason.trim(),
      });
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <>
      <PageHeader
        title="Returns & cancellation"
        description="Quote and record refunds against historical invoice items."
      >
        <Refresh onClick={() => setVersion((v) => v + 1)} />
        <Button disabled={!!commit.pending} onClick={() => setTab("create")}>
          <Undo2 size={17} /> New return
        </Button>
      </PageHeader>
      <PendingNotice operation={commit} />
      <section className="panel">
        <div className="tabs">
          <button
            className={tab === "history" ? "active" : ""}
            onClick={() => setTab("history")}
          >
            Return history
          </button>
          <button
            disabled={!!commit.pending}
            className={tab === "create" ? "active" : ""}
            onClick={() => setTab("create")}
          >
            Create return
          </button>
        </div>
        {tab === "history" ? (
          <Resource state={history}>
            {(d) => (
              <>
                <Table
                  rows={d.returns}
                  columns={[
                    { label: "Return number", key: "return_number" },
                    { label: "Invoice ID", key: "invoice_id" },
                    { label: "Type", render: (r) => titleCase(r.return_type) },
                    { label: "Refund", render: (r) => money(r.refund_amount) },
                    { label: "Date", render: (r) => dateTime(r.created_at) },
                    {
                      label: "Actions",
                      render: (r) => (
                        <Button
                          variant="secondary"
                          onClick={() => setDetail(r)}
                        >
                          <Eye size={16} /> View
                        </Button>
                      ),
                    },
                  ]}
                />
                <Pagination data={d} page={page} setPage={setPage} />
              </>
            )}
          </Resource>
        ) : (
          <form className="inline-form" onSubmit={save}>
            <ErrorBox>{error}</ErrorBox>
            <div className="form-grid two">
              <Field label="Invoice ID">
                <input
                  required
                  type="number"
                  min="1"
                  step="1"
                  value={invoiceId}
                  disabled={locked}
                  onChange={(e) => setInvoiceId(e.target.value)}
                />
              </Field>
              <Field label="Recent invoice (optional)">
                <select
                  value={invoiceId}
                  disabled={locked}
                  onChange={(e) => setInvoiceId(e.target.value)}
                >
                  <option value="">Select invoice</option>
                  {invoiceId &&
                    !invoices.data?.invoices.some(
                      (x) => String(x.id) === String(invoiceId),
                    ) && <option value={invoiceId}>Invoice {invoiceId}</option>}
                  {invoices.data?.invoices.map((x) => (
                    <option value={x.id} key={x.id}>
                      {x.invoice_number} · {money(x.grand_total)}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Resource state={available}>
              {(a) => (
                <>
                  <Notice>
                    {a.invoice_number} · {titleCase(a.invoice_status)} ·
                    Remaining refundable: {money(a.refundable_remaining)}
                  </Notice>
                  {!a.refund_supported ? (
                    <ErrorBox>
                      Refunds require a fully paid invoice under the current
                      backend rules.
                    </ErrorBox>
                  ) : (
                    <>
                      <Field label="Operation">
                        <select
                          disabled={locked}
                          value={operation}
                          onChange={(e) => setOperation(e.target.value)}
                        >
                          <option value="return">Item return</option>
                          <option
                            disabled={!a.cancellation_allowed}
                            value="cancellation"
                          >
                            Full cancellation
                          </option>
                        </select>
                      </Field>
                      {operation === "return" ? (
                        <Table
                          rowKey="invoice_item_id"
                          rows={a.items}
                          columns={[
                            {
                              label: "Item",
                              render: (r) =>
                                r.product_name + " · " + r.unit_name,
                            },
                            { label: "Remaining", key: "quantity_remaining" },
                            {
                              label: "Return quantity",
                              render: (r) => (
                                <input
                                  aria-label={
                                    "Return quantity " + r.product_name
                                  }
                                  disabled={
                                    locked || r.quantity_remaining === 0
                                  }
                                  type="number"
                                  min="0"
                                  max={r.quantity_remaining}
                                  step="1"
                                  value={
                                    lines[r.invoice_item_id]?.quantity ?? 0
                                  }
                                  onChange={(e) =>
                                    selectLine(r, "quantity", e.target.value)
                                  }
                                />
                              ),
                            },
                            {
                              label: "Restock base units",
                              render: (r) => (
                                <input
                                  aria-label={"Restock " + r.product_name}
                                  disabled={
                                    locked || r.quantity_remaining === 0
                                  }
                                  type="number"
                                  min="0"
                                  max={
                                    Number(
                                      lines[r.invoice_item_id]?.quantity || 0,
                                    ) * r.conversion_factor
                                  }
                                  step="1"
                                  value={
                                    lines[r.invoice_item_id]
                                      ?.restock_quantity ?? 0
                                  }
                                  onChange={(e) =>
                                    selectLine(
                                      r,
                                      "restock_quantity",
                                      e.target.value,
                                    )
                                  }
                                />
                              ),
                            },
                          ]}
                        />
                      ) : (
                        <Notice>
                          Cancellation returns all items and restores all base
                          units. It is available only for eligible invoices.
                        </Notice>
                      )}
                      <Field label="Reason">
                        <textarea
                          disabled={locked}
                          required
                          maxLength={255}
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                        />
                      </Field>
                      <div className="actions">
                        <Button
                          variant="secondary"
                          disabled={locked}
                          onClick={getQuote}
                        >
                          Calculate refund
                        </Button>
                        {validQuote && (
                          <span className="refund-total">
                            Refund:{" "}
                            <strong>{money(validQuote.refund_amount)}</strong>
                          </span>
                        )}
                        <button
                          className="btn primary"
                          disabled={locked || !validQuote}
                        >
                          Record refund
                        </button>
                      </div>
                      {validQuote && (
                        <Notice>
                          Resulting status:{" "}
                          {titleCase(validQuote.resulting_invoice_status)}.
                          Confirm amount before recording; external payout is
                          separate.
                        </Notice>
                      )}
                    </>
                  )}
                </>
              )}
            </Resource>
          </form>
        )}
      </section>
      {detail &&
        (detail.items ? (
          <ReturnDetail detail={detail} close={() => setDetail(null)} />
        ) : saved.data ? (
          <ReturnDetail detail={saved.data} close={() => setDetail(null)} />
        ) : (
          <Modal title="Return detail" onClose={() => setDetail(null)}>
            <div className="modal-body">
              <Resource state={saved}>{() => null}</Resource>
            </div>
          </Modal>
        ))}
    </>
  );
}
