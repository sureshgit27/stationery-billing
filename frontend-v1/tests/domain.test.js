import test from "node:test";
import assert from "node:assert/strict";
import {
  addLine,
  lineKey,
  buildCart,
  makePayments,
  toPaise,
  buildReturnCart,
  dateIST,
} from "../src/utils/domain.js";
import {
  beginPending,
  clearPending,
  getPending,
  definitiveRejection,
} from "../src/utils/pending.js";
const m = {
  product_id: 1,
  product_unit_id: null,
  available_quantity: 2,
  product_name: "Pen",
  selling_price: "10.00",
};
test("base/bulk lines separate; repeated exact unit increments", () => {
  let l = addLine([], m);
  l = addLine(l, { ...m, product_unit_id: 2 });
  l = addLine(l, m);
  assert.equal(l.length, 2);
  assert.equal(l[0].quantity, 2);
  assert.notEqual(lineKey(l[0]), lineKey(l[1]));
});
test("out of stock and quantity cap rejected", () => {
  assert.throws(() => addLine([], { ...m, available_quantity: 0 }));
  assert.throws(() => addLine([{ ...m, quantity: 2 }], m));
});
test("cart body excludes catalog metadata", () => {
  const body = buildCart(
    addLine([], m),
    1,
    "33",
    { kind: "percent", value: "5" },
    true,
  );
  assert.deepEqual(body, {
    items: [
      {
        product_id: 1,
        product_unit_id: null,
        quantity: 1,
        discount: { kind: "fixed", value: "0" },
      },
    ],
    customer_id: 1,
    place_of_supply: "33",
    bill_discount: { kind: "percent", value: "5" },
    round_to_rupee: true,
  });
});
test("integer paise parsing", () => {
  assert.equal(toPaise("100.01"), 10001);
  for (const invalid of ["-1", "1.111", "NaN", "1e3", "", null])
    assert.throws(() => toPaise(invalid));
});
test("split payment and cash tender are exact", () => {
  const p = makePayments(
    [
      { payment_mode: "cash", amount: "0.10", amount_tendered: "1.00" },
      { payment_mode: "upi", amount: "0.20", amount_tendered: "" },
    ],
    "0.30",
    false,
    null,
  );
  assert.equal(p.balance, 0);
  assert.deepEqual(p.payments[0], {
    payment_mode: "cash",
    amount: "0.10",
    amount_tendered: "1.00",
  });
});
test("credit requires customer and permission", () => {
  assert.throws(() => makePayments([], "10.00", true, null));
  assert.throws(() => makePayments([], "10.00", false, 2));
  assert.equal(makePayments([], "10.00", true, 2).balance, 1000);
});
test("overpayment and insufficient cash rejected", () => {
  assert.throws(() =>
    makePayments(
      [{ payment_mode: "cash", amount: "11", amount_tendered: "" }],
      "10",
      false,
      null,
    ),
  );
  assert.throws(() =>
    makePayments(
      [{ payment_mode: "cash", amount: "10", amount_tendered: "9" }],
      "10",
      false,
      null,
    ),
  );
});
test("return quantities and restock in base units", () => {
  const a = [
    { invoice_item_id: 9, conversion_factor: 10, quantity_remaining: 2 },
  ];
  assert.deepEqual(
    buildReturnCart(
      1,
      "return",
      { 9: { quantity: "1", restock_quantity: "9" } },
      a,
    ),
    {
      invoice_id: 1,
      operation: "return",
      items: [{ invoice_item_id: 9, quantity: 1, restock_quantity: 9 }],
    },
  );
  assert.throws(() =>
    buildReturnCart(
      1,
      "return",
      { 9: { quantity: 3, restock_quantity: 10 } },
      a,
    ),
  );
  assert.throws(() =>
    buildReturnCart(
      1,
      "return",
      { 9: { quantity: 1, restock_quantity: 11 } },
      a,
    ),
  );
});
test("cancellation carries no manually selected items", () => {
  assert.deepEqual(buildReturnCart(1, "cancellation", {}, []), {
    invoice_id: 1,
    operation: "cancellation",
    items: [],
  });
});
test("IST boundary dates", () => {
  assert.equal(dateIST(new Date("2026-12-18T18:29:59Z")), "2026-12-18");
  assert.equal(dateIST(new Date("2026-12-18T18:30:00Z")), "2026-12-19");
});
test("unresolved request blocks new ID and wrong clear", () => {
  const data = new Map(),
    s = {
      getItem: (k) => data.get(k) || null,
      setItem: (k, v) => data.set(k, v),
      removeItem: (k) => data.delete(k),
    };
  beginPending(s, 1, "checkout", "first");
  assert.throws(() => beginPending(s, 1, "checkout", "second"));
  clearPending(s, 1, "checkout", "wrong");
  assert.equal(getPending(s, 1, "checkout"), "first");
  assert.equal(getPending(s, 2, "checkout"), null);
  clearPending(s, 1, "checkout", "first");
  assert.equal(getPending(s, 1, "checkout"), null);
});
test("uncertain failure statuses never definitive", () => {
  for (const s of [409, 500, 503, undefined])
    assert.equal(definitiveRejection(s), false);
  assert.equal(definitiveRejection(422), true);
});
