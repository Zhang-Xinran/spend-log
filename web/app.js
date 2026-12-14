"use strict";

// ---------- small helpers ----------

const $ = (sel, el = document) => el.querySelector(sel);
const view = $("#view");
const sheet = $("#sheet");

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const money = (n) => usd.format(n);

// Dates are handled as local YYYY-MM-DD strings (toISOString would use UTC).
const iso = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const parse = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parse(s); d.setDate(d.getDate() + n); return iso(d); };
const today = () => iso(new Date());

function dayLabel(s) {
  if (s === today()) return "Today";
  if (s === addDays(today(), -1)) return "Yesterday";
  return parse(s).toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" });
}
const shortDate = (s) => parse(s).toLocaleDateString("en-US", { month: "short", day: "numeric" });

const COLORS = {
  "Food & Drink": "#e07a3f",
  "Groceries": "#6aa84f",
  "Shopping": "#c2569b",
  "Transport": "#3d85c6",
  "Travel": "#0f9fb0",
  "Bills & Rent": "#7a5cc2",
  "Health": "#d64545",
  "Personal Care": "#e3a6c0",
  "Entertainment": "#f1b72f",
  "Home": "#8c6d4f",
  "Services": "#5f7c8a",
  "Fees": "#9e9e9e",
  "Gifts & Donations": "#e06666",
  "Other": "#a0a0a0",
  "Income": "#1f7a5a",
  "Transfer": "#9e9e9e",
  "Card Payment": "#9e9e9e",
};
const color = (c) => COLORS[c] || "#a0a0a0";

// ---------- API ----------

let status = null;

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json" },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && !path.startsWith("/api/login")) {
    await signIn();
    return api(path, opts);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

// ---------- navigation ----------

const state = { tab: "day", day: today(), period: "month", iperiod: "month" };
const TITLES = { day: "Spending", days: "History", cats: "Categories", income: "Income", wish: "Wishlist", banks: "Banks" };

document.querySelectorAll(".tabs button").forEach((b) =>
  b.addEventListener("click", () => go(b.dataset.tab))
);
$("#add").addEventListener("click", () => (state.tab === "wish" ? openWishForm() : openAdd()));

function go(tab, extra = {}) {
  Object.assign(state, { tab }, extra);
  document.querySelectorAll(".tabs button").forEach((b) =>
    b.classList.toggle("active", b.dataset.tab === tab)
  );
  $("#title").textContent = TITLES[tab];
  $("#add").setAttribute("aria-label", tab === "wish" ? "Add to wishlist" : "Add a cash expense");
  render();
}

async function render() {
  const fn = { day: renderDay, days: renderDays, cats: renderCats, income: renderIncome, wish: renderWish, banks: renderBanks }[state.tab];
  try {
    await fn();
  } catch (e) {
    view.innerHTML = `<div class="notice err">${esc(e.message)}</div>`;
  }
}

// ---------- shared pieces ----------

function categoryStack(cats, total) {
  if (!cats.length) return "";
  const bars = cats
    .map((c) => `<span style="width:${(c.total / total) * 100}%;background:${color(c.category)}"></span>`)
    .join("");
  const legend = cats
    .map((c) => `<span><i class="dot" style="background:${color(c.category)}"></i>${esc(c.category)} ${money(c.total)}</span>`)
    .join("");
  return `<div class="stack">${bars}</div><div class="legend">${legend}</div>`;
}

function txList(txs, { showDate = false } = {}) {
  if (!txs.length) return `<div class="empty">No transactions</div>`;
  const items = txs.map((t) => {
    const cls = !t.is_spending ? (t.amount < 0 ? "in" : "off") : t.amount < 0 ? "in" : "";
    const amt = t.amount < 0 ? `+${money(-t.amount)}` : money(t.amount);
    const sub = [showDate ? shortDate(t.date) : null, t.category, t.account].filter(Boolean).join(" · ");
    const tags =
      (t.pending ? `<span class="tag">pending</span>` : "") +
      (!t.is_spending ? `<span class="tag">not counted</span>` : "");
    return `<li><button class="row" data-id="${esc(t.id)}">
        <span class="ico" style="background:${color(t.category)}">${esc(t.name.trim()[0] || "?")}</span>
        <span class="main"><div class="name">${esc(t.name)}${tags}</div>
        <div class="sub">${esc(sub)}${t.note ? " · " + esc(t.note) : ""}</div></span>
        <span class="amt ${cls}">${amt}</span></button></li>`;
  });
  return `<ul class="list">${items.join("")}</ul>`;
}

function bindTxRows(root, txs, onChange) {
  root.querySelectorAll(".row[data-id]").forEach((el) =>
    el.addEventListener("click", () => openEdit(txs.find((t) => t.id === el.dataset.id), onChange))
  );
}

// ---------- Day ----------

async function renderDay() {
  const d = state.day;
  const [sum, txs] = await Promise.all([
    api(`/api/summary?start=${d}&end=${d}`),
    api(`/api/transactions?start=${d}&end=${d}`),
  ]);
  const spentCount = txs.filter((t) => t.is_spending).length;
  view.innerHTML = `
    <div class="card">
      <div class="daynav">
        <button id="prev" aria-label="Previous day">‹</button>
        <div class="label">
          <div class="muted small">${esc(dayLabel(d))}</div>
          <div class="big">${money(sum.total)}</div>
          <div class="muted small">${spentCount} purchase${spentCount === 1 ? "" : "s"}</div>
        </div>
        <button id="next" aria-label="Next day" ${d >= today() ? "disabled" : ""}>›</button>
      </div>
      ${categoryStack(sum.by_category, sum.total)}
    </div>
    <div class="card">${txList(txs)}</div>`;
  $("#prev").onclick = () => go("day", { day: addDays(d, -1) });
  $("#next").onclick = () => go("day", { day: addDays(d, 1) });
  bindTxRows(view, txs, render);
}

// ---------- History ----------

async function renderDays() {
  const end = today();
  const start = addDays(end, -29);
  const sum = await api(`/api/summary?start=${start}&end=${end}`);
  const max = Math.max(...sum.by_day.map((x) => x.total), 1);
  const week = sum.by_day.slice(-7).reduce((a, x) => a + x.total, 0);

  const bars = sum.by_day
    .map((x) => {
      const h = Math.max((x.total / max) * 100, 1.5);
      const cls = (x.total <= 0 ? " zero" : "") + (x.date === end ? " today" : "");
      return `<button data-day="${x.date}" aria-label="${shortDate(x.date)}: ${money(x.total)}"><span class="bar${cls}" style="height:${h}%"></span></button>`;
    })
    .join("");

  const rows = [...sum.by_day]
    .reverse()
    .map((x) => `<li><button class="row" data-day="${x.date}">
        <span class="main"><div class="name">${esc(dayLabel(x.date))}</div>
        <div class="sub">${parse(x.date).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}</div></span>
        <span class="amt ${x.total <= 0 ? "off" : ""}">${money(x.total)}</span></button></li>`)
    .join("");

  view.innerHTML = `
    <div class="card">
      <div class="muted small">Last 30 days</div>
      <div class="big">${money(sum.total)}</div>
      <div class="muted small">${money(sum.total / 30)} a day on average · ${money(week)} in the last 7 days</div>
      <div class="chart">${bars}</div>
      <div class="axis"><span>${shortDate(start)}</span><span>Today</span></div>
    </div>
    <div class="section-title">Each day</div>
    <div class="card"><ul class="list">${rows}</ul></div>`;

  view.querySelectorAll("[data-day]").forEach((el) =>
    el.addEventListener("click", () => go("day", { day: el.dataset.day }))
  );
}

// ---------- Categories ----------

function periodRange(p) {
  const now = new Date();
  if (p === "week") {
    const d = new Date(now);
    d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); // back to Monday
    return [iso(d), iso(now), "This week"];
  }
  if (p === "month") return [iso(new Date(now.getFullYear(), now.getMonth(), 1)), iso(now), "This month"];
  const first = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const last = new Date(now.getFullYear(), now.getMonth(), 0);
  return [iso(first), iso(last), first.toLocaleDateString("en-US", { month: "long" })];
}

async function renderCats() {
  const [start, end, label] = periodRange(state.period);
  const sum = await api(`/api/summary?start=${start}&end=${end}`);
  const max = Math.max(...sum.by_category.map((c) => c.total), 1);

  const rows = sum.by_category
    .map((c) => `<button class="catrow" data-cat="${esc(c.category)}">
        <div class="top"><span><i class="dot" style="background:${color(c.category)}"></i>${esc(c.category)}
          <span class="muted small">· ${c.count}</span></span>
          <span><b>${money(c.total)}</b> <span class="muted small">${Math.round((c.total / sum.total) * 100)}%</span></span></div>
        <div class="meter"><span style="width:${(c.total / max) * 100}%;background:${color(c.category)}"></span></div>
      </button>`)
    .join("");

  view.innerHTML = `
    <div class="seg">
      ${[["week", "This week"], ["month", "This month"], ["last", "Last month"]]
        .map(([k, l]) => `<button data-p="${k}" class="${state.period === k ? "on" : ""}">${l}</button>`)
        .join("")}
    </div>
    <div class="card">
      <div class="muted small">${esc(label)} · ${shortDate(start)} – ${shortDate(end)}</div>
      <div class="big">${money(sum.total)}</div>
      ${categoryStack(sum.by_category, sum.total)}
    </div>
    <div class="card">${rows || `<div class="empty">No spending yet</div>`}</div>`;

  view.querySelectorAll("[data-p]").forEach((b) => (b.onclick = () => go("cats", { period: b.dataset.p })));
  view.querySelectorAll("[data-cat]").forEach((b) =>
    (b.onclick = () => openCategory(b.dataset.cat, start, end, label))
  );
}

async function openCategory(cat, start, end, label) {
  const txs = await api(`/api/transactions?start=${start}&end=${end}&category=${encodeURIComponent(cat)}`);
  const total = txs.filter((t) => t.is_spending).reduce((a, t) => a + t.amount, 0);
  showSheet(`
    <h2>${esc(cat)}</h2>
    <div class="muted small">${esc(label)} · ${money(total)}</div>
    <div style="margin-top:10px">${txList(txs, { showDate: true })}</div>
    <div class="actions"><button class="btn ghost" data-close>Done</button></div>`);
  bindTxRows(sheet, txs, render);
}

// ---------- Income ----------

function incomeRange(p) {
  const now = new Date();
  if (p === "year") return [iso(new Date(now.getFullYear(), 0, 1)), iso(now), String(now.getFullYear())];
  return periodRange(p);
}

async function renderIncome() {
  const [start, end, label] = incomeRange(state.iperiod);
  const inc = await api(`/api/income?start=${start}&end=${end}`);
  const maxSrc = Math.max(...inc.by_source.map((s) => s.total), 1);
  const maxMonth = Math.max(...inc.by_month.flatMap((m) => [m.income, m.spent]), 1);
  const left = inc.left_over;

  const months = inc.by_month
    .map((m) => {
      const name = parse(m.month + "-01").toLocaleDateString("en-US", { month: "short" });
      return `<div class="mcol" aria-label="${name}: earned ${money(m.income)}, spent ${money(m.spent)}">
          <div class="mbars"><span class="mbar in" style="height:${Math.max((m.income / maxMonth) * 100, 1)}%"></span>
          <span class="mbar out" style="height:${Math.max((m.spent / maxMonth) * 100, 1)}%"></span></div>
          <div class="mlabel">${name[0]}</div></div>`;
    })
    .join("");

  const sources = inc.by_source
    .map((s) => `<button class="catrow" data-src="${esc(s.source)}">
        <div class="top"><span>${esc(s.source)} <span class="muted small">· ${s.count}</span></span>
          <span><b class="in">+${money(s.total)}</b></span></div>
        <div class="meter"><span style="width:${(s.total / maxSrc) * 100}%;background:var(--income)"></span></div>
      </button>`)
    .join("");

  view.innerHTML = `
    <div class="seg">
      ${[["month", "This month"], ["last", "Last month"], ["year", "This year"]]
        .map(([k, l]) => `<button data-p="${k}" class="${state.iperiod === k ? "on" : ""}">${l}</button>`)
        .join("")}
    </div>
    <div class="card">
      <div class="muted small">${esc(label)} · ${shortDate(start)} – ${shortDate(end)}</div>
      <div class="big in">+${money(inc.total)}</div>
      <div class="muted small">Spent ${money(inc.spent)} ·
        ${left >= 0 ? `<b class="in">${money(left)} left over</b>` : `<b class="over">${money(-left)} more spent than earned</b>`}</div>
    </div>
    <div class="card">
      <div class="muted small">Last 12 months</div>
      <div class="mchart">${months}</div>
      <div class="legend"><span><i class="dot" style="background:var(--income)"></i>Earned</span>
        <span><i class="dot" style="background:var(--muted)"></i>Spent</span></div>
    </div>
    <div class="section-title">Where it came from</div>
    <div class="card">${sources || `<div class="empty">No income in this period</div>`}</div>
    ${inc.other_in.length ? `
      <div class="section-title">Other money in · not counted</div>
      <div class="card">
        <p class="muted small" style="margin:0 0 8px">${money(inc.other_in_total)} came in from outside your connected
          accounts, such as Zelle from a friend. Moves between your own accounts are left out.
          Tap one and set its category to Income to count it.</p>
        ${txList(inc.other_in, { showDate: true })}
      </div>` : ""}`;

  view.querySelectorAll("[data-p]").forEach((b) => (b.onclick = () => go("income", { iperiod: b.dataset.p })));
  view.querySelectorAll("[data-src]").forEach((b) =>
    (b.onclick = () => {
      const txs = inc.transactions.filter((t) => t.source === b.dataset.src);
      const total = txs.reduce((a, t) => a - t.amount, 0);
      showSheet(`
        <h2>${esc(b.dataset.src)}</h2>
        <div class="muted small">${esc(label)} · +${money(total)}</div>
        <div style="margin-top:10px">${txList(txs, { showDate: true })}</div>
        <div class="actions"><button class="btn ghost" data-close>Done</button></div>`);
      bindTxRows(sheet, txs, render);
    })
  );
  bindTxRows(view, inc.other_in, render);
}

// ---------- Wishlist ----------

const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return ""; } };
const daysSince = (s) => Math.round((parse(today()) - parse(s)) / 86400000);
const listed = (s) => { const n = daysSince(s); return n === 0 ? "added today" : `${n} day${n === 1 ? "" : "s"} waiting`; };
const ago = (n) => (n === 0 ? "today" : n === 1 ? "1 day" : `${n} days`);

function wishThumb(w, cls = "thumb") {
  return w.image
    ? `<img class="${cls}" src="${esc(w.image)}" alt="" referrerpolicy="no-referrer" loading="lazy">`
    : `<span class="${cls} none">${esc(w.name.trim()[0] || "?")}</span>`;
}

async function renderWish() {
  const data = await api("/api/wishlist");
  const want = data.items.filter((w) => !w.bought);
  const got = data.items.filter((w) => w.bought);
  const left = data.left_over;
  const unpriced = want.filter((w) => w.price == null).length;

  const row = (w) => `<li><button class="row" data-wish="${w.id}">
      ${wishThumb(w)}
      <span class="main"><div class="name">${esc(w.name)}</div>
      <div class="sub">${esc([host(w.url), w.bought ? `bought ${shortDate(w.bought)}` : listed(w.added)]
        .filter(Boolean).join(" · "))}</div></span>
      <span class="amt ${w.bought ? "off" : ""}">${w.price != null ? money(w.price) : "–"}</span></button></li>`;

  view.innerHTML = `
    <div class="card">
      <div class="muted small">${want.length} thing${want.length === 1 ? "" : "s"} you want${unpriced ? ` · ${unpriced} without a price` : ""}</div>
      <div class="big">${money(data.total)}</div>
      <div class="muted small">This month so far:
        ${left >= 0 ? `<b class="in">${money(left)} left over</b>` : `<b class="over">${money(-left)} more spent than earned</b>`}</div>
    </div>
    <div class="card">${want.length ? `<ul class="list">${want.map(row).join("")}</ul>`
      : `<div class="empty">Nothing here yet.<br>Tap + and paste a link to something you want.</div>`}</div>
    ${got.length ? `<div class="section-title">Got it</div>
      <div class="card"><ul class="list">${got.map(row).join("")}</ul></div>` : ""}`;

  view.querySelectorAll("[data-wish]").forEach((b) =>
    (b.onclick = () => openWish(data.items.find((w) => w.id === Number(b.dataset.wish)), left))
  );
}

function openWish(w, left) {
  const fit = w.price != null && !w.bought && left > 0
    ? (w.price <= left
      ? `Uses ${Math.max(1, Math.round((w.price / left) * 100))}% of this month's ${money(left)} left over.`
      : `Costs ${money(w.price - left)} more than this month's ${money(left)} left over.`)
    : "";
  showSheet(`
    ${w.image ? wishThumb(w, "hero") : ""}
    <h2>${esc(w.name)}</h2>
    <div class="muted small">${w.price != null ? money(w.price) + " · " : ""}${
      w.bought ? `Bought ${shortDate(w.bought)}` : `Added ${shortDate(w.added)}, ${ago(daysSince(w.added))} ago`}</div>
    ${fit ? `<p class="small">${fit}</p>` : ""}
    ${w.note ? `<p class="small">${esc(w.note)}</p>` : ""}
    <div class="actions">
      ${w.url ? `<a class="btn" href="${esc(w.url)}" target="_blank" rel="noopener noreferrer">Open on ${esc(host(w.url))}</a>` : ""}
      <button class="btn ghost" id="wbought">${w.bought ? "Move back to wishlist" : "I bought it"}</button>
      <button class="btn ghost" id="wedit">Edit</button>
      <button class="btn danger" id="wdel">Delete</button>
    </div>`);
  $("#wbought").onclick = async () => {
    await api(`/api/wishlist/${w.id}/bought`, { method: "POST", body: { bought: !w.bought } });
    sheet.close();
    render();
  };
  $("#wedit").onclick = () => openWishForm(w);
  $("#wdel").onclick = async () => {
    if (!confirm(`Delete "${w.name}" from your wishlist?`)) return;
    await api(`/api/wishlist/${w.id}`, { method: "DELETE" });
    sheet.close();
    render();
  };
}

function openWishForm(w = null) {
  let image = w?.image || null;
  showSheet(`
    <form id="wishform">
      <h2>${w ? "Edit" : "Add to wishlist"}</h2>
      <label class="field">Link
        <input name="url" type="url" inputmode="url" placeholder="Paste a link" value="${esc(w?.url || "")}" autocomplete="off"></label>
      <p class="muted small" id="wstatus" role="status"></p>
      <div id="wimg">${image ? wishThumb({ image, name: "" }, "hero") : ""}</div>
      <label class="field">Name
        <input name="name" required maxlength="200" value="${esc(w?.name || "")}" autocomplete="off"></label>
      <label class="field">Price (USD)
        <input name="price" inputmode="decimal" placeholder="Optional" value="${w?.price ?? ""}" autocomplete="off"></label>
      <label class="field">Note (optional)
        <input name="note" maxlength="500" placeholder="Size, color…" value="${esc(w?.note || "")}" autocomplete="off"></label>
      <div class="actions">
        <button class="btn" type="submit">Save</button>
        <button class="btn ghost" type="button" data-close>Cancel</button>
      </div>
    </form>`);
  const form = $("#wishform");
  const msg = $("#wstatus");
  let looked = w?.url || "";

  async function lookUp() {
    const url = form.url.value.trim();
    if (!/^https?:\/\/\S+$/i.test(url) || url === looked) return;
    looked = url;
    msg.textContent = "Looking up the page…";
    try {
      const p = await api("/api/wishlist/preview", { method: "POST", body: { url } });
      if (form.url.value.trim() !== url) return; // changed while we waited
      if (p.name && !form.name.value) form.name.value = p.name;
      if (p.price != null && !form.price.value) form.price.value = p.price.toFixed(2);
      if (p.image) {
        image = p.image;
        $("#wimg").innerHTML = wishThumb({ image, name: "" }, "hero");
      }
      msg.textContent = p.name || p.price != null ? "" : "Couldn't read this page. Type the name and price yourself.";
    } catch (e) {
      msg.textContent = `${e.message}. Type the name and price yourself.`;
    }
  }
  form.url.addEventListener("change", lookUp);
  form.url.addEventListener("paste", () => setTimeout(lookUp, 0));
  if (!w) setTimeout(() => form.url.focus(), 50);

  form.onsubmit = async (e) => {
    e.preventDefault();
    const raw = form.price.value.replace(/[$,\s]/g, "");
    const price = raw ? parseFloat(raw) : null;
    if (raw && !(price >= 0)) return alert("Enter a price like 49.99, or leave it empty.");
    const body = { url: form.url.value.trim() || null, name: form.name.value.trim(), price, image, note: form.note.value };
    try {
      await api(w ? `/api/wishlist/${w.id}` : "/api/wishlist", { method: w ? "PUT" : "POST", body });
      sheet.close();
      render();
    } catch (err) {
      alert(err.message);
    }
  };
}

// ---------- Banks ----------

async function renderBanks() {
  status = await api("/api/status");
  const items = await api("/api/accounts");
  const demo = status.mode === "demo";
  const last = status.last_synced ? new Date(status.last_synced).toLocaleString() : "never";

  const cards = items
    .map((it) => `<div class="card">
        <div class="top" style="display:flex;justify-content:space-between;gap:8px">
          <b>${esc(it.institution)}</b>
          ${it.demo ? `<span class="badge">sample</span>` : ""}
        </div>
        <ul class="list" style="margin-top:6px">${it.accounts
          .map((a) => `<li><div class="row" style="cursor:default"><span class="main">
              <div class="name">${esc(a.name)}</div>
              <div class="sub">${esc(a.subtype || a.type || "")}${a.mask ? " ···" + esc(a.mask) : ""}</div></span></div></li>`)
          .join("")}</ul>
        <button class="btn danger" data-remove="${esc(it.id)}" data-name="${esc(it.institution)}">
          ${it.demo ? "Remove sample data" : "Disconnect"}</button>
      </div>`)
    .join("");

  view.innerHTML = `
    ${demo ? `<div class="notice"><b>Demo mode.</b> You're seeing sample spending. To connect your real banks,
      add your Plaid keys to the <code>.env</code> file on the computer running Spend Log, then restart it.</div>` : ""}
    ${cards || `<div class="card empty">No banks connected yet</div>`}
    <button class="btn" id="connect" ${demo ? "disabled" : ""}>Connect a bank</button>
    ${demo ? "" : `<button class="btn ghost" id="sync">Sync now</button>
      <p class="muted small center">Syncs automatically every morning. Last synced: ${esc(last)}</p>`}
    ${status.login_required ? `<button class="btn ghost" id="signout">Sign out</button>` : ""}`;

  const out = $("#signout");
  if (out) out.onclick = async () => {
    await api("/api/logout", { method: "POST" });
    location.reload();
  };

  $("#connect").onclick = connectBank;
  const syncBtn = $("#sync");
  if (syncBtn) syncBtn.onclick = () => runSync(syncBtn);
  view.querySelectorAll("[data-remove]").forEach((b) =>
    (b.onclick = async () => {
      if (!confirm(`Remove ${b.dataset.name} and its transactions from Spend Log?`)) return;
      await api(`/api/items/${encodeURIComponent(b.dataset.remove)}`, { method: "DELETE" });
      render();
    })
  );
}

async function runSync(btn) {
  btn.disabled = true;
  btn.textContent = "Syncing…";
  try {
    const r = await api("/api/sync", { method: "POST" });
    const errs = r.errors.map((e) => `${e.institution}: ${e.message}`).join("\n");
    alert(`${r.new} new transaction${r.new === 1 ? "" : "s"}.` + (errs ? `\n\nProblems:\n${errs}` : ""));
  } catch (e) {
    alert(e.message);
  }
  render();
}

function loadPlaidScript() {
  if (window.Plaid) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://cdn.plaid.com/link/v2/stable/link-initialize.js";
    s.onload = resolve;
    s.onerror = () => reject(new Error("Couldn't load Plaid. Check your internet connection."));
    document.head.appendChild(s);
  });
}

async function connectBank() {
  const btn = $("#connect");
  btn.disabled = true;
  try {
    await loadPlaidScript();
    const { link_token } = await api("/api/link/token", { method: "POST" });
    openLink(link_token);
  } catch (e) {
    alert(e.message);
    btn.disabled = false;
  }
}

// Chase, Bank of America and some other banks sign you in on their own site and
// then send you back to this page with ?oauth_state_id=…. Plaid Link must then
// be reopened with the same link token to finish connecting.
const LINK_TOKEN = "plaid_link_token";

function openLink(token, receivedRedirectUri) {
  localStorage.setItem(LINK_TOKEN, token);
  const done = () => localStorage.removeItem(LINK_TOKEN);
  const handler = window.Plaid.create({
    token,
    ...(receivedRedirectUri ? { receivedRedirectUri } : {}),
    onSuccess: async (public_token, metadata) => {
      done();
      view.innerHTML = `<div class="card empty">Connecting ${esc(metadata.institution?.name || "your bank")}…</div>`;
      try {
        await api("/api/link/exchange", {
          method: "POST",
          body: { public_token, institution: metadata.institution?.name },
        });
      } catch (e) {
        alert(e.message);
      }
      render();
    },
    onExit: () => {
      done();
      render();
    },
  });
  handler.open();
}

async function resumeBankSignIn() {
  if (!new URLSearchParams(location.search).has("oauth_state_id")) return false;
  const redirect = location.href;
  history.replaceState(null, "", "/#banks");
  const token = localStorage.getItem(LINK_TOKEN);
  if (!token) {
    alert("The bank sign-in came back to a different browser than the one it started in. " +
      "Please connect this bank again from Safari, not from the home-screen app.");
    return false;
  }
  try {
    await loadPlaidScript();
    go("banks");
    openLink(token, redirect);
  } catch (e) {
    alert(e.message);
  }
  return true;
}

// ---------- sheets ----------

function showSheet(html) {
  sheet.innerHTML = html;
  sheet.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => sheet.close()));
  if (!sheet.open) sheet.showModal();
}
sheet.addEventListener("click", (e) => { if (e.target === sheet) sheet.close(); }); // tap outside

function chips(selected, list) {
  return `<div class="chips">${list
    .map((c) => `<button type="button" class="chip ${c === selected ? "on" : ""}" data-chip="${esc(c)}">
      <i class="dot" style="background:${color(c)}"></i>${esc(c)}</button>`)
    .join("")}</div>`;
}

function bindChips(root) {
  let value = $(".chip.on", root)?.dataset.chip;
  root.querySelectorAll("[data-chip]").forEach((b) =>
    (b.onclick = () => {
      root.querySelectorAll(".chip").forEach((x) => x.classList.remove("on"));
      b.classList.add("on");
      value = b.dataset.chip;
    })
  );
  return () => value;
}

function openAdd() {
  const date = state.tab === "day" ? state.day : today();
  showSheet(`
    <form id="addform">
      <h2>Add cash spending</h2>
      <div class="muted small">For purchases your banks won't see.</div>
      <label class="field">Amount (USD)
        <input name="amount" inputmode="decimal" placeholder="0.00" required autocomplete="off"></label>
      <label class="field">What for
        <input name="name" placeholder="e.g. Farmers market" required maxlength="100" autocomplete="off"></label>
      <div class="field" style="margin-top:14px"><span class="muted small" style="font-weight:600">Category</span>
        ${chips("Food & Drink", status.categories)}</div>
      <label class="field">Date <input name="date" type="date" value="${date}" max="${today()}" required></label>
      <label class="field">Note (optional) <input name="note" maxlength="200" autocomplete="off"></label>
      <div class="actions">
        <button class="btn" type="submit">Save</button>
        <button class="btn ghost" type="button" data-close>Cancel</button>
      </div>
    </form>`);
  const getCat = bindChips(sheet);
  $("#addform").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const amount = parseFloat(String(f.get("amount")).replace(/[$,\s]/g, ""));
    if (!(amount > 0)) return alert("Enter an amount above zero.");
    try {
      await api("/api/transactions", {
        method: "POST",
        body: { amount, name: f.get("name").trim(), category: getCat(), date: f.get("date"), note: f.get("note") || null },
      });
      sheet.close();
      go("day", { day: f.get("date") });
    } catch (err) {
      alert(err.message);
    }
  };
}

function openEdit(t, onChange) {
  const amt = t.amount < 0 ? `+${money(-t.amount)}` : money(t.amount);
  showSheet(`
    <form id="editform">
      <h2>${esc(t.name)}</h2>
      <div class="muted small">${amt} · ${esc(dayLabel(t.date))} · ${esc(t.account)}${t.pending ? " · pending" : ""}</div>
      ${t.description && t.description !== t.name ? `<div class="muted small">${esc(t.description)}</div>` : ""}
      <div class="field" style="margin-top:14px"><span class="muted small" style="font-weight:600">Category</span>
        ${chips(t.category, status.all_categories)}</div>
      <p class="muted small">Income, Transfer and Card Payment aren't counted as spending.</p>
      <label class="field">Note <input name="note" value="${esc(t.note || "")}" maxlength="200" autocomplete="off"></label>
      <div class="actions">
        <button class="btn" type="submit">Save</button>
        ${t.manual ? `<button class="btn danger" type="button" id="del">Delete</button>` : ""}
        <button class="btn ghost" type="button" data-close>Cancel</button>
      </div>
    </form>`);
  const getCat = bindChips(sheet);
  $("#editform").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/transactions/${encodeURIComponent(t.id)}`, {
        method: "PATCH",
        body: { category: getCat(), note: new FormData(e.target).get("note") },
      });
      sheet.close();
      onChange();
    } catch (err) {
      alert(err.message);
    }
  };
  const del = $("#del");
  if (del) del.onclick = async () => {
    if (!confirm("Delete this entry?")) return;
    await api(`/api/transactions/${encodeURIComponent(t.id)}`, { method: "DELETE" });
    sheet.close();
    onChange();
  };
}

// Several requests can hit 401 at once; they all wait for the same sign-in.
let signingIn = null;

function signIn() {
  signingIn ||= new Promise((resolve) => {
    showSheet(`
      <form id="loginform">
        <h2>Sign in</h2>
        <input type="text" name="username" value="Spend Log" autocomplete="username" hidden>
        <label class="field">Password <input name="p" type="password" required autocomplete="current-password"></label>
        <p class="muted small" id="loginerr" role="alert"></p>
        <div class="actions"><button class="btn" type="submit">Sign in</button></div>
      </form>`);
    sheet.oncancel = (e) => e.preventDefault(); // can't dismiss without signing in
    $("#loginform").onsubmit = async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector("button");
      btn.disabled = true;
      try {
        await api("/api/login", { method: "POST", body: { password: new FormData(e.target).get("p") } });
        sheet.oncancel = null;
        sheet.close();
        signingIn = null;
        resolve();
      } catch (err) {
        $("#loginerr").textContent = err.message;
        btn.disabled = false;
      }
    };
  });
  return signingIn;
}

// ---------- start ----------

(async function start() {
  status = await api("/api/status");
  if (status.mode !== "production") {
    const badge = $("#mode");
    badge.textContent = status.mode === "demo" ? "Demo" : "Sandbox";
    badge.hidden = false;
  }
  if (await resumeBankSignIn()) return;
  const tab = location.hash.slice(1);
  go(tab in TITLES ? tab : "day");
})();

if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}
