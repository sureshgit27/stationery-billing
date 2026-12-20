import React, { useEffect, useState, useMemo, useRef } from "react";
import {
  Search,
  Plus,
  Minus,
  Trash2,
  ShoppingCart,
  ScanBarcode,
  Printer,
  CheckCircle2,
} from "lucide-react";
import {
  PageHeader,
  Button,
  Field,
  ErrorBox,
  Resource,
  useResource,
  Empty,
  Notice,
  Modal,
  Table,
  Badge,
} from "../components/Common";
import {
  money,
  lineKey,
  addLine,
  buildCart,
  makePayments,
  dateTime,
  titleCase,
} from "../utils/domain";
import { api, errorMessage } from "../services/api";
import { useCommit, PendingNotice } from "../components/Commit";
import { InvoiceView } from "./Transactions";
const emptyTender = (method = "cash") => ({
  payment_mode: method,
  amount: "",
  amount_tendered: "",
  transaction_reference: "",
});
export default function POS({ user }) {
  const [search, setSearch] = useState(""),
    [query, setQuery] = useState(""),
    [customerSearch, setCustomerSearch] = useState(""),
    [customer, setCustomer] = useState(null),
    [lines, setLines] = useState([]),
    [place, setPlace] = useState(""),
    [billDiscount, setBillDiscount] = useState({ kind: "fixed", value: "0" }),
    [round, setRound] = useState(false),
    [quoteState, setQuoteState] = useState({
      key: "",
      quote: null,
      error: "",
      loading: false,
    }),
    [payments, setPayments] = useState([emptyTender()]),
    [allowCredit, setAllowCredit] = useState(false),
    [invoice, setInvoice] = useState(null),
    [localError, setLocalError] = useState(""),
    [version, setVersion] = useState(0);
  const searchRef = useRef(null);
  const config = useResource("/billing/config"),
    catalog = useResource(
      query ? "/billing/catalog" : null,
      { query, limit: 30 },
      version,
    );
  const customerList = useResource("/customers", {
    page: 1,
    page_size: 20,
    ...(customerSearch.trim() ? { search: customerSearch.trim() } : {}),
    is_active: true,
  });
  const customerId = customer?.id ?? null;
  const cart = useMemo(
      () => buildCart(lines, customerId, place, billDiscount, round),
      [lines, customerId, place, billDiscount, round],
    ),
    key = JSON.stringify(cart);
  const quote = quoteState.key === key ? quoteState.quote : null;
  const operation = useCommit(
    user,
    "checkout",
    "/billing/checkout",
    "/billing/invoices/by-checkout",
    "checkout_id",
    (data) => {
      setInvoice(data);
      setLines([]);
      setPayments([emptyTender()]);
      setBillDiscount({ kind: "fixed", value: "0" });
      setAllowCredit(false);
      setCustomer(null);
      setPlace("");
      setRound(false);
      setVersion((x) => x + 1);
    },
  );
  const locked = operation.busy || !!operation.pending;
  useEffect(() => {
    const t = setTimeout(() => setQuery(search.trim()), 180);
    return () => clearTimeout(t);
  }, [search]);
  useEffect(() => {
    if (!lines.length) {
      setQuoteState({ key, quote: null, error: "", loading: false });
      return;
    }
    let active = true;
    const controller = new AbortController();
    setQuoteState({ key, quote: null, error: "", loading: true });
    const timer = setTimeout(
      () =>
        api
          .post("/billing/quote", JSON.parse(key), {
            signal: controller.signal,
          })
          .then((q) => {
            if (active)
              setQuoteState({ key, quote: q, error: "", loading: false });
          })
          .catch((e) => {
            if (active)
              setQuoteState({
                key,
                quote: null,
                error: errorMessage(e),
                loading: false,
              });
          }),
      220,
    );
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [key, version, lines.length]);
  function add(match) {
    try {
      setLines(addLine(lines, match));
      setLocalError("");
    } catch (e) {
      setLocalError(e.message);
    }
  }
  function update(index, patch) {
    setLines((prev) =>
      prev.map((l, i) => (i === index ? { ...l, ...patch } : l)),
    );
  }
  function payPatch(i, patch) {
    setPayments((prev) =>
      prev.map((p, j) => (j === i ? { ...p, ...patch } : p)),
    );
  }
  function checkout(e) {
    e.preventDefault();
    setLocalError("");
    try {
      if (!quote || quoteState.key !== key)
        throw Error("Wait for a current server quote.");
      const tenders = makePayments(
        payments,
        quote.grand_total,
        allowCredit,
        customerId,
      );
      if (
        !window.confirm(
          "Complete this sale for " + money(quote.grand_total) + "?",
        )
      )
        return;
      operation.commit({
        cart,
        quote_digest: quote.quote_digest,
        payments: tenders.payments,
        allow_credit: allowCredit && !!customerId,
      });
    } catch (e) {
      setLocalError(e.message);
    }
  }
  const displayedQuote =
    quote && Object.fromEntries(quote.items.map((x) => [lineKey(x), x]));
  return (
    <>
      <PageHeader
        title="Point of sale"
        description="Search, scan, quote and complete a sale."
      >
        <Button
          variant="secondary"
          disabled={locked}
          onClick={() => {
            if (
              !lines.length ||
              window.confirm("Clear this unsubmitted cart?")
            ) {
              setLines([]);
              setPayments([emptyTender()]);
              setLocalError("");
            }
          }}
        >
          Clear cart
        </Button>
      </PageHeader>
      <PendingNotice operation={operation} />
      <ErrorBox>{localError}</ErrorBox>
      <ErrorBox>{config.error}</ErrorBox>
      <div className="pos-layout">
        <section className="panel pos-items">
          <div className="panel-head">
            <h2>Bill items</h2>
            <Badge tone="green">
              {lines.length} {lines.length === 1 ? "line" : "lines"}
            </Badge>
          </div>
          <div className="pos-search">
            <div className="searchbox">
              <Search size={20} />
              <input
                ref={searchRef}
                autoFocus
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                disabled={locked}
                placeholder="Search name, SKU or barcode"
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    catalog.data?.length === 1 &&
                    query === search.trim()
                  ) {
                    e.preventDefault();
                    add(catalog.data[0]);
                    setSearch("");
                  }
                }}
              />
              <ScanBarcode size={20} />
            </div>
            {query && (
              <Resource state={catalog}>
                {(rows) =>
                  rows.length ? (
                    <div className="catalog-results">
                      {rows.map((r) => (
                        <button
                          className="catalog-row"
                          disabled={locked || r.available_quantity < 1}
                          key={lineKey(r)}
                          onClick={() => add(r)}
                        >
                          <span className="catalog-symbol">
                            <ShoppingCart size={18} />
                          </span>
                          <span className="catalog-name">
                            <strong>{r.product_name}</strong>
                            <small>
                              {r.sku} · {r.unit_name}{" "}
                              {r.conversion_factor > 1
                                ? "× " + r.conversion_factor
                                : ""}{" "}
                              · {r.available_quantity} available
                            </small>
                          </span>
                          <strong>{money(r.selling_price)}</strong>
                          <Plus size={18} />
                        </button>
                      ))}
                    </div>
                  ) : (
                    <Empty text="No matching products or bulk units." />
                  )
                }
              </Resource>
            )}
          </div>
          <div className="cart-lines">
            {lines.length ? (
              lines.map((r, i) => (
                <div className="cart-line" key={lineKey(r)}>
                  <div className="line-top">
                    <div>
                      <strong>{r.product_name}</strong>
                      <small>
                        {r.sku} · {r.unit_name} · {money(r.selling_price)}
                      </small>
                    </div>
                    <b>
                      {displayedQuote?.[lineKey(r)]
                        ? money(displayedQuote[lineKey(r)].total_price)
                        : "—"}
                    </b>
                    <Button
                      variant="ghost"
                      aria-label="Remove line"
                      disabled={locked}
                      onClick={() => setLines(lines.filter((_, n) => n !== i))}
                    >
                      <Trash2 size={18} />
                    </Button>
                  </div>
                  <div className="line-controls">
                    <div className="quantity-step">
                      <button
                        type="button"
                        disabled={locked || Number(r.quantity) <= 1}
                        onClick={() =>
                          update(i, { quantity: Number(r.quantity) - 1 })
                        }
                      >
                        <Minus size={15} />
                      </button>
                      <input
                        aria-label="Quantity"
                        type="number"
                        min="1"
                        step="1"
                        disabled={locked}
                        value={r.quantity}
                        onChange={(e) =>
                          update(i, { quantity: e.target.value })
                        }
                      />
                      <button
                        type="button"
                        disabled={locked}
                        onClick={() =>
                          update(i, { quantity: Number(r.quantity) + 1 })
                        }
                      >
                        <Plus size={15} />
                      </button>
                    </div>
                    <label className="inline-label">
                      Discount
                      <select
                        disabled={locked}
                        value={r.discount.kind}
                        onChange={(e) =>
                          update(i, {
                            discount: { ...r.discount, kind: e.target.value },
                          })
                        }
                      >
                        <option value="fixed">₹</option>
                        <option value="percent">%</option>
                      </select>
                      <input
                        aria-label="Item discount"
                        type="number"
                        min="0"
                        step=".01"
                        disabled={locked}
                        value={r.discount.value}
                        onChange={(e) =>
                          update(i, {
                            discount: { ...r.discount, value: e.target.value },
                          })
                        }
                      />
                    </label>
                  </div>
                </div>
              ))
            ) : (
              <Empty text="Search or scan a product to start the bill." />
            )}
          </div>
        </section>
        <form className="panel checkout-panel" onSubmit={checkout}>
          <div className="panel-head">
            <h2>Checkout</h2>
            {config.data && (
              <Badge>{titleCase(config.data.price_mode)} GST</Badge>
            )}
          </div>
          <div className="checkout-body">
            <Field label="Customer search (optional)">
              <input
                disabled={locked}
                placeholder="Find customer"
                value={customerSearch}
                onChange={(e) => setCustomerSearch(e.target.value)}
              />
            </Field>
            <Field label="Customer">
              <select
                disabled={locked || customerList.loading}
                value={customerId ?? ""}
                onChange={(e) =>
                  setCustomer(
                    customerList.data?.customers.find(
                      (c) => String(c.id) === e.target.value,
                    ) || null,
                  )
                }
              >
                <option value="">Walk-in customer</option>
                {customer &&
                  !customerList.data?.customers.some(
                    (c) => c.id === customer.id,
                  ) && <option value={customer.id}>{customer.name}</option>}
                {customerList.data?.customers.map((c) => (
                  <option value={c.id} key={c.id}>
                    {c.name} {c.phone ? "· " + c.phone : ""}
                  </option>
                ))}
              </select>
            </Field>
            <ErrorBox>{customerList.error}</ErrorBox>
            <div className="form-grid two">
              <Field label="Place of supply">
                <input
                  disabled={locked}
                  maxLength={2}
                  pattern="[0-9]{2}"
                  placeholder="Auto"
                  value={place}
                  onChange={(e) => setPlace(e.target.value)}
                />
              </Field>
              <Field label="Bill discount">
                <div className="input-combo">
                  <select
                    disabled={locked}
                    value={billDiscount.kind}
                    onChange={(e) =>
                      setBillDiscount({ ...billDiscount, kind: e.target.value })
                    }
                  >
                    <option value="fixed">₹</option>
                    <option value="percent">%</option>
                  </select>
                  <input
                    disabled={locked}
                    type="number"
                    min="0"
                    step=".01"
                    value={billDiscount.value}
                    onChange={(e) =>
                      setBillDiscount({
                        ...billDiscount,
                        value: e.target.value,
                      })
                    }
                  />
                </div>
              </Field>
            </div>
            <label className="check">
              <input
                type="checkbox"
                checked={round}
                disabled={locked}
                onChange={(e) => setRound(e.target.checked)}
              />{" "}
              Round to rupee
            </label>
            <ErrorBox>
              {quoteState.key === key ? quoteState.error : ""}
            </ErrorBox>
            <div className="bill-totals">
              <div>
                <span>Subtotal</span>
                <b>{quote ? money(quote.subtotal) : "—"}</b>
              </div>
              <div>
                <span>Discount</span>
                <b>{quote ? money(quote.discount_amount) : "—"}</b>
              </div>
              <div>
                <span>Taxable amount</span>
                <b>{quote ? money(quote.taxable_amount) : "—"}</b>
              </div>
              <div>
                <span>GST</span>
                <b>{quote ? money(quote.tax_amount) : "—"}</b>
              </div>
              <div>
                <span>Round off</span>
                <b>{quote ? money(quote.round_off) : "—"}</b>
              </div>
              <div className="bill-total">
                <span>Amount due</span>
                <b>{quote ? money(quote.grand_total) : "—"}</b>
              </div>
              {quoteState.loading && (
                <small className="muted">Updating server quote…</small>
              )}
            </div>
            <div className="section-label">Payment</div>
            {payments.map((p, i) => (
              <div className="tender" key={i}>
                <div className="form-grid two">
                  <Field label="Mode">
                    <select
                      disabled={locked}
                      value={p.payment_mode}
                      onChange={(e) =>
                        payPatch(i, {
                          payment_mode: e.target.value,
                          amount_tendered: "",
                        })
                      }
                    >
                      <option value="cash">Cash</option>
                      <option value="upi">UPI</option>
                      <option value="card">Card</option>
                    </select>
                  </Field>
                  <Field label="Applied amount">
                    <input
                      disabled={locked}
                      type="number"
                      min="0"
                      step=".01"
                      value={p.amount}
                      onChange={(e) => payPatch(i, { amount: e.target.value })}
                    />
                  </Field>
                </div>
                {p.payment_mode === "cash" ? (
                  <Field label="Cash tendered (optional)">
                    <input
                      disabled={locked}
                      type="number"
                      min="0"
                      step=".01"
                      value={p.amount_tendered}
                      onChange={(e) =>
                        payPatch(i, { amount_tendered: e.target.value })
                      }
                    />
                  </Field>
                ) : (
                  <Field label="Transaction reference (optional)">
                    <input
                      disabled={locked}
                      maxLength={150}
                      value={p.transaction_reference}
                      onChange={(e) =>
                        payPatch(i, { transaction_reference: e.target.value })
                      }
                    />
                  </Field>
                )}
                <div className="actions">
                  <Button
                    variant="ghost"
                    disabled={locked || !quote || payments.length !== 1}
                    onClick={() => payPatch(i, { amount: quote.grand_total })}
                  >
                    Pay full amount
                  </Button>
                  {payments.length > 1 && (
                    <Button
                      variant="ghost"
                      disabled={locked}
                      onClick={() =>
                        setPayments(payments.filter((_, j) => j !== i))
                      }
                    >
                      Remove
                    </Button>
                  )}
                </div>
              </div>
            ))}
            <Button
              variant="secondary"
              disabled={locked || payments.length >= 10}
              onClick={() => setPayments([...payments, emptyTender("upi")])}
            >
              <Plus size={16} /> Add split payment
            </Button>
            <label className="check">
              <input
                type="checkbox"
                disabled={locked || !customer}
                checked={allowCredit && !!customer}
                onChange={(e) => setAllowCredit(e.target.checked)}
              />{" "}
              Allow outstanding credit
            </label>
            <button
              className="btn primary checkout-button"
              disabled={locked || !quote || !lines.length || !config.data}
            >
              {operation.busy ? "Completing…" : "Complete sale"}{" "}
              {quote ? money(quote.grand_total) : ""}
            </button>
          </div>
        </form>
      </div>
      {invoice && (
        <InvoiceView invoice={invoice} close={() => setInvoice(null)} />
      )}
    </>
  );
}
