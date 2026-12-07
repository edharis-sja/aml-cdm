/* CDM Manager – vanilla JS single page app */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const h = (tag, attrs, ...kids) => {
  const e = document.createElement(tag);
  for (const [n, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (n === "class") e.className = v;
    else if (n.startsWith("on")) e.addEventListener(n.slice(2), v);
    else if (n === "value") e.value = v;
    else if (n === "checked") e.checked = !!v;
    else if (n === "style" && typeof v === "object") Object.assign(e.style, v);
    else e.setAttribute(n, v === true ? "" : v);
  }
  for (const c of kids.flat(Infinity)) { if (c == null || c === false) continue; e.append(c.nodeType ? c : document.createTextNode(String(c))); }
  return e;
};
const fmt = n => (n == null ? "—" : Number(n).toLocaleString("en-GB"));
const eur = n => (n == null ? "—" : "€" + Number(n).toLocaleString("en-GB", { maximumFractionDigits: 0 }));
async function api(path, opts = {}) {
  const o = { ...opts, headers: { "Content-Type": "application/json", ...(opts.headers || {}) } };
  if (o.body && typeof o.body !== "string") o.body = JSON.stringify(o.body);
  const r = await fetch(path, o);
  let data = null; try { data = await r.json(); } catch { }
  return { ok: r.ok, status: r.status, data };
}
function toast(msg, bad) { const t = h("div", { class: "toast" + (bad ? " bad" : "") }, msg); $("#toasts").append(t); setTimeout(() => t.remove(), 4200); }
function chip(text, cls = "", extra = {}) { return h("span", { class: "chip " + cls, ...extra }, text); }
function copy(text) { navigator.clipboard?.writeText(text).then(() => toast("Copied"), () => toast("Copy failed", true)); }

let M = {};            // tables by name
let MODEL = null;
const CATS = ["Core Model", "Module Table", "Reference data"];
const CAT_LABEL = { "Core Model": "Core model", "Module Table": "Module tables", "Reference data": "Reference data" };

async function loadModel() {
  const r = await api("/api/model"); MODEL = r.data; M = {};
  for (const t of MODEL.tables) { t.cols = Object.fromEntries(t.columns.map(c => [c.name, c])); M[t.name] = t; }
}
function singleFK(t, col) {
  const fk = t.fks.find(f => f.cols.length === 1 && f.cols[0] === col);
  return fk || null;
}

/* ------------------------------------------------------------------ routing + shell */
const NAV = [["overview", "◧", "Overview"], ["data", "▤", "Data"], ["model", "◈", "Model"], ["interfaces", "⇄", "Interfaces"], ["tests", "✓", "Test suite"], ["log", "≡", "Message log"], ["admin", "⚙", "Admin"]];
function parseHash() {
  const raw = location.hash.replace(/^#\/?/, ""); const [path, qs] = raw.split("?");
  const [page, ...rest] = path.split("/");
  return { page: page || "overview", arg: rest.join("/") ? decodeURIComponent(rest.join("/")) : null, qs: new URLSearchParams(qs || "") };
}
function go(hash) { location.hash = hash; }
function renderNav(page) {
  const nav = $("#nav"); nav.replaceChildren(...NAV.map(([k, ic, l]) => h("a", { href: "#/" + k, class: page === k ? "on" : "" }, h("span", { class: "ic" }, ic), l,
    k === "data" ? h("span", { class: "n" }, fmt(MODEL.tables.reduce((a, t) => a + t.count, 0))) : null)));
  $("#railfoot").textContent = `${MODEL.tables.length} tables · SQLite`;
}
async function router() {
  closeDrawer();
  const { page, arg, qs } = parseHash();
  renderNav(page);
  const main = $("#main"); main.replaceChildren(h("div", { class: "empty" }, h("span", { class: "spin" })));
  try {
    const fn = { overview: pageOverview, data: pageData, model: pageModel, interfaces: pageInterfaces, tests: pageTests, log: pageLog, admin: pageAdmin }[page] || pageOverview;
    const node = await fn(arg, qs);
    if (node) main.replaceChildren(node);
  } catch (e) { console.error(e); main.replaceChildren(h("div", { class: "alertbox bad" }, "Something went wrong: " + e.message)); }
}
window.addEventListener("hashchange", router);

/* ------------------------------------------------------------------ overview */
function bars(items, valKey, labelFn, fmtFn = fmt) {
  const max = Math.max(1, ...items.map(i => i[valKey]));
  return h("div", { class: "bars" }, items.map(i => h("div", { class: "b" }, h("span", { class: "mono" }, labelFn(i)), h("div", { class: "bar" }, h("i", { style: { width: (100 * i[valKey] / max) + "%" } })), h("span", { class: "v" }, fmtFn(i[valKey])))));
}
async function pageOverview() {
  const { data: o } = await api("/api/overview");
  const k = o.kpi;
  const kpi = (v, l, href) => h("a", { class: "card kpi", href: href || "#/overview", style: { color: "inherit", textDecoration: "none" } }, h("div", { class: "v" }, v), h("div", { class: "l" }, l));
  const tilesFor = cat => h("div", { class: "tiles" }, MODEL.tables.filter(t => t.category === cat).sort((a, b) => b.count - a.count).map(t =>
    h("a", { class: "tile" + (t.count ? "" : " zero"), href: "#/data/" + t.name }, h("span", { class: "mono" }, t.name), h("span", { class: "c" }, fmt(t.count)))));
  const maxM = Math.max(1, ...o.by_month.map(m => m.n));
  return h("div", {},
    h("h1", {}, "Overview"), h("p", { class: "sub" }, "Live view of the common data model. All figures come from the SQLite database generated from your cdm.sql."),
    h("div", { class: "grid kpis" }, kpi(fmt(k.parties), "parties", "#/data/party"), kpi(fmt(k.accounts), "accounts", "#/data/account"), kpi(fmt(k.transactions), "transactions", "#/data/transaction"),
      kpi(eur(k.volume_eur), "total volume", "#/data/transaction"), kpi(fmt(k.counterparties), "counterparties", "#/data/counterparty"), kpi(`${fmt(k.alerts_open)} / ${fmt(k.alerts)}`, "open / total alerts", "#/data/alert"), kpi(fmt(k.high_risk), "high-risk parties (any KYC)", "#/data/party_kyc")),
    h("div", { class: "grid two" },
      h("div", { class: "card" }, h("h3", {}, "Transactions by channel"), o.by_channel.length ? bars(o.by_channel, "n", i => i.k) : h("div", { class: "faint" }, "No data – seed the database in Admin.")),
      h("div", { class: "card" }, h("h3", {}, "Transactions per month"), h("div", { class: "cols" }, o.by_month.map(m => h("div", { title: `${m.k}: ${fmt(m.n)} txns · ${eur(m.v)}`, style: { height: (100 * m.n / maxM) + "%" } }))),
        h("div", { class: "axis" }, h("span", {}, o.by_month[0]?.k || ""), h("span", {}, o.by_month.at(-1)?.k || ""))),
      h("div", { class: "card" }, h("h3", {}, "Alerts by status"), o.alerts_by_status.length ? bars(o.alerts_by_status, "n", i => i.k) : h("div", { class: "faint" }, "—")),
      h("div", { class: "card" }, h("h3", {}, "Latest KYC risk rating per party"), o.risk.length ? bars(o.risk, "n", i => i.k) : h("div", { class: "faint" }, "—")),
      h("div", { class: "card" }, h("h3", {}, "Top counterparty countries by EUR volume"), o.top_countries.length ? bars(o.top_countries, "v", i => i.k, eur) : h("div", { class: "faint" }, "—")),
      h("div", { class: "card" }, h("h3", {}, "Latest inbound messages"), o.recent.length ? h("table", { class: "t plain" }, h("tbody", {}, o.recent.map(m => h("tr", { onclick: () => go("#/log/" + m.seq), style: { cursor: "pointer" } },
        h("td", { class: "id" }, m.interface), h("td", {}, statusChip(m.status)), h("td", { class: "num" }, `${m.accepted ?? 0}/${m.received ?? 0}`), h("td", { class: "faint" }, (m.received_at || "").slice(11, 19)))))) : h("div", { class: "faint" }, "No messages yet."))),
    h("div", { style: { height: "16px" } }),
    ...CATS.flatMap(c => [h("h3", {}, CAT_LABEL[c]), tilesFor(c), h("div", { style: { height: "14px" } })]));
}
function statusChip(s) { return chip(s, { ACCEPTED: "ok", DUPLICATE: "info", PARTIAL: "warn", REJECTED: "bad", ROLLED_BACK: "warn" }[s] || ""); }

/* ------------------------------------------------------------------ table list sidebar */
function tableSide(active, base) {
  const inp = h("input", { type: "search", placeholder: "Filter tables…" });
  const list = h("div", {});
  const draw = () => {
    const q = inp.value.toLowerCase();
    list.replaceChildren(...CATS.flatMap(c => {
      const ts = MODEL.tables.filter(t => t.category === c && t.name.includes(q));
      return ts.length ? [h("div", { class: "grp" }, CAT_LABEL[c]), ...ts.map(t => h("a", { href: base + t.name, class: t.name === active ? "on" : "" }, h("span", {}, t.name), h("span", { class: "c" }, fmt(t.count))))] : [];
    }));
  };
  inp.addEventListener("input", draw); draw();
  return h("div", { class: "card side" }, inp, list);
}

/* ------------------------------------------------------------------ data browser */
const GRID = {}; // per-table view state
function cell(t, c, v, row) {
  const td = h("td", {});
  if (v == null) { td.className = "nul"; td.textContent = "—"; return td; }
  const fk = singleFK(t, c.name);
  if (c.kind === "bool") { td.textContent = v ? "✓" : "·"; return td; }
  if (c.kind === "decimal" || c.kind === "int") td.className = "num";
  if (c.pk || c.name.endsWith("_id") || c.name.endsWith("_code")) td.classList.add("id");
  let text = c.kind === "decimal" ? Number(v).toLocaleString("en-GB", { minimumFractionDigits: c.scale || 0, maximumFractionDigits: c.scale || 0 }) : String(v);
  if (c.kind === "json" && text.length > 60) text = text.slice(0, 60) + "…";
  if (fk) { td.append(h("span", { class: "fk", onclick: e => { e.stopPropagation(); followFK(fk, v); } }, text)); }
  else td.textContent = text;
  if (td.textContent.length > 40) td.title = String(v);
  return td;
}
function followFK(fk, v) {
  if (fk.soft) return go(`#/data/${fk.ref_table}?f.${fk.ref_cols[0]}=${encodeURIComponent(v)}`);
  openRecord(fk.ref_table, { [fk.ref_cols[0]]: v });
}
async function pageData(tname, qs) {
  if (!tname || !M[tname]) tname = M.party ? "party" : MODEL.tables[0].name;
  const t = M[tname];
  const st = GRID[tname] = GRID[tname] || { page: 1, size: 25, sort: null, dir: "asc", q: "" };
  const filters = {}; for (const [k, v] of qs) if (k.startsWith("f.")) filters[k.slice(2)] = v;
  if (qs.has("q")) { st.q = qs.get("q"); st.page = 1; }
  const wrap = h("div", { class: "tablewrap" });
  const pager = h("div", { class: "pager" });
  const count = h("span", { class: "muted" });
  async function load() {
    const p = new URLSearchParams({ page: st.page, size: st.size, q: st.q, dir: st.dir }); if (st.sort) p.set("sort", st.sort);
    for (const [k, v] of Object.entries(filters)) p.set("f." + k, v);
    const { data } = await api(`/api/tables/${tname}?${p}`);
    const pages = Math.max(1, Math.ceil(data.total / st.size));
    if (st.page > pages) { st.page = pages; return load(); }
    count.textContent = `${fmt(data.total)} row${data.total === 1 ? "" : "s"}`;
    wrap.replaceChildren(h("table", { class: "t" },
      h("thead", {}, h("tr", {}, t.columns.map(c => h("th", { title: c.comment, onclick: () => { st.dir = st.sort === c.name && st.dir === "asc" ? "desc" : "asc"; st.sort = c.name; load(); } },
        c.name, c.pk ? " 🔑" : "", st.sort === c.name ? h("span", { class: "ar" }, st.dir === "asc" ? " ▲" : " ▼") : null)))),
      h("tbody", {}, data.rows.length ? data.rows.map(r => h("tr", { onclick: () => openRecord(tname, Object.fromEntries(t.pk.map(k => [k, r[k]]))) }, t.columns.map(c => cell(t, c, r[c.name], r)))) :
        h("tr", {}, h("td", { colspan: t.columns.length, class: "empty" }, "No rows")))));
    pager.replaceChildren(
      h("select", { onchange: e => { st.size = +e.target.value; st.page = 1; load(); }, style: { width: "auto" } }, [10, 25, 50, 100, 250].map(n => h("option", { value: n, ...(n === st.size ? { selected: true } : {}) }, n + " / page"))),
      h("button", { class: "btn sm", disabled: st.page <= 1, onclick: () => { st.page--; load(); } }, "‹ Prev"), h("span", {}, `Page ${st.page} / ${pages}`),
      h("button", { class: "btn sm", disabled: st.page >= pages, onclick: () => { st.page++; load(); } }, "Next ›"));
    GRID.refresh = load;
  }
  const search = h("input", { type: "search", placeholder: "Search all text columns…", value: st.q });
  let tm; search.addEventListener("input", () => { clearTimeout(tm); tm = setTimeout(() => { st.q = search.value; st.page = 1; load(); }, 250); });
  const fchips = Object.entries(filters).map(([k, v]) => chip(`${k} = ${v} ✕`, "acc link", { onclick: () => { delete filters[k]; const p = new URLSearchParams(qs); p.delete("f." + k); go(`#/data/${tname}?${p}`); } }));
  const node = h("div", { class: "split" }, tableSide(tname, "#/data/"),
    h("div", { style: { minWidth: 0 } },
      h("div", { class: "row" }, h("h1", { class: "mono" }, tname), chip(CAT_LABEL[t.category], "info"), h("span", { class: "spacer" }), h("a", { class: "btn sm", href: "#/model/" + tname }, "Schema")),
      h("p", { class: "sub" }, `${t.columns.length} columns · key: ${t.pk.join(", ")}` + (t.fks.length ? ` · references ${[...new Set(t.fks.map(f => f.ref_table))].join(", ")}` : "")),
      h("div", { class: "toolbar" }, search, count, ...fchips, h("span", { class: "spacer" }),
        h("a", { class: "btn", href: `/api/tables/${tname}/export.csv`, download: "" }, "Export CSV"),
        h("button", { class: "btn primary", onclick: () => openRecord(tname, null, Object.fromEntries(Object.entries(filters))) }, "＋ New record")),
      wrap, pager));
  load();
  return node;
}

/* ------------------------------------------------------------------ drawer / record editor */
function closeDrawer() { $("#drawer").hidden = true; $("#drawer-bg").hidden = true; $("#drawer").replaceChildren(); }
$("#drawer-bg").addEventListener("click", closeDrawer);
document.addEventListener("keydown", e => { if (e.key === "Escape") closeDrawer(); });

function srcChip(c) { return c.source ? chip(c.source, c.source === "Design addition" ? "info" : c.source === "AEG-only" ? "warn" : "") : null; }
let dlSeq = 0;
function buildField(t, c, val, isNew) {
  const fk = singleFK(t, c.name);
  const vocab = MODEL.vocab[`${t.name}.${c.name}`];
  const autoPk = isNew && c.pk && t.pk.length === 1 && c.kind === "int";
  const locked = !isNew && c.pk;
  let input;
  const sv = val == null ? "" : (c.kind === "json" && typeof val === "string" ? tryPretty(val) : String(val));
  if (c.kind === "enum") input = h("select", {}, h("option", { value: "" }, c.nullable ? "—" : "Select…"), c.enum.map(e => h("option", { value: e, ...(sv === e ? { selected: true } : {}) }, e)));
  else if (c.kind === "bool") input = h("select", {}, h("option", { value: "" }, "—"), h("option", { value: "1", ...(sv === "1" ? { selected: true } : {}) }, "true"), h("option", { value: "0", ...(sv === "0" ? { selected: true } : {}) }, "false"));
  else if (c.kind === "text" || c.kind === "json") input = h("textarea", { rows: c.kind === "json" ? 4 : 3 }, sv);
  else {
    const type = { date: "date", time: "time", int: "number", decimal: "number" }[c.kind] || "text";
    input = h("input", { type, value: sv, ...(c.kind === "decimal" ? { step: c.scale ? "0." + "0".repeat(c.scale - 1) + "1" : "1" } : {}), ...(c.kind === "time" ? { step: 1 } : {}), ...(c.size && c.kind === "string" ? { maxlength: c.size } : {}), ...(autoPk ? { placeholder: "auto-generated" } : {}) });
    if (fk || vocab) {
      const id = "dl" + (++dlSeq); const dl = h("datalist", { id }); input.setAttribute("list", id);
      if (vocab) vocab.forEach(v => dl.append(h("option", { value: v })));
      if (fk) {
        const fill = async () => { const { data } = await api(`/api/lookup/${fk.ref_table}?q=${encodeURIComponent(input.value)}`); dl.replaceChildren(...data.map(o => h("option", { value: o.key }, o.label || ""))); };
        input.addEventListener("input", fill); input.addEventListener("focus", fill);
      }
      input.after?.(dl); input._dl = dl;
    }
  }
  if (locked) input.disabled = true;
  input.dataset.col = c.name;
  const hint = [];
  if (fk) hint.push(h("span", {}, "→ ", h("a", { href: `#/data/${fk.ref_table}` }, `${fk.ref_table}.${fk.ref_cols.join(",")}`), fk.soft ? " (soft FK)" : ""));
  const comment = c.comment.split("[")[0].trim();
  const w = h("div", { class: "fld", "data-col": c.name },
    h("label", {}, h("span", { class: "mono" }, c.name), !c.nullable && !autoPk ? h("span", { class: "req", title: "required" }, "*") : null, c.pk ? chip("key", "acc") : null,
      chip(c.enum ? "ENUM" : c.sql_type + (c.size ? `(${c.size}${c.scale != null ? "," + c.scale : ""})` : ""), ""), srcChip(c), ...c.aegis.slice(0, 4).map(a => chip(a, "info"))),
    input, input._dl || null, (hint.length || comment) ? h("div", { class: "hint" }, comment, comment && hint.length ? " · " : "", ...hint) : null);
  return { w, input };
}
function tryPretty(s) { try { return JSON.stringify(JSON.parse(s), null, 2); } catch { return s; } }

async function openRecord(tname, pk, prefill = {}) {
  const t = M[tname]; const isNew = !pk;
  let row = {}, refs = [];
  if (!isNew) {
    const { ok, data } = await api(`/api/tables/${tname}/record?${new URLSearchParams(pk)}`);
    if (!ok) return toast("Record not found", true);
    row = data.row; refs = data.refs;
  } else row = { ...prefill };
  const d = $("#drawer"); d.hidden = false; $("#drawer-bg").hidden = false;
  const fields = t.columns.map(c => buildField(t, c, row[c.name], isNew));
  const msg = h("div", {});
  const title = isNew ? "New record" : t.pk.map(k => row[k]).join(" / ");
  const showErrors = (errors, warnings) => {
    d.querySelectorAll(".fld").forEach(f => { f.classList.remove("err"); f.querySelector(".em")?.remove(); });
    const general = [];
    for (const e of errors || []) { const f = d.querySelector(`.fld[data-col="${e.path}"]`); if (f) { f.classList.add("err"); f.append(h("div", { class: "em" }, e.message)); } else general.push(e); }
    msg.replaceChildren(...(general.length ? [h("div", { class: "alertbox bad" }, general.map(e => h("div", {}, `${e.path ? e.path + ": " : ""}${e.message}`)))] : []),
      ...(errors?.length && !general.length ? [h("div", { class: "alertbox bad" }, `${errors.length} problem${errors.length > 1 ? "s" : ""} – nothing was saved.`)] : []),
      ...(warnings?.length ? [h("div", { class: "alertbox warn" }, warnings.map(w => h("div", {}, `${w.path}: ${w.message}`)))] : []));
  };
  const collect = () => {
    const o = {};
    for (const { input } of fields) {
      const col = input.dataset.col, c = t.cols[col]; let v = input.value;
      if (isNew) { if (v !== "") o[col] = v; else if (prefill[col] != null) o[col] = prefill[col]; }
      else o[col] = v === "" ? null : v;
    }
    return o;
  };
  const save = async () => {
    const { ok, status, data } = await api(`/api/tables/${tname}`, { method: isNew ? "POST" : "PUT", body: collect() });
    if (!ok) { showErrors(data.errors, data.warnings); if (!data.errors) toast(data.error || "Save failed", true); return; }
    toast(isNew ? "Record created" : data.action === "unchanged" ? "No changes" : "Saved"); GRID.refresh?.(); await loadModel(); renderNav(parseHash().page);
    if (isNew) openRecord(tname, data.pk); else showErrors([], data.warnings);
  };
  let confirmDel = false;
  const delBtn = h("button", { class: "btn danger", onclick: async () => {
    if (!confirmDel) { confirmDel = true; delBtn.textContent = "Click again to confirm delete"; return; }
    const { ok, data } = await api(`/api/tables/${tname}?${new URLSearchParams(pk)}`, { method: "DELETE" });
    if (ok) { toast("Deleted"); closeDrawer(); GRID.refresh?.(); await loadModel(); renderNav(parseHash().page); }
    else { confirmDel = false; delBtn.textContent = "Delete"; msg.replaceChildren(h("div", { class: "alertbox bad" }, data.error + ": ", (data.refs || []).map(r => h("a", { href: `#/data/${r.table}?${r.cols.map((c, i) => `f.${c}=${encodeURIComponent(r.values[i])}`).join("&")}`, style: { marginRight: "10px" } }, `${r.table} (${r.count})`)))); }
  } }, "Delete");
  const relSection = !isNew && refs.length ? h("div", { class: "card", style: { marginBottom: "12px" } }, h("h3", {}, "Referenced by"),
    h("div", { class: "row" }, refs.map(r => h("a", { class: "chip acc", href: `#/data/${r.table}?${r.cols.map((c, i) => `f.${c}=${encodeURIComponent(r.values[i])}`).join("&")}` }, `${r.table} · ${r.count}`)))) : null;
  d.replaceChildren(
    h("header", {}, h("div", {}, h("div", { class: "faint mono", style: { fontSize: "12px" } }, tname), h("h2", { style: { margin: 0 } }, title)), h("span", { class: "spacer" }), chip(CAT_LABEL[t.category], "info"), h("button", { class: "btn sm", onclick: closeDrawer }, "✕")),
    h("div", { class: "body" }, msg, relSection, ...fields.map(f => f.w)),
    h("footer", {}, h("button", { class: "btn primary", onclick: save }, isNew ? "Create" : "Save changes"), isNew ? null : delBtn, h("span", { class: "spacer" }), h("button", { class: "btn", onclick: closeDrawer }, "Close")));
}

/* ------------------------------------------------------------------ model explorer */
function badge(c, t) { const fk = singleFK(t, c.name); return [c.pk ? chip("PK", "acc") : null, t.fks.some(f => f.cols.includes(c.name)) ? chip("FK", "info") : null]; }
async function pageModel(tname) {
  if (!tname) {
    const cnt = Object.fromEntries(CATS.map(c => [c, MODEL.tables.filter(t => t.category === c).length]));
    const lvl = { bug: "bad", warn: "warn", info: "info" };
    return h("div", { class: "split" }, tableSide(null, "#/model/"), h("div", {},
      h("h1", {}, "Model"), h("p", { class: "sub" }, `${MODEL.tables.length} tables parsed from cdm.sql (${CATS.map(c => `${cnt[c]} ${CAT_LABEL[c].toLowerCase()}`).join(" · ")}). Pick a table on the left for its columns and relationships.`),
      h("h3", {}, `Design findings (${MODEL.findings.length})`),
      MODEL.findings.sort((a, b) => ["bug", "warn", "info"].indexOf(a.level) - ["bug", "warn", "info"].indexOf(b.level)).map(f => h("div", { class: `find sev-${f.level}` }, h("div", { class: "row" }, chip(f.level.toUpperCase(), lvl[f.level]), h("a", { href: "#/model/" + f.table, class: "mono" }, f.table), h("b", { style: { display: "inline" } }, f.title)), h("p", {}, f.detail)))));
  }
  const t = M[tname]; if (!t) return h("div", { class: "alertbox bad" }, "Unknown table");
  const chips = (arr, fn) => arr.length ? h("div", { class: "row" }, arr.map(fn)) : h("span", { class: "faint" }, "none");
  return h("div", { class: "split" }, tableSide(tname, "#/model/"), h("div", { style: { minWidth: 0 } },
    h("div", { class: "row" }, h("h1", { class: "mono" }, tname), chip(CAT_LABEL[t.category], "info"), h("span", { class: "spacer" }), h("a", { class: "btn", href: "#/data/" + tname }, `Browse ${fmt(t.count)} rows →`)),
    h("p", { class: "sub" }, `Primary key: ${t.pk.join(", ")}`),
    h("div", { class: "grid two", style: { marginBottom: "14px" } },
      h("div", { class: "card" }, h("h3", {}, "References (parents)"), chips(t.fks, f => h("a", { class: "chip info", href: "#/model/" + f.ref_table, title: f.name }, `${f.cols.join(",")} → ${f.ref_table}.${f.ref_cols.join(",")}` + (f.soft ? " (soft)" : "")))),
      h("div", { class: "card" }, h("h3", {}, "Referenced by (children)"), chips(t.referenced_by, r => h("a", { class: "chip acc", href: "#/model/" + r.table, title: r.name }, `${r.table}.${r.cols.join(",")}` + (r.soft ? " (soft)" : ""))))),
    h("div", { class: "tablewrap" }, h("table", { class: "t wrap plain" }, h("thead", {}, h("tr", {}, ["Column", "Type", "Null", "Key", "Source", "AEG refs", "Comment"].map(x => h("th", {}, x)))),
      h("tbody", {}, t.columns.map(c => h("tr", {}, h("td", { class: "id" }, c.name), h("td", {}, c.enum ? "ENUM(" + c.enum.join(", ") + ")" : c.sql_type + (c.size ? `(${c.size}${c.scale != null ? "," + c.scale : ""})` : "")),
        h("td", {}, c.nullable ? "yes" : h("b", {}, "NO")), h("td", {}, badge(c, t)), h("td", {}, srcChip(c)), h("td", {}, h("div", { class: "row", style: { gap: "3px" } }, c.aegis.map(a => chip(a, "info")))),
        h("td", { class: "muted", style: { maxWidth: "420px" } }, c.comment.replace(/\[(Both|AEG-only|Design addition)\]/, "").replace(/Aegis:.*$/s, "").trim()))))))));
}

/* ------------------------------------------------------------------ interfaces */
let IFACES = null;
async function pageInterfaces(name) {
  if (!IFACES) IFACES = (await api("/api/interfaces")).data;
  const cur = IFACES.find(i => i.name === name) || IFACES[0];
  const side = h("div", { class: "card side" }, h("div", { class: "grp" }, "Inbound interfaces"), IFACES.map(i => h("a", { href: "#/interfaces/" + i.name, class: i.name === cur.name ? "on" : "" }, h("span", {}, i.title))));
  const tabsEl = h("div", { class: "tabs" }); const pane = h("div", {});
  const state = { variant: "sepa", table: cur.needs_table ? (cur.name === "reference-data" ? "ref_currency" : "branch") : null, editor: null };
  const tabs = { test: () => testTab(cur, state), contract: () => contractTab(cur), curl: () => curlTab(cur, state) };
  let active = "test";
  const draw = () => { tabsEl.replaceChildren(...Object.keys(tabs).map(k => h("a", { class: k === active ? "on" : "", onclick: () => { if (state.editor) state.text = state.editor.value; active = k; draw(); } }, { test: "Test console", contract: "Contract", curl: "cURL" }[k]))); pane.replaceChildren(tabs[active]()); };
  draw();
  return h("div", { class: "split" }, side, h("div", { style: { minWidth: 0 } },
    h("div", { class: "row" }, h("h1", {}, cur.title), chip("POST", "ok"), h("code", {}, cur.endpoint)),
    h("p", { class: "sub" }, cur.description), tabsEl, pane));
}
function contractTab(c) {
  return h("div", {},
    h("div", { class: "card", style: { marginBottom: "12px" } }, h("h3", {}, "Envelope"),
      h("pre", { class: "json" }, JSON.stringify({ header: { message_id: "unique per message (idempotency key)", source_system: "optional", sent_at: "optional ISO-8601", atomic: "optional bool – all-or-nothing" }, ...(c.needs_table ? { table: "target table" } : {}), records: ["…"] }, null, 2)),
      h("p", { class: "muted" }, "Responses: 200 ACCEPTED/DUPLICATE · 207 PARTIAL · 422 REJECTED (record-level) · 400 bad envelope · 409 message_id reused with another payload · 413 > 5000 records."),
      c.notes.length ? h("ul", {}, c.notes.map(n => h("li", {}, n))) : null),
    c.allowed_tables ? h("div", { class: "card", style: { marginBottom: "12px" } }, h("h3", {}, "Allowed tables"), h("div", { class: "row" }, c.allowed_tables.map(t => h("a", { class: "chip", href: "#/model/" + t }, t)))) : null,
    ...c.sections.map(s => h("div", { class: "card", style: { marginBottom: "12px" } },
      h("div", { class: "row" }, h("code", {}, s.path), chip("→ " + s.table, "acc"), chip(s.cardinality, ""), s.inherited.length ? h("span", { class: "faint" }, `inherited from parent: ${s.inherited.join(", ")}`) : null),
      h("div", { class: "tablewrap", style: { marginTop: "8px", maxHeight: "340px" } }, h("table", { class: "t plain wrap" },
        h("thead", {}, h("tr", {}, ["Field", "Type", "Req", "Reference / allowed values", "Notes"].map(x => h("th", {}, x)))),
        h("tbody", {}, s.fields.map(f => h("tr", {}, h("td", { class: "id" }, f.name, f.pk ? " 🔑" : ""), h("td", {}, f.type), h("td", {}, f.required ? h("b", { class: "req" }, "yes") : f.auto ? chip("auto", "info") : ""),
          h("td", {}, f.fk ? chip("→ " + f.fk, "info") : null, f.allowed ? h("span", { class: "muted" }, f.allowed.join(" | ")) : null),
          h("td", { class: "muted" }, f.comment, " ", f.aegis.slice(0, 3).map(a => chip(a, "info")))))))))),
    c.extra?.length ? h("div", { class: "card" }, c.extra.map(([p, d]) => h("div", {}, h("code", {}, p), " — ", d))) : null);
}
function curlTab(c, state) {
  const body = state.text || "{ … }";
  const cmd = `curl -X POST ${location.origin}${c.endpoint} \\\n  -H 'Content-Type: application/json' \\\n  -d @payload.json`;
  const csv = c.needs_table ? `\n\n# CSV (header row = column names)\ncurl -X POST '${location.origin}${c.endpoint}?table=${state.table}&message_id=csv-001' \\\n  -H 'Content-Type: text/csv' --data-binary @${state.table}.csv` : "";
  return h("div", { class: "card" }, h("h3", {}, "cURL"), h("pre", { class: "json" }, cmd + csv), h("div", { class: "row", style: { margin: "8px 0" } }, h("button", { class: "btn sm", onclick: () => copy(cmd) }, "Copy command")),
    h("h3", {}, "payload.json (from the test console editor)"), h("pre", { class: "json" }, body), h("div", { class: "row", style: { marginTop: "8px" } }, h("button", { class: "btn sm", onclick: () => copy(body) }, "Copy payload")));
}
function testTab(c, state) {
  const editor = h("textarea", { rows: 22, spellcheck: false, style: { width: "100%" } }); state.editor = editor; if (state.text) editor.value = state.text;
  const out = h("div", { style: { marginTop: "14px" } });
  const variantSel = c.name === "transaction" ? h("select", { onchange: e => { state.variant = e.target.value; }, style: { width: "auto" } }, ["sepa", "card", "cash", "inline-counterparty"].map(v => h("option", { value: v, ...(v === state.variant ? { selected: true } : {}) }, "variant: " + v))) : null;
  const tableSel = c.needs_table ? h("select", { onchange: e => { state.table = e.target.value; load(false); }, style: { width: "auto" } }, c.allowed_tables.map(v => h("option", { value: v, ...(v === state.table ? { selected: true } : {}) }, v))) : null;
  async function load(invalid) {
    const p = new URLSearchParams(); if (invalid) p.set("invalid", "1"); if (state.table) p.set("table", state.table); if (c.name === "transaction") p.set("variant", state.variant);
    const { data } = await api(`/api/interfaces/${c.name}/sample?${p}`); editor.value = JSON.stringify(data, null, 2); state.text = editor.value; out.replaceChildren();
  }
  function newId() { try { const j = JSON.parse(editor.value); j.header = j.header || {}; j.header.message_id = "TEST-" + Math.random().toString(36).slice(2, 8); editor.value = JSON.stringify(j, null, 2); } catch { toast("Fix the JSON first", true); } }
  function toggleAtomic() { try { const j = JSON.parse(editor.value); j.header = j.header || {}; j.header.atomic = !j.header.atomic; editor.value = JSON.stringify(j, null, 2); toast("atomic = " + j.header.atomic); } catch { toast("Fix the JSON first", true); } }
  async function send() {
    let body; try { body = JSON.parse(editor.value); } catch (e) { out.replaceChildren(h("div", { class: "alertbox bad" }, "Payload is not valid JSON: " + e.message)); return; }
    state.text = editor.value;
    out.replaceChildren(h("span", { class: "spin" }));
    const t0 = performance.now();
    const r = await api(c.endpoint, { method: "POST", body });
    out.replaceChildren(renderResponse(r.status, r.data, performance.now() - t0));
    await loadModel(); renderNav("interfaces");
  }
  const file = h("input", { type: "file", accept: ".json,.csv,.txt", style: { display: "none" }, onchange: async e => {
    const f = e.target.files[0]; if (!f) return; const text = await f.text();
    if (f.name.endsWith(".csv") || f.type === "text/csv") {
      out.replaceChildren(h("span", { class: "spin" }));
      const r = await fetch(`${c.endpoint}?table=${state.table}&message_id=csv-${f.name}-${Date.now()}`, { method: "POST", headers: { "Content-Type": "text/csv" }, body: text });
      out.replaceChildren(renderResponse(r.status, await r.json(), 0)); await loadModel(); renderNav("interfaces");
    } else { editor.value = text; state.text = text; }
    e.target.value = "";
  } });
  const uploadBtn = h("button", { class: "btn", onclick: () => file.click() }, c.needs_table ? "Upload CSV / JSON…" : "Load JSON file…");
  if (!state.text) load(false);
  return h("div", {},
    h("div", { class: "toolbar" }, tableSel, variantSel, h("button", { class: "btn", onclick: () => load(false) }, "Valid sample"), h("button", { class: "btn", onclick: () => load(true) }, "Invalid sample"), h("button", { class: "btn", onclick: newId }, "New message id"),
      h("button", { class: "btn", onclick: toggleAtomic }, "Toggle atomic"), uploadBtn, file, h("span", { class: "spacer" }), h("button", { class: "btn primary", onclick: send }, "Send ▶")),
    editor, h("p", { class: "faint" }, "Sending writes to the live database. Re-send the same message_id to see idempotency (DUPLICATE); change the payload under the same id to see the 409 conflict."), out);
}
function renderResponse(http, r, ms) {
  const box = h("div", {});
  const head = h("div", { class: "row", style: { marginBottom: "10px" } }, statusChip(r.status), chip("HTTP " + http, http < 300 ? "ok" : http < 500 ? "warn" : "bad"), r.duration_ms != null ? chip(r.duration_ms + " ms server", "") : null,
    r.received != null ? h("span", { class: "muted" }, `${r.accepted ?? 0} accepted · ${r.rejected ?? 0} rejected of ${r.received}`) : null, r.status === "DUPLICATE" ? h("span", { class: "muted" }, `already processed at ${r.original_processed_at} (${r.original_status})`) : null);
  box.append(head);
  if (r.errors?.length) box.append(h("div", { class: "alertbox bad" }, r.errors.map(e => h("div", {}, h("code", {}, e.code), ` ${e.path ? "(" + e.path + ") " : ""}${e.message}`))));
  if (r.written && Object.keys(r.written).length) box.append(h("div", { class: "row", style: { marginBottom: "8px" } }, h("span", { class: "muted" }, "written:"), Object.entries(r.written).map(([t, a]) => h("a", { class: "chip acc", href: "#/data/" + t }, `${t} ` + Object.entries(a).map(([k, v]) => `${v} ${k}`).join(", ")))));
  for (const x of r.results || []) {
    const bd = h("div", { class: "bd", hidden: x.status === "ACCEPTED" && !x.warnings.length },
      x.errors.length ? h("table", { class: "t plain wrap" }, h("thead", {}, h("tr", {}, ["Path", "Code", "Message"].map(t => h("th", {}, t)))), h("tbody", {}, x.errors.map(e => h("tr", {}, h("td", { class: "id" }, e.path || "(record)"), h("td", {}, chip(e.code, "bad")), h("td", {}, e.message))))) : null,
      x.warnings.length ? h("table", { class: "t plain wrap", style: { marginTop: "6px" } }, h("tbody", {}, x.warnings.map(e => h("tr", {}, h("td", { class: "id" }, e.path || "(record)"), h("td", {}, chip(e.code, "warn")), h("td", {}, e.message))))) : null,
      x.status === "ACCEPTED" && Object.keys(x.written || {}).length ? h("div", { class: "faint", style: { marginTop: "4px" } }, "wrote " + Object.entries(x.written).map(([t, a]) => `${t}: ${Object.entries(a).map(([k, v]) => v + " " + k).join(", ")}`).join(" · ")) : null);
    box.append(h("div", { class: "res " + (x.status === "ACCEPTED" ? "ok" : "bad") }, h("div", { class: "hd", onclick: () => { bd.hidden = !bd.hidden; } }, statusChip(x.status), h("code", {}, `#${x.index}`), h("b", {}, x.key || ""), h("span", { class: "spacer" }),
      x.errors.length ? chip(x.errors.length + " error" + (x.errors.length > 1 ? "s" : ""), "bad") : null, x.warnings.length ? chip(x.warnings.length + " warning" + (x.warnings.length > 1 ? "s" : ""), "warn") : null), bd));
  }
  const raw = h("pre", { class: "json", hidden: true }, JSON.stringify(r, null, 2));
  box.append(h("button", { class: "btn sm", onclick: () => { raw.hidden = !raw.hidden; } }, "Raw response"), h("div", { style: { height: "6px" } }), raw);
  return box;
}

/* ------------------------------------------------------------------ test suite */
async function pageTests() {
  const cat = (await api("/api/tests/scenarios")).data;
  const body = h("div", {}); const summary = h("div", { class: "row" });
  let results = null, filter = "all";
  const draw = () => {
    const rows = cat.map(sc => ({ sc, r: results?.find(x => x.id === sc.id) })).filter(({ r }) => filter === "all" || (filter === "failed" ? r && !r.passed : r && r.passed));
    body.replaceChildren(h("div", { class: "tablewrap", style: { maxHeight: "none" } }, h("table", { class: "t plain" }, h("thead", {}, h("tr", {}, ["", "ID", "Scenario", "Interface", "Expected", "Actual"].map(x => h("th", {}, x)))),
      h("tbody", {}, rows.flatMap(({ sc, r }) => {
        const det = h("tr", { hidden: true }, h("td", { colspan: 6, style: { whiteSpace: "normal", background: "var(--panel2)" } }, r ? [r.failures.length ? h("div", { class: "alertbox bad" }, r.failures.map(f => h("div", {}, f))) : null, sc.note ? h("p", { class: "muted" }, sc.note) : null,
          h("div", { class: "edit-split" }, h("div", {}, h("h3", {}, "Request"), h("pre", { class: "json" }, JSON.stringify(r.request, null, 2))), h("div", {}, h("h3", {}, "Response"), h("pre", { class: "json" }, JSON.stringify({ ...r.response, results: r.response.results?.map(x => ({ index: x.index, key: x.key, status: x.status, errors: x.errors, warnings: x.warnings })) }, null, 2))))] : "Run the suite to see details."));
        return [h("tr", { style: { cursor: "pointer" }, onclick: () => { det.hidden = !det.hidden; } }, h("td", {}, r ? (r.passed ? chip("PASS", "ok") : chip("FAIL", "bad")) : chip("—")), h("td", { class: "id" }, sc.id), h("td", { style: { whiteSpace: "normal" } }, sc.title), h("td", { class: "id" }, sc.interface),
          h("td", {}, `${sc.expect.http} ${sc.expect.status}`, sc.expect.codes.length ? h("span", { class: "faint" }, " · " + sc.expect.codes.join(", ")) : null), h("td", {}, r ? `${r.http} ${r.status}` : "")), det];
      })))));
  };
  const run = async () => {
    summary.replaceChildren(h("span", { class: "spin" }), h("span", { class: "muted" }, "Running on a scratch copy of the database…"));
    const { data } = await api("/api/tests/run", { method: "POST", body: {} }); results = data.results;
    summary.replaceChildren(chip(`${data.passed} / ${data.total} passed`, data.passed === data.total ? "ok" : "bad"), h("span", { class: "muted" }, `${results.reduce((a, r) => a + r.duration_ms, 0).toFixed(0)} ms total`),
      h("select", { onchange: e => { filter = e.target.value; draw(); }, style: { width: "auto" } }, ["all", "failed", "passed"].map(f => h("option", { value: f }, f))));
    draw();
  };
  summary.append(h("span", { class: "muted" }, `${cat.length} scenarios`));
  draw();
  return h("div", {}, h("h1", {}, "Interface test suite"), h("p", { class: "sub" }, "Scripted scenarios for every inbound interface: happy paths, idempotent replays, partial and atomic batches, FK and soft-FK failures, business rules and type errors. They run in order on an in-memory copy of the database, so your data is never modified."),
    h("div", { class: "toolbar" }, h("button", { class: "btn primary", onclick: run }, "▶ Run all scenarios"), summary), body);
}

/* ------------------------------------------------------------------ message log */
async function pageLog(seq) {
  const f = { interface: "", status: "", q: "" };
  const body = h("div", {});
  const load = async () => {
    const p = new URLSearchParams(Object.entries(f).filter(([, v]) => v)); const { data } = await api("/api/messages?" + p);
    body.replaceChildren(h("div", { class: "muted", style: { margin: "6px 0" } }, `${fmt(data.total)} message${data.total === 1 ? "" : "s"}` + (data.total > 100 ? " (latest 100 shown)" : "")), h("div", { class: "tablewrap", style: { maxHeight: "none" } }, h("table", { class: "t" },
      h("thead", {}, h("tr", {}, ["#", "Received (UTC)", "Interface", "Message id", "Source", "Status", "HTTP", "Records", "ms"].map(x => h("th", {}, x)))),
      h("tbody", {}, data.rows.length ? data.rows.map(m => h("tr", { onclick: () => openMessage(m.seq) }, h("td", { class: "num" }, m.seq), h("td", {}, (m.received_at || "").replace("T", " ").replace("Z", "")), h("td", { class: "id" }, m.interface), h("td", { class: "id" }, m.message_id), h("td", {}, m.source_system || ""),
        h("td", {}, statusChip(m.status)), h("td", { class: "num" }, m.http_status), h("td", { class: "num" }, m.received != null ? `${m.accepted}/${m.received}` : "—"), h("td", { class: "num" }, m.duration_ms))) : h("tr", {}, h("td", { colspan: 9, class: "empty" }, "No messages yet – send one from Interfaces.")))))); };
  const q = h("input", { type: "search", placeholder: "Search message id / source…", oninput: e => { f.q = e.target.value; clearTimeout(q._t); q._t = setTimeout(load, 250); } });
  const sel = (k, opts) => h("select", { style: { width: "auto" }, onchange: e => { f[k] = e.target.value; load(); } }, h("option", { value: "" }, k + ": all"), opts.map(o => h("option", { value: o }, o)));
  load(); if (seq) setTimeout(() => openMessage(+seq), 50);
  return h("div", {}, h("h1", {}, "Inbound message log"), h("p", { class: "sub" }, "Every message received by an interface, with its full request and response. Used for idempotency (message_id + payload hash) and audit."),
    h("div", { class: "toolbar" }, q, sel("interface", Object.keys(IFACE_NAMES)), sel("status", ["ACCEPTED", "PARTIAL", "REJECTED", "DUPLICATE"]), h("span", { class: "spacer" }), h("button", { class: "btn", onclick: load }, "Refresh")), body);
}
const IFACE_NAMES = { party: 1, account: 1, counterparty: 1, transaction: 1, alert: 1, "compliance-list": 1, "reference-data": 1, "bulk-load": 1 };
async function openMessage(seq) {
  const { data } = await api("/api/messages/" + seq);
  const d = $("#drawer"); d.hidden = false; $("#drawer-bg").hidden = false;
  const replay = async () => {
    const req = JSON.parse(JSON.stringify(data.request)); req.header.message_id = (req.header.message_id || "msg") + "-replay-" + Math.random().toString(36).slice(2, 5);
    const r = await api("/api/inbound/" + data.interface, { method: "POST", body: req }); toast(`Replayed: ${r.data.status}`); closeDrawer(); router();
  };
  d.replaceChildren(h("header", {}, h("div", {}, h("div", { class: "faint mono" }, `#${data.seq} · ${data.interface}`), h("h2", { style: { margin: 0 } }, data.message_id)), h("span", { class: "spacer" }), statusChip(data.status), h("button", { class: "btn sm", onclick: closeDrawer }, "✕")),
    h("div", { class: "body" }, renderResponse(data.http_status, data.response, 0), h("h3", { style: { marginTop: "14px" } }, "Request"), h("pre", { class: "json" }, JSON.stringify(data.request, null, 2))),
    h("footer", {}, h("button", { class: "btn", onclick: replay }, "Replay with a new message id"), h("span", { class: "spacer" }), h("button", { class: "btn", onclick: closeDrawer }, "Close")));
}

/* ------------------------------------------------------------------ admin */
async function pageAdmin() {
  const out = h("div", {}); const intg = h("div", {});
  const seedSel = h("select", { style: { width: "auto" } }, [["small", "small · 40 parties / 500 txns"], ["medium", "medium · 200 parties / 4,000 txns"], ["large", "large · 800 parties / 25,000 txns"]].map(([v, l]) => h("option", { value: v, ...(v === "medium" ? { selected: true } : {}) }, l)));
  const busy = t => out.replaceChildren(h("div", { class: "row" }, h("span", { class: "spin" }), t));
  const done = async () => { await loadModel(); renderNav("admin"); };
  const check = async () => {
    intg.replaceChildren(h("span", { class: "spin" })); const { data } = await api("/api/integrity");
    intg.replaceChildren(h("div", { class: "row", style: { marginBottom: "8px" } }, chip(data.total_orphans ? `${data.total_orphans} orphan rows` : "No orphans", data.total_orphans ? "bad" : "ok"), chip(`SQLite foreign_key_check: ${data.pragma_violations} violations`, data.pragma_violations ? "bad" : "ok"), h("span", { class: "muted" }, `${data.checks.length} relationships checked`)),
      h("div", { class: "tablewrap", style: { maxHeight: "360px" } }, h("table", { class: "t plain" }, h("thead", {}, h("tr", {}, ["Table", "Column(s)", "References", "Kind", "Orphans"].map(x => h("th", {}, x)))),
        h("tbody", {}, [...data.checks].sort((a, b) => b.orphans - a.orphans).map(c => h("tr", {}, h("td", { class: "id" }, c.table), h("td", { class: "id" }, c.column), h("td", { class: "id" }, c.ref), h("td", {}, chip(c.kind, c.kind === "FK" ? "" : "info")), h("td", { class: "num" }, c.orphans ? chip(c.orphans, "bad") : "0")))))));
  };
  return h("div", {}, h("h1", {}, "Admin"), h("p", { class: "sub" }, "Database lifecycle and integrity. The schema is regenerated from cdm.sql every time the app starts."),
    h("div", { class: "grid two" },
      h("div", { class: "card" }, h("h3", {}, "Populate"), h("p", { class: "muted" }, "Drops all data, then loads reference data, parties, accounts, counterparties, transactions and alerts through the inbound interfaces (so every row has passed validation). Includes structuring, high-risk-country and card-fraud patterns."),
        h("div", { class: "row" }, seedSel, h("button", { class: "btn primary", onclick: async () => { busy("Seeding…"); const { data } = await api("/api/admin/seed", { method: "POST", body: { size: seedSel.value, reset: true } }); out.replaceChildren(h("div", { class: "alertbox ok" }, `Seeded ${fmt(Object.values(data.counts).reduce((a, b) => a + b, 0))} rows in ${data.seconds}s via ${data.messages} messages.`)); done(); } }, "Reset & seed"),
          h("button", { class: "btn danger", onclick: async () => { if (!confirm("Delete ALL data?")) return; await api("/api/admin/reset", { method: "POST" }); out.replaceChildren(h("div", { class: "alertbox warn" }, "Database emptied (schema recreated).")); done(); } }, "Empty database")), h("div", { style: { marginTop: "10px" } }, out)),
      h("div", { class: "card" }, h("h3", {}, "Export"), h("div", { class: "row" }, h("a", { class: "btn", href: "/api/admin/download" }, "Download SQLite file"), h("a", { class: "btn", href: "/api/admin/schema.sql", target: "_blank" }, "View generated SQLite DDL")),
        h("p", { class: "muted" }, "Per-table CSV export is available in the Data view."))),
    h("div", { class: "card", style: { marginTop: "12px" } }, h("div", { class: "row" }, h("h3", { style: { margin: 0 } }, "Referential integrity"), h("span", { class: "spacer" }), h("button", { class: "btn", onclick: check }, "Run check")),
      h("p", { class: "muted" }, "Checks every FK in the model, including the two soft FKs SQLite cannot enforce and the implicit references that have no FK."), intg));
}

(async function init() { await loadModel(); await router(); })();
