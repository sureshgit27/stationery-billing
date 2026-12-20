export const money = (value) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(Number(value ?? 0));
export const count = (value) =>
  new Intl.NumberFormat("en-IN").format(Number(value ?? 0));
export const titleCase = (value) =>
  String(value ?? "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
export function dateTime(value) {
  if (!value) return "—";
  const s = String(value);
  const d = new Date(/Z$|[+-]\d\d:\d\d$/.test(s) ? s : s + "Z");
  return Number.isFinite(d.getTime())
    ? new Intl.DateTimeFormat("en-IN", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Kolkata",
      }).format(d)
    : s;
}
export function dateIST(date = new Date()) {
  const p = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  return ["year", "month", "day"]
    .map((k) => p.find((x) => x.type === k).value)
    .join("-");
}
export function defaultPeriod() {
  return {
    date_from: dateIST(new Date(Date.now() - 6 * 86400000)),
    date_to: dateIST(),
  };
}
export const lineKey = (row) =>
  String(row.product_id) + ":" + String(row.product_unit_id ?? "base");
export function addLine(lines, match) {
  if (
    !Number.isSafeInteger(match.available_quantity) ||
    match.available_quantity < 1
  )
    throw Error("This unit is out of stock.");
  const item = lines.find((x) => lineKey(x) === lineKey(match));
  if (item && item.quantity >= match.available_quantity)
    throw Error("Available quantity reached.");
  return item
    ? lines.map((x) =>
        lineKey(x) === lineKey(match) ? { ...x, quantity: x.quantity + 1 } : x,
      )
    : [
        ...lines,
        { ...match, quantity: 1, discount: { kind: "fixed", value: "0" } },
      ];
}
export function buildCart(lines, customerId, place, billDiscount, round) {
  return {
    items: lines.map((x) => ({
      product_id: x.product_id,
      product_unit_id: x.product_unit_id ?? null,
      quantity: Number(x.quantity),
      discount: x.discount,
    })),
    customer_id: customerId ? Number(customerId) : null,
    place_of_supply: place || null,
    bill_discount: billDiscount,
    round_to_rupee: round,
  };
}
// Use integer paise for tender validation; backend remains monetary authority.
export function toPaise(value) {
  const s = String(value).trim();
  if (!/^\d+(?:\.\d{1,2})?$/.test(s))
    throw Error("Enter a valid amount with at most two decimal places.");
  const [a, b = ""] = s.split(".");
  const n = Number(a) * 100 + Number(b.padEnd(2, "0"));
  if (!Number.isSafeInteger(n) || n > 99999999999999)
    throw Error("Amount is too large.");
  return n;
}
export const fromPaise = (n) => (n / 100).toFixed(2);
export function makePayments(rows, total, allowCredit, customerId) {
  const due = toPaise(total);
  let paid = 0;
  const payments = rows.flatMap((r) => {
    if (r.amount === "") return [];
    const a = toPaise(r.amount);
    if (!a) return [];
    paid += a;
    if (!["cash", "upi", "card"].includes(r.payment_mode))
      throw Error("Invalid tender type.");
    const out = { payment_mode: r.payment_mode, amount: fromPaise(a) };
    if (r.payment_mode === "cash" && r.amount_tendered !== "") {
      const t = toPaise(r.amount_tendered);
      if (t < a)
        throw Error("Cash tendered cannot be less than applied amount.");
      out.amount_tendered = fromPaise(t);
    }
    if (r.transaction_reference?.trim())
      out.transaction_reference = r.transaction_reference.trim();
    return [out];
  });
  if (paid > due) throw Error("Applied payments exceed the invoice total.");
  if (paid < due && (!allowCredit || !customerId))
    throw Error("Pay the full invoice or select a customer and allow credit.");
  return { payments, paid, balance: due - paid };
}
export function buildReturnCart(invoiceId, operation, lines, available) {
  if (operation === "cancellation")
    return { invoice_id: invoiceId, operation, items: [] };
  const items = available.flatMap((x) => {
    const row = lines[x.invoice_item_id];
    if (!row || Number(row.quantity) === 0) return [];
    const quantity = Number(row.quantity),
      restock_quantity = Number(row.restock_quantity);
    if (
      !Number.isInteger(quantity) ||
      quantity < 1 ||
      quantity > x.quantity_remaining
    )
      throw Error("Returned quantity exceeds availability.");
    if (
      !Number.isInteger(restock_quantity) ||
      restock_quantity < 0 ||
      restock_quantity > quantity * x.conversion_factor
    )
      throw Error("Restock quantity must be within returned base quantity.");
    return [{ invoice_item_id: x.invoice_item_id, quantity, restock_quantity }];
  });
  if (!items.length) throw Error("Select at least one return line.");
  return { invoice_id: invoiceId, operation, items };
}
