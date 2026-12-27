"use strict";

const state = {
  summary: null,
  products: [],
  quotes: [],
  decisions: [],
  settings: null,
  orders: [],
  pnl: null,
};

const CURRENCY_SYMBOLS = { INR: "₹", USD: "$", EUR: "€", GBP: "£" };

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function money(amount, currency = "INR") {
  const sym = CURRENCY_SYMBOLS[currency] || `${currency} `;
  const n = Number(amount || 0);
  return `${sym}${n.toFixed(2)}`;
}

function showBanner(msg, kind = "ok") {
  const el = document.getElementById("status-banner");
  el.textContent = msg;
  el.className = `banner ${kind}`;
  el.hidden = false;
  clearTimeout(showBanner._t);
  showBanner._t = setTimeout(() => {
    el.hidden = true;
  }, 5000);
}

function openAuthDialog(msg = "") {
  const dlg = document.getElementById("auth-dialog");
  const errEl = document.getElementById("auth-error");
  if (!dlg) return;
  if (msg) {
    errEl.textContent = msg;
    errEl.hidden = false;
  } else {
    errEl.hidden = true;
  }
  if (!dlg.open) dlg.showModal();
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: options.body instanceof FormData ? {} : { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (res.status === 401 && path !== "/api/auth/session") {
    openAuthDialog(data?.detail || "Owner API key required.");
    throw new Error("Authentication required");
  }
  if (!res.ok) {
    throw new Error(data?.detail || `Request failed (${res.status})`);
  }
  return data;
}

document.getElementById("auth-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const key = document.getElementById("auth-key-input").value.trim();
  const errEl = document.getElementById("auth-error");
  try {
    await api("/api/auth/session", {
      method: "POST",
      body: JSON.stringify({ api_key: key }),
    });
    errEl.hidden = true;
    document.getElementById("auth-key-input").value = "";
    document.getElementById("auth-dialog").close();
    await refreshAll();
    showBanner("Dashboard unlocked.");
  } catch (err) {
    errEl.textContent = err.message;
    errEl.hidden = false;
  }
});

// Prevent Escape from bypassing the auth dialog while locked
document.getElementById("auth-dialog")?.addEventListener("cancel", (e) => {
  e.preventDefault();
});

// Fallback light-dismiss for browsers without native <dialog closedby>
if (!("closedBy" in HTMLDialogElement.prototype)) {
  const isOutside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
    let downOutside = false;
    dialog.addEventListener("pointerdown", (e) => {
      downOutside = isOutside(e, dialog);
    });
    dialog.addEventListener("pointerup", (e) => {
      if (downOutside && isOutside(e, dialog)) dialog.close();
    });
  }
}

for (const dialog of document.querySelectorAll("dialog")) {
  dialog.addEventListener("close", () => {
    dialog.returnValue = "";
  });
}

// Accessible Tabs
const tabButtons = [...document.querySelectorAll('[role="tab"]')];
const tabPanels = [...document.querySelectorAll('[role="tabpanel"]')];

function selectTab(btn) {
  for (const b of tabButtons) {
    const active = b === btn;
    b.setAttribute("aria-selected", String(active));
    b.tabIndex = active ? 0 : -1;
  }
  for (const p of tabPanels) {
    p.hidden = p.id !== btn.dataset.panel;
  }
  btn.scrollIntoView({ block: "nearest", inline: "nearest" });
}

tabButtons.forEach((btn, idx) => {
  btn.tabIndex = idx === 0 ? 0 : -1;
  btn.addEventListener("click", () => selectTab(btn));
  btn.addEventListener("keydown", (e) => {
    let next = null;
    if (e.key === "ArrowRight") next = tabButtons[(idx + 1) % tabButtons.length];
    if (e.key === "ArrowLeft") next = tabButtons[(idx - 1 + tabButtons.length) % tabButtons.length];
    if (next) {
      e.preventDefault();
      next.focus();
      selectTab(next);
    }
  });
});

// Rendering
function renderKPIs() {
  const s = state.summary;
  if (!s) return;
  document.getElementById("kpi-total").textContent = s.total_products;
  document.getElementById("kpi-scored").textContent = `${s.scored_products} scored`;
  document.getElementById("kpi-margin").textContent = `${Number(s.avg_margin_pct).toFixed(1)}%`;
  document.getElementById("kpi-min-margin").textContent = `Min threshold: ${s.min_margin_pct}%`;
  const ready = (s.decision_counts.SELL || 0) + (s.decision_counts.TEST || 0);
  const blocked = (s.decision_counts.HOLD || 0) + (s.decision_counts.REJECT || 0);
  document.getElementById("kpi-ready").textContent = ready;
  document.getElementById("kpi-rejects").textContent = `${blocked} HOLD / REJECT`;
  document.getElementById("kpi-demand-missing").textContent = s.demand_unavailable_count;
  document.getElementById("kpi-limit").textContent = money(s.owner_spending_limit, s.default_currency);
  document.getElementById("kpi-quotes").textContent = `${s.total_quotes} supplier quotes`;
}

function renderTopOpportunities() {
  const grid = document.getElementById("top-opps-grid");
  const opps = state.summary?.top_opportunities || [];
  if (!opps.length) {
    grid.innerHTML = `<div class="opp-card"><p class="muted" style="margin:0;">No SELL/TEST opportunities yet. Add real shipping/fee/demand data or import a CSV to unlock ranked recommendations.</p></div>`;
    return;
  }
  grid.innerHTML = opps
    .map((p) => {
      const ev = p.latest_evaluation;
      return `
        <article class="opp-card">
          <div class="opp-top">
            <div>
              <h3 class="opp-title">${esc(p.name)}</h3>
              <span class="muted">${esc(p.category)} · ${esc(ev.business_model_recommended.replaceAll("_", " "))}</span>
            </div>
            <span class="badge badge-${esc(ev.decision)}">${esc(ev.decision)}</span>
          </div>
          <div class="opp-stats">
            <div><span class="muted">Score</span><strong>${ev.total_score.toFixed(1)}</strong></div>
            <div><span class="muted">Net Profit</span><strong>${esc(money(ev.net_profit, p.currency))}</strong></div>
            <div><span class="muted">Margin</span><strong>${ev.margin_pct.toFixed(1)}%</strong></div>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">
            <span class="muted">Confidence: ${ev.confidence_score.toFixed(0)}%</span>
            <button type="button" class="btn btn-primary btn-sm" data-open-detail="${p.id}">Inspect &amp; Approve</button>
          </div>
        </article>`;
    })
    .join("");
}

function renderProductsTable() {
  const tbody = document.getElementById("products-tbody");
  const q = document.getElementById("search-input").value.trim().toLowerCase();
  const fDec = document.getElementById("filter-decision").value;
  const fStage = document.getElementById("filter-stage").value;

  const filtered = state.products.filter((p) => {
    if (q && !p.name.toLowerCase().includes(q) && !p.category.toLowerCase().includes(q)) return false;
    if (fStage && p.lifecycle_stage !== fStage) return false;
    if (fDec && (p.latest_evaluation?.decision || "UNSCORED") !== fDec) return false;
    return true;
  });

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;color:var(--muted);padding:1.5rem;">No products match your filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map((p) => {
      const ev = p.latest_evaluation;
      const profitClass = ev && ev.net_profit > 0 ? "text-good" : "text-bad";
      const demandTxt =
        p.demand_score === null || p.demand_score === undefined
          ? `<span class="badge badge-neutral">Unavailable</span>`
          : `${Number(p.demand_score).toFixed(0)} <span class="muted">(${esc(p.demand_source)})</span>`;
      return `
        <tr>
          <th scope="row">${esc(p.name)}<div class="muted" style="font-weight:400;font-size:0.75rem;">${esc(p.category)} · ${esc(p.currency)}</div></th>
          <td data-label="Decision">${ev ? `<span class="badge badge-${esc(ev.decision)}">${esc(ev.decision)}</span>` : `<span class="badge badge-neutral">UNSCORED</span>`}</td>
          <td data-label="Score">${ev ? `<strong>${ev.total_score.toFixed(1)}</strong>/100<div class="muted" style="font-size:0.72rem;">Conf ${ev.confidence_score.toFixed(0)}%</div>` : "—"}</td>
          <td data-label="Net Profit" class="${profitClass}">${ev ? esc(money(ev.net_profit, p.currency)) : "—"}</td>
          <td data-label="Margin / ROI">${ev ? `${ev.margin_pct.toFixed(1)}% / ${ev.roi_pct.toFixed(1)}%` : "—"}</td>
          <td data-label="Demand">${demandTxt}</td>
          <td data-label="Lifecycle"><span class="badge badge-neutral">${esc(p.lifecycle_stage)}</span></td>
          <td data-label="Quotes">${p.quotes_count}</td>
          <td data-label="Action"><button type="button" class="btn btn-secondary btn-sm" data-open-detail="${p.id}">Open</button></td>
        </tr>`;
    })
    .join("");
}

function renderLifecycleBoard() {
  const board = document.getElementById("lifecycle-board");
  const stages = ["TESTING", "GROWING", "STABLE", "WEAK", "REMOVE_CANDIDATE"];
  board.innerHTML = stages
    .map((stage) => {
      const items = state.products.filter((p) => p.lifecycle_stage === stage);
      const cards = items.length
        ? items
            .map((p) => {
              const ev = p.latest_evaluation;
              return `
                <div class="kanban-item">
                  <strong>${esc(p.name)}</strong>
                  <div class="muted">Score: ${ev ? ev.total_score.toFixed(1) : "—"} · Margin: ${ev ? ev.margin_pct.toFixed(1) + "%" : "—"}</div>
                  <div class="muted">Optimizations: ${p.optimization_attempts}</div>
                  <button type="button" class="btn btn-secondary btn-sm" data-open-detail="${p.id}">Manage</button>
                </div>`;
            })
            .join("")
        : `<p class="muted" style="margin:0.25rem 0;">Empty</p>`;
      return `
        <div class="kanban-col">
          <div class="kanban-head"><span>${esc(stage)}</span><span>${items.length}</span></div>
          ${cards}
        </div>`;
    })
    .join("");
}

function renderQuotesTable() {
  const tbody = document.getElementById("quotes-tbody");
  if (!state.quotes.length) {
    tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:var(--muted);padding:1.5rem;">No supplier quotes yet. Open any product to add verified quotes and compare landed cost.</td></tr>`;
    return;
  }
  tbody.innerHTML = state.quotes
    .map(
      (q) => `
      <tr>
        <th scope="row">${esc(q.supplier_name)}</th>
        <td data-label="Product">${esc(q.product_name || "#" + q.product_id)}</td>
        <td data-label="Type / Country">${esc(q.supplier_type)} · ${esc(q.country)}</td>
        <td data-label="Unit Cost">${esc(money(q.unit_cost, q.currency))}</td>
        <td data-label="Ship + Customs">${esc(money(q.shipping_per_unit + q.customs_per_unit, q.currency))}</td>
        <td data-label="Landed Cost"><strong>${esc(money(q.landed_cost, q.currency))}</strong></td>
        <td data-label="MOQ">${q.moq}</td>
        <td data-label="Lead Time">${q.lead_time_days}d</td>
        <td data-label="Reliability">${q.reliability_score}/100</td>
        <td data-label="Status">${q.verified ? `<span class="badge badge-SELL">Verified</span>` : `<span class="badge badge-HOLD">Unverified</span>`}</td>
      </tr>`
    )
    .join("");
}

function renderSystemStatus(status) {
  const el = document.getElementById("system-status-list");
  if (!el || !status) return;
  const rows = [
    ["Version", `v${status.version}`, "badge-neutral"],
    ["Owner Auth (OWNER_API_KEY)", status.auth_enabled ? "Enabled" : "Open (local dev)", status.auth_enabled ? "badge-SELL" : "badge-HOLD"],
    ["AI Reasoning Provider", status.llm_key_present ? `${status.llm_provider} (key set)` : `${status.llm_provider} (deterministic fallback)`, status.llm_key_present ? "badge-SELL" : "badge-neutral"],
    ["Google Trends (pytrends)", status.pytrends_enabled ? "Enabled" : "Off (no fake 30)", status.pytrends_enabled ? "badge-SELL" : "badge-neutral"],
    ["Telegram Alerts", status.alert_channels?.telegram ? "Configured" : "Not configured", status.alert_channels?.telegram ? "badge-SELL" : "badge-neutral"],
    ["Webhook Alerts", status.alert_channels?.webhook ? "Configured" : "Not configured", status.alert_channels?.webhook ? "badge-SELL" : "badge-neutral"],
    ["Email (SMTP) Alerts", status.alert_channels?.email ? "Configured" : "Not configured", status.alert_channels?.email ? "badge-SELL" : "badge-neutral"],
    ["Shopify Connector", status.connectors?.shopify?.configured ? "Connected" : "Not configured", status.connectors?.shopify?.configured ? "badge-SELL" : "badge-neutral"],
  ];
  el.innerHTML = rows
    .map(
      ([label, val, cls]) => `
        <div class="audit-item" style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">
          <strong>${esc(label)}</strong>
          <span class="badge ${cls}">${esc(val)}</span>
        </div>`
    )
    .join("");
}

function renderDecisionsAndSettings() {
  const s = state.settings;
  if (s) {
    document.getElementById("setting-currency").value = s.default_currency;
    document.getElementById("setting-limit").value = s.owner_spending_limit;
    document.getElementById("setting-margin").value = s.min_margin_pct;
    document.getElementById("setting-autoscan").checked = Boolean(s.auto_scan_enabled);
  }
  const list = document.getElementById("decisions-list");
  if (!state.decisions.length) {
    list.innerHTML = `<p class="muted">No owner decisions logged yet.</p>`;
    return;
  }
  list.innerHTML = state.decisions
    .map(
      (d) => `
      <div class="audit-item">
        <div style="display:flex;justify-content:space-between;gap:0.5rem;">
          <strong>${esc(d.product_name || "Product #" + d.product_id)}</strong>
          <span class="badge ${d.owner_action === "APPROVED" ? "badge-SELL" : d.owner_action === "REJECTED" ? "badge-REJECT" : "badge-HOLD"}">${esc(d.owner_action)}</span>
        </div>
        <div class="muted" style="margin-top:0.2rem;">
          ${d.approved_budget > 0 ? `Budget: ${esc(d.approved_budget.toFixed(2))} · ` : ""}${esc(d.created_at.replace("T", " "))}
        </div>
        ${d.note ? `<div style="margin-top:0.25rem;">${esc(d.note)}</div>` : ""}
      </div>`
    )
    .join("");
}

document.getElementById("preview-digest-btn")?.addEventListener("click", async () => {
  try {
    const d = await api("/api/digest");
    const box = document.getElementById("digest-preview-box");
    box.textContent = d.text;
    box.hidden = false;
  } catch (err) {
    showBanner(err.message, "error");
  }
});

document.getElementById("send-digest-btn")?.addEventListener("click", async () => {
  try {
    const res = await api("/api/digest/send", { method: "POST" });
    const box = document.getElementById("digest-preview-box");
    box.textContent = `${res.digest.text}\n\n---\nDelivery results:\n${res.deliveries.map((x) => `${x.channel}: ${x.status}${x.error ? " (" + x.error + ")" : ""}`).join("\n")}`;
    box.hidden = false;
    const sentCount = res.deliveries.filter((x) => x.status === "sent").length;
    showBanner(sentCount > 0 ? `Digest sent to ${sentCount} channel(s).` : "No alert channels configured yet — preview shown below.", sentCount > 0 ? "ok" : "error");
  } catch (err) {
    showBanner(err.message, "error");
  }
});

document.getElementById("backup-db-btn")?.addEventListener("click", async () => {
  try {
    const b = await api("/api/admin/backup", { method: "POST" });
    showBanner(`SQLite backup created: ${b.filename} (${b.size_bytes} bytes).`);
  } catch (err) {
    showBanner(err.message, "error");
  }
});

function renderPnL() {
  const pnl = state.pnl;
  const cur = pnl?.default_currency || state.settings?.default_currency || "INR";
  const select = document.getElementById("order-product-select");
  if (select) {
    const prev = select.value;
    select.innerHTML = state.products
      .map((p) => `<option value="${p.id}">${esc(p.name)} (${esc(p.currency)})</option>`)
      .join("");
    if (prev && state.products.some((p) => String(p.id) === prev)) select.value = prev;
  }

  if (pnl) {
    document.getElementById("pnl-net-rev").textContent = money(pnl.net_revenue, cur);
    document.getElementById("pnl-gross-refund").textContent = `Gross ${money(pnl.gross_revenue, cur)} · Refunds ${money(pnl.total_refunds, cur)}`;
    document.getElementById("pnl-costs").textContent = money(pnl.cogs_and_shipping + pnl.fees_and_ads, cur);
    document.getElementById("pnl-extra-exp").textContent = `Extra expenses: ${money(pnl.extra_expenses, cur)}`;
    const profEl = document.getElementById("pnl-profit");
    profEl.textContent = money(pnl.actual_net_profit, cur);
    profEl.className = `kpi-value ${pnl.actual_net_profit >= 0 ? "text-good" : "text-bad"}`;
    document.getElementById("pnl-margin").textContent = `Margin: ${pnl.actual_margin_pct.toFixed(1)}%`;
    document.getElementById("pnl-return-rate").textContent = `${pnl.return_rate_actual_pct.toFixed(1)}%`;
    document.getElementById("pnl-orders-meta").textContent = `${pnl.order_count} orders (${pnl.delivered_count} delivered)`;

    const vBody = document.getElementById("variance-tbody");
    const vRows = pnl.estimated_vs_actual || [];
    vBody.innerHTML = vRows.length
      ? vRows
          .map((r) => {
            const vClass = r.variance_per_unit === null ? "" : r.variance_per_unit >= 0 ? "text-good" : "text-bad";
            return `
              <tr>
                <th scope="row">${esc(r.product_name)}</th>
                <td data-label="Orders / Units">${r.orders} / ${r.units}</td>
                <td data-label="Est. Profit / Unit">${r.estimated_profit_per_unit !== null ? esc(money(r.estimated_profit_per_unit, r.currency)) : "—"}</td>
                <td data-label="Actual Profit / Unit">${esc(money(r.actual_profit_per_unit, r.currency))}</td>
                <td data-label="Variance / Unit" class="${vClass}">${r.variance_per_unit !== null ? `${r.variance_per_unit >= 0 ? "+" : ""}${esc(money(r.variance_per_unit, r.currency))}` : "—"}</td>
                <td data-label="Actual Return %">${r.actual_return_rate_pct.toFixed(1)}%</td>
                <td data-label="Total Actual Profit" class="${r.actual_profit_total >= 0 ? "text-good" : "text-bad"}">${esc(money(r.actual_profit_total, r.currency))}</td>
              </tr>`;
          })
          .join("")
      : `<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:1.25rem;">Record your first real order above to compare Estimated vs Actual profit.</td></tr>`;
  }

  const oBody = document.getElementById("orders-tbody");
  if (!state.orders.length) {
    oBody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:1.25rem;">No real orders recorded yet.</td></tr>`;
    return;
  }
  oBody.innerHTML = state.orders
    .map((o) => {
      const costs = o.unit_cost_total + o.platform_fee + o.payment_fee + o.ad_spend + o.other_cost;
      const pClass = o.actual_net_profit >= 0 ? "text-good" : "text-bad";
      const badgeClass =
        o.status === "DELIVERED" ? "badge-SELL" : o.status === "RETURNED" || o.status === "REFUNDED" || o.status === "CANCELLED" ? "badge-REJECT" : "badge-TEST";
      return `
        <tr>
          <th scope="row">${esc(o.order_ref)}</th>
          <td data-label="Product">${esc(o.product_name || "#" + o.product_id)}</td>
          <td data-label="Channel">${esc(o.channel.replaceAll("_", " "))}</td>
          <td data-label="Qty × Price">${o.quantity} × ${esc(money(o.unit_price, o.currency))}</td>
          <td data-label="Actual Costs">${esc(money(costs, o.currency))}</td>
          <td data-label="Refund">${esc(money(o.refund_amount, o.currency))}</td>
          <td data-label="Net Profit" class="${pClass}">${esc(money(o.actual_net_profit, o.currency))}</td>
          <td data-label="Status">
            <span class="badge ${badgeClass}">${esc(o.status)}</span>
            <select data-order-status="${o.id}" aria-label="Update status for ${esc(o.order_ref)}" style="margin-left:0.35rem;padding:0.15rem 0.3rem;font-size:0.74rem;">
              ${["PLACED", "SHIPPED", "DELIVERED", "RETURNED", "REFUNDED", "CANCELLED"]
                .map((st) => `<option value="${st}" ${st === o.status ? "selected" : ""}>${st}</option>`)
                .join("")}
            </select>
          </td>
        </tr>`;
    })
    .join("");
}

async function refreshAll() {
  const [summary, products, quotes, decisions, settings, orders, pnl, sysStatus] = await Promise.all([
    api("/api/dashboard/summary"),
    api("/api/products"),
    api("/api/quotes"),
    api("/api/decisions?limit=50"),
    api("/api/settings"),
    api("/api/orders?limit=200"),
    api("/api/pnl/summary"),
    api("/api/system/status"),
  ]);
  state.summary = summary;
  state.products = products;
  state.quotes = quotes;
  state.decisions = decisions;
  state.settings = settings;
  state.orders = orders;
  state.pnl = pnl;

  renderKPIs();
  renderTopOpportunities();
  renderProductsTable();
  renderLifecycleBoard();
  renderQuotesTable();
  renderPnL();
  renderDecisionsAndSettings();
  renderSystemStatus(sysStatus);
}

document.getElementById("order-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const payload = {
    product_id: Number(fd.get("product_id")),
    order_ref: String(fd.get("order_ref") || "").trim() || null,
    channel: String(fd.get("channel") || "direct_store"),
    quantity: Number(fd.get("quantity") || 1),
    unit_price: Number(fd.get("unit_price") || 0),
    unit_cost_total: Number(fd.get("unit_cost_total") || 0),
    platform_fee: Number(fd.get("platform_fee") || 0),
    payment_fee: Number(fd.get("payment_fee") || 0),
    ad_spend: Number(fd.get("ad_spend") || 0),
    other_cost: Number(fd.get("other_cost") || 0),
    status: String(fd.get("status") || "PLACED"),
  };
  try {
    await api("/api/orders", { method: "POST", body: JSON.stringify(payload) });
    e.target.reset();
    await refreshAll();
    showBanner("Order saved and actual P&L updated.");
  } catch (err) {
    showBanner(err.message, "error");
  }
});

document.getElementById("expense-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api("/api/expenses", {
      method: "POST",
      body: JSON.stringify({
        category: String(fd.get("category") || "other"),
        amount: Number(fd.get("amount")),
        currency: state.settings?.default_currency || "INR",
        description: String(fd.get("description") || "").trim(),
      }),
    });
    e.target.reset();
    await refreshAll();
    showBanner("Expense logged and actual P&L updated.");
  } catch (err) {
    showBanner(err.message, "error");
  }
});

document.addEventListener("change", async (e) => {
  const sel = e.target.closest("[data-order-status]");
  if (!sel) return;
  const orderId = Number(sel.dataset.orderStatus);
  try {
    await api(`/api/orders/${orderId}`, {
      method: "PATCH",
      body: JSON.stringify({ status: sel.value }),
    });
    await refreshAll();
    showBanner(`Order status updated to ${sel.value}.`);
  } catch (err) {
    showBanner(err.message, "error");
  }
});

// Live preview inside Add dialog
const addForm = document.getElementById("add-product-form");
function updateLivePreview() {
  const fd = new FormData(addForm);
  const num = (k) => Math.max(0, Number(fd.get(k) || 0));
  const cur = String(fd.get("currency") || "INR");
  const landed = num("cost") + num("shipping_cost") + num("customs_duty") + num("taxes");
  const sell = num("selling_price");
  const retProv = sell * (Math.min(100, num("return_rate_pct")) / 100);
  const total = landed + num("platform_fee") + num("payment_fee") + num("ad_cost") + retProv + num("other_cost");
  const profit = sell - total;
  const margin = sell > 0 ? (profit / sell) * 100 : 0;

  document.getElementById("prev-landed").textContent = money(landed, cur);
  document.getElementById("prev-total").textContent = money(total, cur);
  const pEl = document.getElementById("prev-profit");
  pEl.textContent = money(profit, cur);
  pEl.className = profit > 0 ? "text-good" : "text-bad";
  document.getElementById("prev-margin").textContent = `${margin.toFixed(1)}%`;
}
addForm.addEventListener("input", updateLivePreview);

// Add Dialog
const addDialog = document.getElementById("add-dialog");
document.getElementById("open-add-btn").addEventListener("click", () => {
  updateLivePreview();
  addDialog.showModal();
});
document.getElementById("close-add-dialog").addEventListener("click", () => addDialog.close());
document.getElementById("cancel-add-btn").addEventListener("click", () => addDialog.close());

addForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(addForm);
  const demandRaw = String(fd.get("demand_score") || "").trim();
  const payload = {
    name: String(fd.get("name") || "").trim(),
    category: String(fd.get("category") || "General").trim(),
    currency: String(fd.get("currency") || "INR"),
    business_model: String(fd.get("business_model") || "inventory_resale"),
    cost: Number(fd.get("cost") || 0),
    selling_price: Number(fd.get("selling_price") || 0),
    shipping_cost: Number(fd.get("shipping_cost") || 0),
    customs_duty: Number(fd.get("customs_duty") || 0),
    taxes: Number(fd.get("taxes") || 0),
    platform_fee: Number(fd.get("platform_fee") || 0),
    payment_fee: Number(fd.get("payment_fee") || 0),
    ad_cost: Number(fd.get("ad_cost") || 0),
    return_rate_pct: Number(fd.get("return_rate_pct") || 5),
    other_cost: Number(fd.get("other_cost") || 0),
    listings: Number(fd.get("listings") || 0),
    reviews: Number(fd.get("reviews") || 0),
    demand_score: demandRaw === "" ? null : Number(demandRaw),
  };
  try {
    await api("/api/products", { method: "POST", body: JSON.stringify(payload) });
    addDialog.close();
    addForm.reset();
    await refreshAll();
    showBanner(`Saved and evaluated "${payload.name}".`);
  } catch (err) {
    showBanner(err.message, "error");
  }
});

// CSV Dialog
const csvDialog = document.getElementById("csv-dialog");
document.getElementById("open-csv-btn").addEventListener("click", () => csvDialog.showModal());
document.getElementById("close-csv-dialog").addEventListener("click", () => csvDialog.close());
document.getElementById("cancel-csv-btn").addEventListener("click", () => csvDialog.close());

document.getElementById("csv-import-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = document.getElementById("csv-file-input").files[0];
  const text = document.getElementById("csv-text-input").value.trim();
  try {
    let result;
    if (file) {
      const form = new FormData();
      form.append("file", file);
      result = await api("/api/import/csv", { method: "POST", body: form });
    } else if (text) {
      result = await api("/api/import/csv", {
        method: "POST",
        headers: { "Content-Type": "text/csv" },
        body: text,
      });
    } else {
      throw new Error("Select a CSV file or paste CSV rows.");
    }
    csvDialog.close();
    await refreshAll();
    showBanner(
      `Imported ${result.imported_count} product(s) (${result.created_count} new, ${result.updated_count} updated, ${result.error_count} errors).`
    );
  } catch (err) {
    showBanner(err.message, "error");
  }
});

// Settings Form
document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({
        default_currency: document.getElementById("setting-currency").value,
        owner_spending_limit: Number(document.getElementById("setting-limit").value),
        min_margin_pct: Number(document.getElementById("setting-margin").value),
        auto_scan_enabled: document.getElementById("setting-autoscan").checked,
      }),
    });
    await refreshAll();
    showBanner("Guardrail settings saved.");
  } catch (err) {
    showBanner(err.message, "error");
  }
});

// Filters
document.getElementById("search-input").addEventListener("input", renderProductsTable);
document.getElementById("filter-decision").addEventListener("change", renderProductsTable);
document.getElementById("filter-stage").addEventListener("change", renderProductsTable);

// Product Detail Dialog
const detailDialog = document.getElementById("detail-dialog");
const detailBody = document.getElementById("detail-dialog-body");

async function openDetail(productId) {
  try {
    const p = await api(`/api/products/${productId}`);
    const ev = p.latest_evaluation;
    const econ = ev?.economics || {};
    const brief = ev?.brief || {};
    const cur = p.currency;

    detailBody.innerHTML = `
      <div class="dialog-head">
        <div>
          <h2 id="detail-dialog-title">${esc(p.name)}</h2>
          <span class="muted">${esc(p.category)} · Lifecycle: <strong>${esc(p.lifecycle_stage)}</strong> · Optimizations: ${p.optimization_attempts}</span>
        </div>
        <button type="button" class="icon-btn" id="close-detail-btn" aria-label="Close dialog">&times;</button>
      </div>

      ${ev ? `
      <div style="display:flex;flex-wrap:wrap;gap:0.5rem;align-items:center;margin-bottom:0.6rem;">
        <span class="badge badge-${esc(ev.decision)}">${esc(ev.decision)}</span>
        <strong>Score ${ev.total_score.toFixed(1)}/100</strong>
        <span class="muted">Confidence ${ev.confidence_score.toFixed(0)}%</span>
        <span class="badge badge-neutral">Model: ${esc(ev.business_model_recommended.replaceAll("_", " "))}</span>
      </div>
      <p style="margin:0.25rem 0 0.75rem;font-size:0.9rem;">${esc(brief.summary || "")}</p>

      <div class="detail-grid">
        <div class="detail-box">
          <h3>Unit Economics (${esc(cur)})</h3>
          <div class="kv"><span>Selling Price</span><strong>${esc(money(econ.selling_price, cur))}</strong></div>
          <div class="kv"><span>Unit Cost</span><span>${esc(money(econ.unit_cost, cur))}</span></div>
          <div class="kv"><span>Shipping + Customs + Tax</span><span>${esc(money((econ.shipping_cost || 0) + (econ.customs_duty || 0) + (econ.taxes || 0), cur))}</span></div>
          <div class="kv"><span><strong>Landed Cost</strong></span><strong>${esc(money(econ.landed_cost, cur))}</strong></div>
          <div class="kv"><span>Platform + Pay + Ads</span><span>${esc(money((econ.platform_fee || 0) + (econ.payment_fee || 0) + (econ.ad_cost || 0), cur))}</span></div>
          <div class="kv"><span>Return Provision (${econ.return_rate_pct}%)</span><span>${esc(money(econ.return_provision, cur))}</span></div>
          <div class="kv" style="border-top:1px solid var(--border);margin-top:0.25rem;padding-top:0.35rem;">
            <span><strong>Net Profit</strong></span>
            <strong class="${econ.net_profit > 0 ? "text-good" : "text-bad"}">${esc(money(econ.net_profit, cur))} (${econ.margin_pct}%)</strong>
          </div>
        </div>

        <div class="detail-box">
          <h3>Score Breakdown (Bounded 0–100)</h3>
          <div class="kv"><span>Profit (max 40)</span><strong>${ev.profit_score.toFixed(2)}</strong></div>
          <div class="kv"><span>Demand (max 25)</span><strong>${ev.demand_score_norm.toFixed(2)}</strong></div>
          <div class="kv"><span>Competition (max 20)</span><strong>${ev.competition_component.toFixed(2)}</strong></div>
          <div class="kv"><span>Supplier Bonus (max 15)</span><strong>${ev.supplier_bonus.toFixed(2)}</strong></div>
          <div class="kv"><span>Risk Penalty</span><strong class="${ev.risk_penalty > 0 ? "text-bad" : ""}">${ev.risk_penalty > 0 ? "-" : ""}${ev.risk_penalty.toFixed(2)}</strong></div>
          <div class="kv" style="border-top:1px solid var(--border);margin-top:0.25rem;padding-top:0.35rem;">
            <span><strong>Total Score</strong></span><strong>${ev.total_score.toFixed(2)}/100</strong>
          </div>
        </div>

        <div class="detail-box">
          <h3>Evidence &amp; Guardrails</h3>
          <ul class="reasons-list">
            ${(ev.decision_reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}
          </ul>
          <p class="muted" style="margin:0.5rem 0 0;font-size:0.75rem;">${esc(brief.memory_context || "")}</p>
        </div>
      </div>` : ""}

      <hr class="divider">
      <div class="two-col">
        <div>
          <h3 style="margin:0 0 0.45rem;font-size:0.95rem;">Owner Approval Gate</h3>
          <form id="decision-form" class="form-stack">
            <label>
              <span>Action</span>
              <select name="owner_action" id="owner-action-select">
                <option value="APPROVED">APPROVED (within spending limit)</option>
                <option value="REQUEST_OPTIMIZATION">REQUEST_OPTIMIZATION (move to WEAK)</option>
                <option value="REJECTED">REJECTED</option>
              </select>
            </label>
            <label>
              <span>Approved Test Budget (${esc(cur)}) — Limit: ${esc(money(state.settings?.owner_spending_limit || 0, state.settings?.default_currency || cur))}</span>
              <input type="number" step="0.01" min="0" name="approved_budget" value="0">
            </label>
            <label>
              <span>Decision Note</span>
              <input type="text" name="note" placeholder="Why approving / rejecting / optimizing">
            </label>
            <button type="submit" class="btn btn-primary">Record Owner Decision</button>
          </form>
        </div>

        <div>
          <h3 style="margin:0 0 0.45rem;font-size:0.95rem;">Lifecycle &amp; Optimization</h3>
          <form id="lifecycle-form" class="form-stack">
            <label>
              <span>Move Lifecycle Stage</span>
              <select name="target_stage">
                ${["TESTING", "GROWING", "STABLE", "WEAK", "REMOVE_CANDIDATE"]
                  .map((s) => `<option value="${s}" ${s === p.lifecycle_stage ? "selected" : ""}>${s}</option>`)
                  .join("")}
              </select>
            </label>
            <button type="submit" class="btn btn-secondary">Update Stage</button>
          </form>
          <form id="opt-form" class="form-stack">
            <label>
              <span>Log Optimization Attempt</span>
              <select name="action_type">
                <option value="price_test">Price Test</option>
                <option value="supplier_negotiation">Supplier Negotiation</option>
                <option value="listing_update">Listing Update</option>
                <option value="creative_refresh">Creative Refresh</option>
                <option value="audience_adjust">Audience Adjust</option>
                <option value="channel_switch">Channel Switch</option>
              </select>
            </label>
            <input type="text" name="hypothesis" placeholder="Hypothesis (e.g., negotiate -15% unit cost)" required>
            <button type="submit" class="btn btn-secondary">Log Optimization</button>
          </form>
        </div>
      </div>

      <hr class="divider">
      <div class="two-col">
        <div>
          <h3 style="margin:0 0 0.45rem;font-size:0.95rem;">Add Supplier Quote</h3>
          <form id="quote-form" class="form-grid">
            <label class="span-2"><span>Supplier Name *</span><input name="supplier_name" required placeholder="e.g., Surat Lights Wholesale"></label>
            <label><span>Type</span><select name="supplier_type"><option value="manufacturer">Manufacturer</option><option value="wholesaler">Wholesaler</option><option value="reseller">Reseller</option></select></label>
            <label><span>Country</span><input name="country" value="India"></label>
            <label><span>Unit Cost *</span><input type="number" step="0.01" min="0" name="unit_cost" required></label>
            <label><span>Ship / Unit</span><input type="number" step="0.01" min="0" name="shipping_per_unit" value="0"></label>
            <label><span>MOQ</span><input type="number" min="1" name="moq" value="25"></label>
            <label><span>Reliability (0–100)</span><input type="number" min="0" max="100" name="reliability_score" value="75"></label>
            <label class="checkbox-row span-2"><input type="checkbox" name="verified"><span>Verified supplier (checked reviews / sample / GST)</span></label>
            <button type="submit" class="btn btn-primary span-2">Save Quote &amp; Re-evaluate</button>
          </form>
        </div>

        <div>
          <h3 style="margin:0 0 0.45rem;font-size:0.95rem;">Saved Quotes (${p.quotes.length})</h3>
          ${p.quotes.length ? p.quotes.map((q) => `
            <div class="audit-item" style="margin-bottom:0.45rem;">
              <div style="display:flex;justify-content:space-between;">
                <strong>${esc(q.supplier_name)}</strong>
                <span class="badge ${q.verified ? "badge-SELL" : "badge-HOLD"}">${q.verified ? "Verified" : "Unverified"}</span>
              </div>
              <div class="muted">Landed: <strong>${esc(money(q.landed_cost, q.currency))}</strong> · MOQ ${q.moq} · Reliability ${q.reliability_score}/100</div>
            </div>`).join("") : `<p class="muted">No quotes attached yet.</p>`}
          <h3 style="margin:0.85rem 0 0.4rem;font-size:0.9rem;">Danger Zone</h3>
          <button type="button" class="btn btn-bad btn-sm" id="delete-product-btn">Delete Product</button>
        </div>
      </div>
    `;

    detailBody.querySelector("#close-detail-btn").addEventListener("click", () => detailDialog.close());

    detailBody.querySelector("#decision-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api(`/api/products/${productId}/decision`, {
          method: "POST",
          body: JSON.stringify({
            owner_action: fd.get("owner_action"),
            approved_budget: Number(fd.get("approved_budget") || 0),
            note: String(fd.get("note") || ""),
          }),
        });
        await refreshAll();
        await openDetail(productId);
        showBanner("Owner decision recorded.");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    detailBody.querySelector("#lifecycle-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api(`/api/products/${productId}/lifecycle`, {
          method: "POST",
          body: JSON.stringify({ target_stage: fd.get("target_stage") }),
        });
        await refreshAll();
        await openDetail(productId);
        showBanner("Lifecycle stage updated.");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    detailBody.querySelector("#opt-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api(`/api/products/${productId}/optimizations`, {
          method: "POST",
          body: JSON.stringify({
            action_type: fd.get("action_type"),
            hypothesis: String(fd.get("hypothesis") || ""),
          }),
        });
        await refreshAll();
        await openDetail(productId);
        showBanner("Optimization attempt logged.");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    detailBody.querySelector("#quote-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api(`/api/products/${productId}/quotes`, {
          method: "POST",
          body: JSON.stringify({
            supplier_name: String(fd.get("supplier_name") || "").trim(),
            supplier_type: fd.get("supplier_type"),
            country: String(fd.get("country") || "India").trim(),
            unit_cost: Number(fd.get("unit_cost") || 0),
            shipping_per_unit: Number(fd.get("shipping_per_unit") || 0),
            moq: Number(fd.get("moq") || 1),
            reliability_score: Number(fd.get("reliability_score") || 50),
            currency: p.currency,
            verified: Boolean(fd.get("verified")),
          }),
        });
        await refreshAll();
        await openDetail(productId);
        showBanner("Supplier quote added and product re-evaluated.");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    detailBody.querySelector("#delete-product-btn").addEventListener("click", async () => {
      if (!confirm(`Delete "${p.name}" and its quotes/history?`)) return;
      try {
        await api(`/api/products/${productId}`, { method: "DELETE" });
        detailDialog.close();
        await refreshAll();
        showBanner(`Deleted "${p.name}".`);
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    if (!detailDialog.open) detailDialog.showModal();
  } catch (err) {
    showBanner(err.message, "error");
  }
}

document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-open-detail]");
  if (btn) openDetail(Number(btn.dataset.openDetail));
});

refreshAll().catch((err) => showBanner(`Failed to load dashboard: ${err.message}`, "error"));
