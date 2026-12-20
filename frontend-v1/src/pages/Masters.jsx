import React, { useState } from "react";
import { Plus, Search, Pencil, Trash2, Boxes } from "lucide-react";
import { api, errorMessage } from "../services/api";
import {
  PageHeader,
  Button,
  Refresh,
  Field,
  Modal,
  ErrorBox,
  Resource,
  useResource,
  Table,
  Pagination,
  Badge,
  Notice,
} from "../components/Common";
import { money, dateTime, titleCase, count } from "../utils/domain";
const status = (r) => (
  <Badge tone={r.is_active ? "green" : "neutral"}>
    {r.is_active ? "Active" : "Inactive"}
  </Badge>
);
const txt = (key, label, options = {}) => ({ key, label, ...options });
const num = (key, label, options = {}) =>
  txt(key, label, { type: "number", min: 0, step: 1, ...options });
const dec = (key, label, options = {}) =>
  num(key, label, { step: ".01", decimal: true, ...options });
const bool = (key, label) =>
  txt(key, label, { type: "checkbox", initial: true });
const productFields = [
  txt("name", "Product name", { required: true, maxLength: 200 }),
  txt("sku", "SKU", { required: true, maxLength: 100 }),
  txt("barcode", "Barcode", { nullable: true, maxLength: 100 }),
  txt("brand", "Brand", { nullable: true, maxLength: 100 }),
  txt("category_id", "Category", {
    required: true,
    type: "select",
    numeric: true,
  }),
  txt("unit", "Base unit", { required: true, initial: "piece", maxLength: 30 }),
  txt("hsn_code", "HSN code", {
    nullable: true,
    pattern: "[0-9]{4}([0-9]{2}){0,2}",
  }),
  dec("cost_price", "Cost price", { required: true, initial: "0" }),
  dec("selling_price", "Selling price", { required: true, initial: "0" }),
  dec("tax_rate", "GST %", { required: true, initial: "0", max: 100 }),
  num("stock_qty", "Opening stock", {
    createOnly: true,
    initial: 0,
    required: true,
  }),
  num("low_stock_threshold", "Low stock threshold", {
    initial: 10,
    required: true,
  }),
  bool("is_active", "Active"),
];
const unitFields = [
  txt("sku", "Unit SKU", { required: true, maxLength: 100 }),
  txt("barcode", "Barcode", { nullable: true, maxLength: 100 }),
  txt("unit_name", "Unit name", { required: true, maxLength: 30 }),
  num("conversion_factor", "Base units per unit", {
    required: true,
    initial: 1,
    min: 1,
  }),
  dec("selling_price", "Selling price", { required: true, initial: "0" }),
  bool("is_active", "Active"),
];
const customerFields = [
  txt("name", "Customer name", { required: true, maxLength: 150 }),
  txt("phone", "Phone", { nullable: true, maxLength: 20, type: "tel" }),
  txt("gstin", "GSTIN", { nullable: true, maxLength: 15 }),
  txt("state_code", "State code", {
    nullable: true,
    maxLength: 2,
    pattern: "[0-9]{2}",
  }),
  txt("address", "Address", {
    nullable: true,
    type: "textarea",
    maxLength: 2000,
  }),
  bool("is_active", "Active"),
];
const userFields = [
  txt("username", "Username", {
    required: true,
    createOnly: true,
    minLength: 3,
    maxLength: 50,
    pattern: "[A-Za-z0-9_.-]{3,50}",
  }),
  txt("role", "Role", {
    type: "select",
    required: true,
    initial: "cashier",
    options: [
      ["cashier", "Cashier"],
      ["admin", "Administrator"],
    ],
  }),
  txt("password", "Password", {
    type: "password",
    minLength: 15,
    maxLength: 128,
    requiredOnCreate: true,
    omitEmpty: true,
  }),
  bool("is_active", "Active"),
];
function Editor({ title, fields, row, endpoint, close, done, wide = true }) {
  const visible = fields.filter((f) => !row || !f.createOnly);
  const [form, setForm] = useState(() =>
      Object.fromEntries(
        visible.map((f) => [f.key, row?.[f.key] ?? f.initial ?? ""]),
      ),
    ),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  function update(key, value) {
    setForm((f) => ({ ...f, [key]: value }));
  }
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const payload = {};
      for (const f of visible) {
        const v = form[f.key];
        if (f.omitEmpty && v === "") continue;
        if (f.type === "checkbox") payload[f.key] = Boolean(v);
        else if (f.type === "number" || f.numeric)
          payload[f.key] = f.decimal ? String(v) : Number(v);
        else payload[f.key] = f.nullable && !String(v).trim() ? null : v;
      }
      if (row) {
        const changed = Object.fromEntries(
          Object.entries(payload).filter(
            ([k, v]) =>
              v !== row[k] && (typeof v !== "string" || v !== String(row[k])),
          ),
        );
        if (!Object.keys(changed).length) {
          close();
          return;
        }
        await api.put(endpoint + "/" + row.id, changed);
      } else await api.post(endpoint, payload);
      done();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title={title} onClose={close} wide={wide} busy={busy}>
      <form className="modal-body" onSubmit={submit}>
        <ErrorBox>{error}</ErrorBox>
        <div className={"form-grid " + (wide ? "two" : "")}>
          {visible.map((f) => {
            const required = f.required || (!row && f.requiredOnCreate),
              value = form[f.key];
            return f.type === "checkbox" ? (
              <label key={f.key} className="check">
                <input
                  type="checkbox"
                  checked={!!value}
                  onChange={(e) => update(f.key, e.target.checked)}
                />
                {f.label}
              </label>
            ) : (
              <Field
                label={f.label + (required ? " *" : "")}
                key={f.key}
                hint={
                  f.type === "password"
                    ? row
                      ? "Leave blank to preserve current password."
                      : "At least 15 characters."
                    : undefined
                }
              >
                {f.type === "select" ? (
                  <select
                    value={value}
                    required={required}
                    onChange={(e) => update(f.key, e.target.value)}
                  >
                    <option value="">Select…</option>
                    {f.options?.map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                ) : f.type === "textarea" ? (
                  <textarea
                    value={value}
                    maxLength={f.maxLength}
                    rows={3}
                    onChange={(e) => update(f.key, e.target.value)}
                  />
                ) : (
                  <input
                    type={f.type || "text"}
                    value={value}
                    required={required}
                    min={f.min}
                    max={f.max}
                    step={f.step}
                    minLength={f.minLength}
                    maxLength={f.maxLength}
                    pattern={f.pattern}
                    autoComplete={
                      f.type === "password" ? "new-password" : undefined
                    }
                    onChange={(e) => update(f.key, e.target.value)}
                  />
                )}
              </Field>
            );
          })}
        </div>
        <div className="modal-actions">
          <Button variant="secondary" disabled={busy} onClick={close}>
            Cancel
          </Button>
          <button className="btn primary" disabled={busy}>
            {busy ? "Saving…" : "Save changes"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
function useList() {
  const [page, setPage] = useState(1),
    [search, setSearch] = useState(""),
    [active, setActive] = useState("true"),
    [version, setVersion] = useState(0),
    [error, setError] = useState(""),
    [message, setMessage] = useState(""),
    [edit, setEdit] = useState(undefined),
    [busy, setBusy] = useState(false);
  const refresh = () => setVersion((v) => v + 1);
  const done = () => {
    setEdit(undefined);
    setMessage("Saved successfully.");
    refresh();
  };
  async function remove(endpoint, r, permanent = false) {
    if (
      !window.confirm(
        permanent
          ? "Delete this category? This cannot be undone."
          : "Deactivate " + (r.name || r.sku || r.username) + "?",
      )
    )
      return;
    setBusy(true);
    setError("");
    try {
      await api.delete(endpoint + "/" + r.id);
      setMessage(permanent ? "Category deleted." : "Record deactivated.");
      refresh();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return {
    page,
    setPage,
    search,
    setSearch,
    active,
    setActive,
    version,
    error,
    message,
    edit,
    setEdit,
    refresh,
    done,
    remove,
    busy,
  };
}
function Feedback({ list }) {
  return (
    <>
      <ErrorBox>{list.error}</ErrorBox>
      {list.message && <Notice>{list.message}</Notice>}
    </>
  );
}
function Filters({ list, search = true, children }) {
  return (
    <div className="filters">
      {search && (
        <div className="searchbox">
          <Search size={18} />
          <input
            placeholder="Search records"
            value={list.search}
            onChange={(e) => {
              list.setSearch(e.target.value);
              list.setPage(1);
            }}
          />
        </div>
      )}
      <select
        aria-label="Active status"
        value={list.active}
        onChange={(e) => {
          list.setActive(e.target.value);
          list.setPage(1);
        }}
      >
        <option value="true">Active</option>
        <option value="false">Inactive</option>
      </select>
      {children}
    </div>
  );
}
const queryParams = (l) => ({
  page: l.page,
  page_size: 20,
  is_active: l.active === "true",
  ...(l.search.trim() ? { search: l.search.trim() } : {}),
});
const editButton = (list, row) => (
  <Button variant="ghost" aria-label="Edit" onClick={() => list.setEdit(row)}>
    <Pencil size={16} /> Edit
  </Button>
);
const removeButton = (list, path, row, permanent = false) => (
  <Button
    variant="ghost"
    disabled={list.busy}
    aria-label={permanent ? "Delete" : "Deactivate"}
    onClick={() => list.remove(path, row, permanent)}
  >
    <Trash2 size={16} />
  </Button>
);
export function Categories({ admin }) {
  const list = useList(),
    state = useResource("/categories", {}, list.version);
  return (
    <>
      <PageHeader
        title="Categories"
        description="Organize products by category."
      >
        <Refresh onClick={list.refresh} />
        {admin && (
          <Button onClick={() => list.setEdit(null)}>
            <Plus size={17} /> Add category
          </Button>
        )}
      </PageHeader>
      <Feedback list={list} />
      <section className="panel">
        <Resource state={state}>
          {(rows) => (
            <Table
              rows={rows}
              columns={[
                { label: "Name", key: "name" },
                { label: "Created", render: (r) => dateTime(r.created_at) },
                ...(admin
                  ? [
                      {
                        label: "Actions",
                        render: (r) => (
                          <div className="actions">
                            {editButton(list, r)}
                            {removeButton(list, "/categories", r, true)}
                          </div>
                        ),
                      },
                    ]
                  : []),
              ]}
            />
          )}
        </Resource>
      </section>
      {list.edit !== undefined && (
        <Editor
          title={list.edit ? "Edit category" : "New category"}
          row={list.edit}
          endpoint="/categories"
          fields={[
            txt("name", "Category name", { required: true, maxLength: 100 }),
          ]}
          close={() => list.setEdit(undefined)}
          done={list.done}
          wide={false}
        />
      )}
    </>
  );
}
export function Products({ admin }) {
  const list = useList(),
    [category, setCategory] = useState(""),
    [unitProduct, setUnitProduct] = useState(null);
  const cats = useResource("/categories"),
    state = useResource(
      "/products",
      {
        ...queryParams(list),
        ...(category ? { category_id: Number(category) } : {}),
      },
      list.version,
    );
  const fields = productFields.map((f) =>
    f.key === "category_id"
      ? { ...f, options: cats.data?.map((c) => [c.id, c.name]) }
      : f,
  );
  return (
    <>
      <PageHeader
        title="Products"
        description="Manage item prices, stock thresholds and selling units."
      >
        <Refresh onClick={list.refresh} />
        {admin && (
          <Button disabled={!cats.data} onClick={() => list.setEdit(null)}>
            <Plus size={17} /> Add product
          </Button>
        )}
      </PageHeader>
      <Feedback list={list} />
      <ErrorBox>{cats.error}</ErrorBox>
      <section className="panel">
        <Filters list={list}>
          <select
            aria-label="Category"
            value={category}
            onChange={(e) => {
              setCategory(e.target.value);
              list.setPage(1);
            }}
          >
            <option value="">All categories</option>
            {cats.data?.map((c) => (
              <option value={c.id} key={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </Filters>
        <Resource state={state}>
          {(d) => (
            <>
              <Table
                rows={d.products}
                columns={[
                  {
                    label: "Product",
                    render: (r) => (
                      <div className="cell-main">
                        <strong>{r.name}</strong>
                        <small>
                          {r.sku} · {r.brand || r.category_name}
                        </small>
                      </div>
                    ),
                  },
                  { label: "Category", key: "category_name" },
                  { label: "Price", render: (r) => money(r.selling_price) },
                  { label: "GST", render: (r) => r.tax_rate + "%" },
                  {
                    label: "Stock",
                    render: (r) => (
                      <div>
                        {count(r.stock_qty)} {r.unit}{" "}
                        {r.is_low_stock && <Badge tone="amber">Low</Badge>}
                      </div>
                    ),
                  },
                  { label: "Status", render: status },
                  {
                    label: "Actions",
                    render: (r) => (
                      <div className="actions">
                        <Button
                          variant="ghost"
                          onClick={() => setUnitProduct(r)}
                        >
                          <Boxes size={16} /> Units
                        </Button>
                        {admin && editButton(list, r)}
                        {admin &&
                          r.is_active &&
                          removeButton(list, "/products", r)}
                      </div>
                    ),
                  },
                ]}
              />
              <Pagination data={d} page={list.page} setPage={list.setPage} />
            </>
          )}
        </Resource>
      </section>
      {list.edit !== undefined && (
        <Editor
          title={list.edit ? "Edit product" : "New product"}
          row={list.edit}
          endpoint="/products"
          fields={fields}
          close={() => list.setEdit(undefined)}
          done={list.done}
        />
      )}
      {unitProduct && (
        <Units
          product={unitProduct}
          admin={admin}
          close={() => {
            setUnitProduct(null);
            list.refresh();
          }}
        />
      )}
    </>
  );
}
function Units({ product, admin, close }) {
  const list = useList(),
    endpoint = "/products/" + product.id + "/units",
    state = useResource(endpoint, {}, list.version);
  return (
    <>
      <Modal title={"Selling units · " + product.name} onClose={close} wide>
        <div className="modal-body">
          <Feedback list={list} />
          <div className="actions">
            <Refresh onClick={list.refresh} />
            {admin && (
              <Button onClick={() => list.setEdit(null)}>
                <Plus size={16} /> Add unit
              </Button>
            )}
          </div>
          <Resource state={state}>
            {(rows) => (
              <Table
                rows={rows}
                columns={[
                  { label: "Unit", key: "unit_name" },
                  { label: "SKU", key: "sku" },
                  { label: "Conversion", key: "conversion_factor" },
                  { label: "Price", render: (r) => money(r.selling_price) },
                  { label: "Available", key: "available_quantity" },
                  { label: "Status", render: status },
                  ...(admin
                    ? [
                        {
                          label: "Actions",
                          render: (r) => (
                            <div className="actions">
                              {editButton(list, r)}
                              {r.is_active && removeButton(list, endpoint, r)}
                            </div>
                          ),
                        },
                      ]
                    : []),
                ]}
              />
            )}
          </Resource>
        </div>
      </Modal>
      {list.edit !== undefined && (
        <Editor
          title={list.edit ? "Edit selling unit" : "New selling unit"}
          row={list.edit}
          endpoint={endpoint}
          fields={unitFields}
          close={() => list.setEdit(undefined)}
          done={list.done}
        />
      )}
    </>
  );
}
export function Customers({ admin }) {
  const list = useList(),
    state = useResource("/customers", queryParams(list), list.version);
  return (
    <>
      <PageHeader
        title="Customers"
        description="Maintain contact and billing information."
      >
        <Refresh onClick={list.refresh} />
        <Button onClick={() => list.setEdit(null)}>
          <Plus size={17} /> Add customer
        </Button>
      </PageHeader>
      <Feedback list={list} />
      <section className="panel">
        <Filters list={list} />
        <Resource state={state}>
          {(d) => (
            <>
              <Table
                rows={d.customers}
                columns={[
                  { label: "Customer", key: "name" },
                  { label: "Phone", key: "phone" },
                  { label: "GSTIN", key: "gstin" },
                  { label: "State code", key: "state_code" },
                  { label: "Status", render: status },
                  ...(admin
                    ? [
                        {
                          label: "Actions",
                          render: (r) => (
                            <div className="actions">
                              {editButton(list, r)}
                              {r.is_active &&
                                removeButton(list, "/customers", r)}
                            </div>
                          ),
                        },
                      ]
                    : []),
                ]}
              />
              <Pagination data={d} page={list.page} setPage={list.setPage} />
            </>
          )}
        </Resource>
      </section>
      {list.edit !== undefined && (
        <Editor
          title={list.edit ? "Edit customer" : "New customer"}
          row={list.edit}
          endpoint="/customers"
          fields={customerFields}
          close={() => list.setEdit(undefined)}
          done={list.done}
        />
      )}
    </>
  );
}
export function UsersPage({ user }) {
  const list = useList(),
    state = useResource(
      "/users",
      { page: list.page, page_size: 20, is_active: list.active === "true" },
      list.version,
    );
  return (
    <>
      <PageHeader
        title="User management"
        description="Manage staff accounts and access."
      >
        <Refresh onClick={list.refresh} />
        <Button onClick={() => list.setEdit(null)}>
          <Plus size={17} /> Add user
        </Button>
      </PageHeader>
      <Feedback list={list} />
      <section className="panel">
        <Filters list={list} search={false} />
        <Resource state={state}>
          {(d) => (
            <>
              <Table
                rows={d.users}
                columns={[
                  {
                    label: "Username",
                    render: (r) => (
                      <>
                        {r.username} {r.id === user.id && <Badge>You</Badge>}
                      </>
                    ),
                  },
                  { label: "Role", render: (r) => titleCase(r.role) },
                  { label: "Status", render: status },
                  { label: "Created", render: (r) => dateTime(r.created_at) },
                  {
                    label: "Actions",
                    render: (r) =>
                      r.id === user.id ? (
                        "Use Change password"
                      ) : (
                        <div className="actions">
                          {editButton(list, r)}
                          {r.is_active && removeButton(list, "/users", r)}
                        </div>
                      ),
                  },
                ]}
              />
              <Pagination data={d} page={list.page} setPage={list.setPage} />
            </>
          )}
        </Resource>
      </section>
      {list.edit !== undefined && (
        <Editor
          title={list.edit ? "Edit account" : "New staff account"}
          row={list.edit}
          endpoint="/users"
          fields={userFields}
          close={() => list.setEdit(undefined)}
          done={list.done}
        />
      )}
    </>
  );
}
