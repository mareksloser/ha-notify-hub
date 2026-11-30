/* Notify Hub – panel v postranním menu Home Assistantu. Bez buildu, bez závislostí. */

const PRIO = { low: "nízká", normal: "běžná", high: "vysoká", critical: "kritická" };
const ROUTE = { always: "Vždy", home: "Jen doma", away: "Jen pryč", never: "Nikdy" };
const QUIET = { defer: "počká do konce", drop: "zahodit", ignore: "ignorovat" };
const WHEN = { always: "vždy", home: "jen když je doma", away: "jen když je pryč", entity: "jen když je entita zapnutá" };
const PLATFORM = { android: "Android", ios: "iOS", other: "jiné (Telegram, TV, PC…)" };
const STATUS = { sent: "doručeno", deferred: "odloženo", skipped: "přeskočeno", error: "chyba" };

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const opts = (map, sel) =>
  Object.entries(map).map(([k, v]) => `<option value="${esc(k)}" ${k === sel ? "selected" : ""}>${esc(v)}</option>`).join("");
const slug = (s) =>
  String(s).normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "x";
const fmtTime = (iso) => {
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  return today
    ? d.toLocaleTimeString("cs-CZ", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleString("cs-CZ", { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" });
};

function deviceIcon(dev) {
  const s = `${dev.target} ${dev.name}`.toLowerCase();
  if (/watch|hodink/.test(s)) return "mdi:watch";
  if (/ipad|tablet/.test(s)) return "mdi:tablet";
  if (/tv|televiz/.test(s)) return "mdi:television";
  if (/pc|desktop|laptop|notebook|agent/.test(s)) return "mdi:monitor";
  if (/telegram|signal|whatsapp|discord|slack|matrix/.test(s)) return "mdi:message-text";
  if (/alexa|google|tts|speaker|reprak/.test(s)) return "mdi:speaker";
  return "mdi:cellphone";
}

function uniqueId(base, taken) {
  let id = slug(base), i = 2;
  while (taken.includes(id)) id = `${slug(base)}_${i++}`;
  return id;
}

class NotifyHubPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "recipients";
    this._view = null; // {type:"recipient", id}
    this._dialog = null;
    this._config = null;
    this._history = [];
    this._historyFilter = null;
    this._error = null;
    this._busy = false;
    this.shadowRoot.addEventListener("click", (e) => this._onClick(e));
    this.shadowRoot.addEventListener("change", (e) => this._onChange(e));
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._load();
      hass.connection.subscribeEvents(() => this._loadHistory(), "notify_hub_sent").then((u) => (this._unsub = u));
      return;
    }
    // překreslit jen když se změní přítomnost a nic se zrovna needituje
    const sig = Object.keys(hass.states).filter((e) => e.startsWith("person.")).map((e) => hass.states[e].state).join();
    if (sig !== this._sig && !this._dialog) this._render();
  }

  set narrow(v) {
    this._narrow = v;
    const btn = this.shadowRoot.querySelector("ha-menu-button");
    if (btn) btn.narrow = v;
  }

  disconnectedCallback() {
    if (this._unsub) this._unsub();
    this._unsub = null;
  }

  async _load() {
    try {
      const res = await this._hass.callWS({ type: "notify_hub/config/get" });
      this._config = res.config;
      this._queue = res.queue;
      await this._loadHistory(false);
    } catch (err) {
      this._error = err.message || String(err);
    }
    this._render();
  }

  async _loadHistory(render = true) {
    try {
      const res = await this._hass.callWS({ type: "notify_hub/history" });
      this._history = res.history;
      this._queue = res.queue;
    } catch (err) {
      this._error = err.message || String(err);
    }
    if (render && !this._dialog) this._render();
  }

  async _save(mutate) {
    const cfg = structuredClone(this._config);
    mutate(cfg);
    try {
      const res = await this._hass.callWS({ type: "notify_hub/config/save", config: cfg });
      this._config = res.config;
      this._error = null;
      return true;
    } catch (err) {
      this._error = err.message || String(err);
      return false;
    } finally {
      this._render();
    }
  }

  // ------------------------------------------------------------------ data z HA

  _person(entity) {
    const st = entity && this._hass.states[entity];
    if (!st) return { label: "—", cls: "muted" };
    if (st.state === "home") return { label: "doma", cls: "ok" };
    if (st.state === "not_home") return { label: "pryč", cls: "muted" };
    return { label: st.state, cls: "muted" };
  }

  _persons() {
    return Object.keys(this._hass.states).filter((e) => e.startsWith("person.")).sort();
  }

  _targets() {
    const svc = Object.keys(this._hass.services.notify || {})
      .filter((s) => !["send_message", "persistent_notification", "notify"].includes(s))
      .map((s) => `notify.${s}`);
    const ents = Object.keys(this._hass.states).filter((e) => e.startsWith("notify.") && e !== "notify.domov");
    return [...new Set([...svc, ...ents])].sort();
  }

  _conditionEntities() {
    return Object.keys(this._hass.states)
      .filter((e) => /^(binary_sensor|input_boolean|switch|device_tracker|media_player)\./.test(e))
      .sort();
  }

  _rec(id) {
    return this._config.recipients.find((r) => r.id === id);
  }

  // ------------------------------------------------------------------ události

  async _onClick(e) {
    const el = e.target.closest("[data-act]");
    if (!el || this._busy) return;
    const { act, id, dev } = el.dataset;
    const go = (fn) => { e.preventDefault(); fn(); };

    switch (act) {
      case "tab": return go(() => { this._tab = id; this._view = null; this._historyFilter = null; this._render(); if (id === "history") this._loadHistory(); });
      case "back": return go(() => { this._view = null; this._render(); });
      case "close": return go(() => { this._dialog = null; this._render(); });
      case "rec-open": return go(() => { this._tab = "recipients"; this._view = { type: "recipient", id }; this._render(); });
      case "rec-history": return go(() => { this._tab = "history"; this._view = null; this._historyFilter = this._rec(id)?.name; this._render(); this._loadHistory(); });
      case "rec-add": return go(() => this._openDialog({ type: "recipient" }));
      case "rec-edit": return go(() => this._openDialog({ type: "recipient", id }));
      case "rec-del": return go(() => this._confirm(`Smazat příjemce ${this._rec(id).name} i s jeho zařízeními?`, () =>
        this._save((c) => { c.recipients = c.recipients.filter((r) => r.id !== id); }).then(() => { this._view = null; this._render(); })));
      case "rec-mute": return go(() => this._save((c) => { const r = c.recipients.find((x) => x.id === id); r.muted = !r.muted; }));
      case "dev-add": return go(() => this._openDialog({ type: "device", rec: id }));
      case "dev-edit": return go(() => this._openDialog({ type: "device", rec: id, id: dev }));
      case "dev-del": return go(() => this._confirm("Smazat zařízení?", () =>
        this._save((c) => { const r = c.recipients.find((x) => x.id === id); r.devices = r.devices.filter((d) => d.id !== dev); })));
      case "dev-toggle": return go(() => this._save((c) => { const d = c.recipients.find((x) => x.id === id).devices.find((x) => x.id === dev); d.enabled = !d.enabled; }));
      case "dev-test": return go(() => this._run(async () => {
        const item = await this._hass.callWS({ type: "notify_hub/test", recipient: id, device: dev });
        this._toast(item.rows[0].status === "sent" ? "Testovací zpráva odeslána." : `Nepovedlo se: ${item.rows[0].reason}`);
      }));
      case "topic-add": return go(() => this._openDialog({ type: "topic" }));
      case "topic-edit": return go(() => this._openDialog({ type: "topic", id }));
      case "topic-del": return go(() => this._confirm("Smazat téma? Automatizace, které ho posílají, pak půjdou všem.", () =>
        this._save((c) => { c.topics = c.topics.filter((t) => t.id !== id); })));
      case "topic-test": return go(() => this._run(async () => {
        const item = await this._hass.callWS({ type: "notify_hub/send_topic_test", topic: id });
        const n = item.rows.filter((r) => r.status === "sent").length;
        this._toast(`Odesláno na ${n} zařízení – detail v Historii.`);
      }));
      case "hist-clear-filter": return go(() => { this._historyFilter = null; this._render(); });
      case "hist-refresh": return go(() => this._loadHistory());
      case "dialog-save": return go(() => this._submitDialog());
      case "confirm-yes": return go(() => { const fn = this._dialog.onYes; this._dialog = null; fn(); });
    }
  }

  _onChange(e) {
    const el = e.target.closest("[data-change]");
    if (!el) {
      if (e.target.id === "f-when") this._toggleWhenEntity();
      if (e.target.id === "f-quiet-on") this._toggleQuiet();
      if (e.target.id === "f-target") this._guessPlatform();
      return;
    }
    const { change, id, rec } = el.dataset;
    if (change === "route") this._save((c) => { const t = c.topics.find((x) => x.id === id); t.routing = { ...t.routing, [rec]: el.value }; });
    if (change === "quiet") this._save((c) => { c.topics.find((x) => x.id === id).quiet = el.value; });
    if (change === "prio") this._save((c) => { c.topics.find((x) => x.id === id).priority = el.value; });
  }

  async _run(fn) {
    this._busy = true;
    try { await fn(); } catch (err) { this._toast(err.message || String(err)); } finally { this._busy = false; }
  }

  _toast(text) {
    // HA zobrazí jako toast dole na obrazovce
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message: text }, bubbles: true, composed: true }));
  }

  _confirm(text, onYes) {
    this._dialog = { type: "confirm", text, onYes };
    this._render();
  }

  // ------------------------------------------------------------------ dialogy

  _openDialog(d) {
    this._dialog = d;
    this._render();
    const first = this.shadowRoot.querySelector(".dialog input, .dialog select");
    if (first) first.focus();
  }

  _val(id) {
    const el = this.shadowRoot.getElementById(id);
    if (!el) return undefined;
    return el.type === "checkbox" ? el.checked : el.value.trim();
  }

  _toggleWhenEntity() {
    const row = this.shadowRoot.getElementById("when-entity-row");
    if (row) row.hidden = this._val("f-when") !== "entity";
  }

  _toggleQuiet() {
    const row = this.shadowRoot.getElementById("quiet-row");
    if (row) row.hidden = !this._val("f-quiet-on");
  }

  _guessPlatform() {
    const t = this._val("f-target").toLowerCase();
    const sel = this.shadowRoot.getElementById("f-platform");
    if (!t.includes("mobile_app_")) return (sel.value = "other");
    sel.value = /iphone|ipad|ios|watch_os|apple/.test(t) ? "ios" : "android";
  }

  async _submitDialog() {
    const d = this._dialog;
    const err = (m) => { this._dialog.err = m; this._render(); };

    if (d.type === "recipient") {
      const name = this._val("f-name");
      if (!name) return err("Vyplň jméno.");
      const person = this._val("f-person") || null;
      const ok = await this._save((c) => {
        if (d.id) Object.assign(c.recipients.find((r) => r.id === d.id), { name, person });
        else c.recipients.push({ id: uniqueId(name, c.recipients.map((r) => r.id)), name, person, muted: false, devices: [] });
      });
      if (ok) { this._dialog = null; this._render(); }
      return;
    }

    if (d.type === "device") {
      const target = this._val("f-target");
      if (!target) return err("Vyber notify službu.");
      const quietOn = this._val("f-quiet-on");
      const when = this._val("f-when");
      if (when === "entity" && !this._val("f-when-entity")) return err("Vyplň entitu podmínky.");
      const exclude = [...this.shadowRoot.querySelectorAll("[data-excl]")].filter((c) => !c.checked).map((c) => c.dataset.excl);
      const dev = {
        name: this._val("f-name") || target.replace(/^notify\.(mobile_app_)?/, ""),
        target,
        platform: this._val("f-platform"),
        min_priority: this._val("f-minprio"),
        when,
        when_entity: when === "entity" ? this._val("f-when-entity") : null,
        quiet: quietOn ? { start: this._val("f-qstart"), end: this._val("f-qend") } : null,
        exclude_topics: exclude,
      };
      const ok = await this._save((c) => {
        const r = c.recipients.find((x) => x.id === d.rec);
        if (d.id) Object.assign(r.devices.find((x) => x.id === d.id), dev);
        else r.devices.push({ id: uniqueId(dev.name, r.devices.map((x) => x.id)), enabled: true, ...dev });
      });
      if (ok) { this._dialog = null; this._render(); }
      return;
    }

    if (d.type === "topic") {
      const name = this._val("f-name");
      if (!name) return err("Vyplň název.");
      const topic = {
        name,
        priority: this._val("f-prio"),
        quiet: this._val("f-quiet"),
        throttle_min: parseInt(this._val("f-throttle") || "0", 10) || 0,
      };
      const ok = await this._save((c) => {
        if (d.id) Object.assign(c.topics.find((t) => t.id === d.id), topic);
        else {
          const id = slug(this._val("f-id") || name);
          if (c.topics.some((t) => t.id === id)) throw new Error(`Téma ${id} už existuje`);
          c.topics.push({ id, routing: {}, ...topic });
        }
      }).catch((e) => { err(e.message); return false; });
      if (ok) { this._dialog = null; this._render(); }
    }
  }

  // ------------------------------------------------------------------ vykreslení

  _render() {
    if (!this._hass) return;
    this._sig = Object.keys(this._hass.states).filter((e) => e.startsWith("person.")).map((e) => this._hass.states[e].state).join();
    const tabs = [["recipients", "Příjemci"], ["topics", "Témata"], ["history", "Historie"]];
    let body = "";
    if (!this._config) body = this._error ? `<div class="error">${esc(this._error)}</div>` : `<p class="muted">Načítám…</p>`;
    else if (this._tab === "recipients") body = this._view ? this._viewRecipient(this._view.id) : this._viewRecipients();
    else if (this._tab === "topics") body = this._viewTopics();
    else body = this._viewHistory();

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <header>
        <ha-menu-button></ha-menu-button>
        <div class="title"><div class="h">Notify Hub</div>
          <div class="sub">Akce <code>notify_hub.send</code> · entita <code>notify.domov</code></div></div>
        <nav>${tabs.map(([k, v]) => `<a href="#" data-act="tab" data-id="${k}" class="${this._tab === k ? "active" : ""}">${v}</a>`).join("")}</nav>
      </header>
      <main>
        ${this._error && this._config ? `<div class="error">${esc(this._error)}</div>` : ""}
        ${body}
      </main>
      ${this._dialog ? this._viewDialog() : ""}`;
    const btn = this.shadowRoot.querySelector("ha-menu-button");
    if (btn) { btn.hass = this._hass; btn.narrow = this._narrow; }
  }

  _lastFor(name) {
    const h = this._history.find((x) => x.rows.some((r) => r.recipient === name && r.status === "sent"));
    return h ? `${fmtTime(h.time)} · ${esc(h.title || h.message)}` : "—";
  }

  _viewRecipients() {
    const recs = this._config.recipients;
    const topics = this._config.topics;
    const rows = recs.map((r) => {
      const p = this._person(r.person);
      const active = topics.filter((t) => (t.routing[r.id] || "always") !== "never").length;
      return `<tr>
        <td><a href="#" class="name" data-act="rec-open" data-id="${esc(r.id)}"><ha-icon icon="mdi:folder-account"></ha-icon>
          <span><b>${esc(r.name)}</b><small>${esc(r.person || "bez osoby")}</small></span></a></td>
        <td><span class="pill ${p.cls}">${esc(p.label)}</span></td>
        <td><div class="icons"><b>${r.devices.length}</b>${r.devices.map((d) => `<span class="ico ${d.enabled ? "" : "off"}" title="${esc(d.name)}"><ha-icon icon="${deviceIcon(d)}"></ha-icon></span>`).join("")}</div></td>
        <td>${active} z ${topics.length}</td>
        <td class="muted">${this._lastFor(r.name)}</td>
        <td>${this._switch(r.muted, `data-act="rec-mute" data-id="${esc(r.id)}"`, `Ztlumit ${r.name}`)}</td>
        <td class="actions">
          ${this._iconBtn("mdi:history", "Přehled", `data-act="rec-history" data-id="${esc(r.id)}"`)}
          ${this._iconBtn("mdi:pencil", "Upravit", `data-act="rec-open" data-id="${esc(r.id)}"`, "primary")}
          ${this._iconBtn("mdi:delete", "Smazat", `data-act="rec-del" data-id="${esc(r.id)}"`, "danger")}
        </td></tr>`;
    }).join("");
    return `
      <div class="bar"><p class="muted">Automatizace posílají jen téma a prioritu. Kam zpráva dorazí, určuje tahle stránka: příjemce → zařízení → pravidla zařízení.</p>
        <button class="btn primary" data-act="rec-add">+ Přidat příjemce</button></div>
      <div class="card"><table>
        <thead><tr><th>Příjemce</th><th>Přítomnost</th><th>Zařízení</th><th>Témata</th><th>Poslední zpráva</th><th>Ztlumit</th><th class="actions">Akce</th></tr></thead>
        <tbody>${rows || `<tr><td colspan="7" class="empty">Zatím žádný příjemce.</td></tr>`}</tbody>
      </table></div>`;
  }

  _rules(d) {
    const chips = [];
    if (d.min_priority !== "low") chips.push(`priorita ≥ ${PRIO[d.min_priority]}`);
    chips.push(d.when === "entity" ? `jen když ${d.when_entity} je zapnutá` : WHEN[d.when]);
    if (d.quiet) chips.push(`tiché ${d.quiet.start}–${d.quiet.end}`);
    if (d.exclude_topics.length) chips.push(`bez: ${d.exclude_topics.map((t) => this._config.topics.find((x) => x.id === t)?.name || t).join(", ")}`);
    return chips.map((c) => `<span class="chip">${esc(c)}</span>`).join("");
  }

  _viewRecipient(id) {
    const r = this._rec(id);
    if (!r) { this._view = null; return this._viewRecipients(); }
    const p = this._person(r.person);
    const rows = r.devices.map((d) => `<tr class="${d.enabled ? "" : "disabled"}">
      <td><a href="#" class="name" data-act="dev-edit" data-id="${esc(r.id)}" data-dev="${esc(d.id)}"><span class="ico"><ha-icon icon="${deviceIcon(d)}"></ha-icon></span><b>${esc(d.name)}</b></a></td>
      <td><code>${esc(d.target)}</code></td>
      <td>${esc(PLATFORM[d.platform].split(" ")[0])}</td>
      <td><div class="chips">${this._rules(d)}</div></td>
      <td>${this._switch(d.enabled, `data-act="dev-toggle" data-id="${esc(r.id)}" data-dev="${esc(d.id)}"`, `Zapnout ${d.name}`)}</td>
      <td class="actions">
        ${this._iconBtn("mdi:send", "Poslat test", `data-act="dev-test" data-id="${esc(r.id)}" data-dev="${esc(d.id)}"`)}
        ${this._iconBtn("mdi:pencil", "Upravit", `data-act="dev-edit" data-id="${esc(r.id)}" data-dev="${esc(d.id)}"`, "primary")}
        ${this._iconBtn("mdi:delete", "Smazat", `data-act="dev-del" data-id="${esc(r.id)}" data-dev="${esc(d.id)}"`, "danger")}
      </td></tr>`).join("");
    return `
      <div class="bar">
        <div class="crumb">${this._iconBtn("mdi:arrow-left", "Zpět", `data-act="back"`)}
          <div><div class="h2">${esc(r.name)}</div><div class="muted small">${esc(r.person || "bez osoby")} · <span class="pill ${p.cls}">${esc(p.label)}</span> ${r.muted ? `· <span class="pill warn">ztlumen</span>` : ""}</div></div></div>
        <div class="row">
          <button class="btn" data-act="rec-edit" data-id="${esc(r.id)}">Upravit příjemce</button>
          <button class="btn primary" data-act="dev-add" data-id="${esc(r.id)}">+ Přidat zařízení</button></div>
      </div>
      <div class="card"><table>
        <thead><tr><th>Zařízení</th><th>Cíl</th><th>Platforma</th><th>Pravidla</th><th>Zapnuto</th><th class="actions">Akce</th></tr></thead>
        <tbody>${rows || `<tr><td colspan="6" class="empty">Zatím žádné zařízení – přidej telefon, hodinky, PC…</td></tr>`}</tbody>
      </table></div>`;
  }

  _viewTopics() {
    const recs = this._config.recipients;
    const rows = this._config.topics.map((t) => `<tr>
      <td><b>${esc(t.name)}</b><small><code>${esc(t.id)}</code></small></td>
      <td><select data-change="prio" data-id="${esc(t.id)}" class="prio-${t.priority}" aria-label="Priorita">${opts(PRIO, t.priority)}</select></td>
      ${recs.map((r) => `<td><select data-change="route" data-id="${esc(t.id)}" data-rec="${esc(r.id)}" aria-label="${esc(r.name)}">${opts(ROUTE, t.routing[r.id] || "always")}</select></td>`).join("")}
      <td><select data-change="quiet" data-id="${esc(t.id)}" aria-label="Tiché hodiny">${opts(QUIET, t.quiet)}</select></td>
      <td>${t.throttle_min ? `max 1× za ${t.throttle_min} min` : "—"}</td>
      <td class="actions">
        ${this._iconBtn("mdi:send", "Poslat zkušební zprávu", `data-act="topic-test" data-id="${esc(t.id)}"`)}
        ${this._iconBtn("mdi:pencil", "Upravit", `data-act="topic-edit" data-id="${esc(t.id)}"`, "primary")}
        ${t.id === "obecne" ? `<span class="spacer"></span>` : this._iconBtn("mdi:delete", "Smazat", `data-act="topic-del" data-id="${esc(t.id)}"`, "danger")}
      </td></tr>`).join("");
    return `
      <div class="bar"><p class="muted">Téma je štítek, který automatizace posílá se zprávou (<code>topic: benzin</code>). Tady určíš, komu chodí, s jakou prioritou a jak často. Změny se ukládají hned.</p>
        <button class="btn primary" data-act="topic-add">+ Přidat téma</button></div>
      <div class="card"><table>
        <thead><tr><th>Téma</th><th>Priorita</th>${recs.map((r) => `<th>${esc(r.name)}</th>`).join("")}<th>Tiché hodiny</th><th>Omezení</th><th class="actions">Akce</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
      <div class="card pad"><div class="h3">Volání z automatizace</div>
<pre>action: notify_hub.send
data:
  topic: ${esc(this._config.topics[1]?.id || "obecne")}
  title: "Titulek"
  message: "Text zprávy"
  # volitelné: priority: high · to: [marek] · tag: benzin · data: {...}</pre></div>`;
  }

  _viewHistory() {
    let items = this._history;
    if (this._historyFilter) items = items.filter((h) => h.rows.some((r) => r.recipient === this._historyFilter));
    const list = items.map((h) => `<article class="card hist">
      <div class="when"><b>${esc(fmtTime(h.time))}</b><small><code>${esc(h.topic)}</code></small><span class="pill prio-${h.priority}">${PRIO[h.priority] || ""}</span></div>
      <div class="what"><b>${esc(h.title || h.message)}</b>${h.title ? `<small>${esc(h.message)}</small>` : ""}<small>volá: ${esc(h.source || "neznámo")}</small></div>
      <ul>${h.rows.map((r) => `<li><span class="pill st-${r.status}">${STATUS[r.status] || r.status}</span>
        <span class="dev">${esc(r.recipient)}${r.device ? ` · ${esc(r.device)}` : ""}</span><span class="muted">${esc(r.reason)}</span></li>`).join("")}</ul>
    </article>`).join("");
    return `
      <div class="bar"><p class="muted">Každá zpráva a u každého zařízení, proč dorazila, nebo proč ne.${this._queue ? ` Ve frontě čeká ${this._queue} odložených.` : ""}</p>
        <div class="row">${this._historyFilter ? `<button class="btn" data-act="hist-clear-filter">Jen ${esc(this._historyFilter)} ✕</button>` : ""}
        <button class="btn" data-act="hist-refresh">Obnovit</button></div></div>
      ${list || `<div class="card pad empty">Zatím žádné zprávy.</div>`}`;
  }

  _viewDialog() {
    const d = this._dialog;
    let title = "", body = "", foot = `<button class="btn" data-act="close">Zrušit</button><button class="btn primary" data-act="dialog-save">Uložit</button>`;

    if (d.type === "confirm") {
      title = "Potvrdit";
      body = `<p>${esc(d.text)}</p>`;
      foot = `<button class="btn" data-act="close">Zrušit</button><button class="btn danger" data-act="confirm-yes">Smazat</button>`;
    } else if (d.type === "recipient") {
      const r = d.id ? this._rec(d.id) : { name: "", person: "" };
      title = d.id ? "Upravit příjemce" : "Nový příjemce";
      body = `
        <label>Jméno<input id="f-name" value="${esc(r.name)}" placeholder="např. Marek"></label>
        <label>Osoba v HA (pro přítomnost doma/pryč)<select id="f-person"><option value="">— žádná —</option>${this._persons().map((p) => `<option value="${esc(p)}" ${p === r.person ? "selected" : ""}>${esc(this._hass.states[p].attributes.friendly_name || p)} (${esc(p)})</option>`).join("")}</select></label>`;
    } else if (d.type === "device") {
      const rec = this._rec(d.rec);
      const dev = d.id ? rec.devices.find((x) => x.id === d.id) : { name: "", target: "", platform: "android", min_priority: "low", when: "always", when_entity: "", quiet: null, exclude_topics: [] };
      const targets = this._targets();
      if (dev.target && !targets.includes(dev.target)) targets.unshift(dev.target);
      title = `${d.id ? "Upravit zařízení" : "Nové zařízení"} · ${esc(rec.name)}`;
      body = `
        <div class="grid2">
          <label>Název<input id="f-name" value="${esc(dev.name)}" placeholder="např. Pixel Watch"></label>
          <label>Notify služba<select id="f-target"><option value="">— vyber —</option>${targets.map((t) => `<option ${t === dev.target ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
          <label>Platforma<select id="f-platform">${opts(PLATFORM, dev.platform)}</select></label>
          <label>Minimální priorita<select id="f-minprio">${opts(PRIO, dev.min_priority)}</select></label>
        </div>
        <label>Doručit, když<select id="f-when">${opts(WHEN, dev.when)}</select></label>
        <label id="when-entity-row" ${dev.when === "entity" ? "" : "hidden"}>Entita (zapnuto / doma / přehrává)
          <input id="f-when-entity" list="ents" value="${esc(dev.when_entity || "")}" placeholder="binary_sensor.pc_aktivni">
          <datalist id="ents">${this._conditionEntities().map((e) => `<option value="${esc(e)}">`).join("")}</datalist></label>
        <label class="check"><input type="checkbox" id="f-quiet-on" ${dev.quiet ? "checked" : ""}> Tiché hodiny</label>
        <div class="grid2" id="quiet-row" ${dev.quiet ? "" : "hidden"}>
          <label>Od<input type="time" id="f-qstart" value="${esc(dev.quiet?.start || "22:00")}"></label>
          <label>Do<input type="time" id="f-qend" value="${esc(dev.quiet?.end || "07:00")}"></label>
        </div>
        <fieldset><legend>Témata na tomto zařízení</legend>
          ${this._config.topics.map((t) => `<label class="check"><input type="checkbox" data-excl="${esc(t.id)}" ${dev.exclude_topics.includes(t.id) ? "" : "checked"}> ${esc(t.name)}</label>`).join("")}
        </fieldset>
        <p class="muted small">Kritická priorita projde vždy – přes tiché hodiny i ztlumení. Platforma určuje, jak se priorita přeloží (iOS interruption-level, Android kanál).</p>`;
    } else if (d.type === "topic") {
      const t = d.id ? this._config.topics.find((x) => x.id === d.id) : { name: "", priority: "normal", quiet: "defer", throttle_min: 0 };
      title = d.id ? "Upravit téma" : "Nové téma";
      body = `
        <div class="grid2">
          <label>Název<input id="f-name" value="${esc(t.name)}" placeholder="např. Benzín"></label>
          <label>ID pro automatizace<input id="f-id" value="${esc(d.id || "")}" ${d.id ? "disabled" : ""} placeholder="vytvoří se z názvu"></label>
          <label>Výchozí priorita<select id="f-prio">${opts(PRIO, t.priority)}</select></label>
          <label>V tichých hodinách<select id="f-quiet">${opts(QUIET, t.quiet)}</select></label>
        </div>
        <label>Omezení četnosti – nejvýš 1 zpráva za (minut, 0 = bez omezení)<input id="f-throttle" type="number" min="0" value="${esc(t.throttle_min)}"></label>
        <p class="muted small">Omezení se počítá zvlášť pro každý <code>tag</code>. Komu téma chodí, nastavíš přímo v tabulce.</p>`;
    }
    return `<div class="backdrop"><div class="dialog" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="dh"><div class="h2">${title}</div>${this._iconBtn("mdi:close", "Zavřít", `data-act="close"`)}</div>
      <div class="db">${d.err ? `<div class="error">${esc(d.err)}</div>` : ""}${body}</div>
      <div class="df">${foot}</div></div></div>`;
  }

  _iconBtn(icon, label, attrs, cls = "") {
    return `<button class="icon ${cls}" title="${esc(label)}" aria-label="${esc(label)}" ${attrs}><ha-icon icon="${icon}"></ha-icon></button>`;
  }

  _switch(on, attrs, label) {
    return `<button class="switch ${on ? "on" : ""}" role="switch" aria-checked="${on}" aria-label="${esc(label)}" ${attrs}><span></span></button>`;
  }
}

const STYLE = `
:host{display:block;min-height:100vh;background:var(--primary-background-color);color:var(--primary-text-color);font-family:var(--paper-font-body1_-_font-family, Roboto, sans-serif);font-size:14px}
header{display:flex;flex-wrap:wrap;align-items:center;gap:12px 16px;padding:8px 16px;background:var(--app-header-background-color, var(--primary-color));color:var(--app-header-text-color, #fff);min-height:56px;box-sizing:border-box}
header .title{flex:1 1 200px}.h{font-size:20px}.sub{font-size:12px;opacity:.8}
header code{color:inherit}
nav{display:flex;gap:4px;flex-wrap:wrap}
nav a{padding:10px 16px;border-radius:8px;color:inherit;text-decoration:none;opacity:.85}
nav a.active{background:rgba(255,255,255,.18);opacity:1;font-weight:500}
main{max-width:1240px;margin:0 auto;padding:20px 16px 40px;display:flex;flex-direction:column;gap:16px}
.bar{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}
.bar p{margin:0;max-width:760px;line-height:1.5}
.row{display:flex;gap:8px;flex-wrap:wrap}
.crumb{display:flex;align-items:center;gap:8px}
.h2{font-size:18px;font-weight:500}.h3{font-size:15px;font-weight:500;margin-bottom:10px}
.muted{color:var(--secondary-text-color)}.small{font-size:12px}
.card{background:var(--card-background-color);border-radius:var(--ha-card-border-radius,12px);border:1px solid var(--divider-color);overflow-x:auto}
.card.pad{padding:16px}
table{width:100%;border-collapse:collapse;min-width:760px}
th{text-align:left;font-size:12px;font-weight:500;text-transform:uppercase;letter-spacing:.04em;color:var(--secondary-text-color);padding:12px}
td{padding:10px 12px;border-top:1px solid var(--divider-color);vertical-align:middle}
td small,.what small,.when small{display:block;color:var(--secondary-text-color);font-size:12px;margin-top:2px}
tr.disabled td{opacity:.55}
th.actions,td.actions{text-align:right;white-space:nowrap}
.empty{text-align:center;color:var(--secondary-text-color);padding:24px}
a.name{display:flex;align-items:center;gap:10px;color:inherit;text-decoration:none}
a.name ha-icon{color:var(--state-icon-color, #ffb74d)}
.icons{display:flex;align-items:center;gap:6px}
.ico{width:30px;height:30px;border-radius:8px;background:var(--secondary-background-color);display:inline-flex;align-items:center;justify-content:center;--mdc-icon-size:18px;flex:none}
.ico.off{opacity:.4}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{font-size:11px;padding:3px 8px;border-radius:10px;background:var(--secondary-background-color)}
.pill{font-size:12px;padding:3px 10px;border-radius:10px;background:var(--secondary-background-color);display:inline-block;white-space:nowrap}
.pill.ok,.st-sent{background:rgba(76,175,80,.2)}.pill.warn,.st-deferred,.prio-high{background:rgba(255,152,0,.22)}
.st-error,.prio-critical{background:rgba(244,67,54,.22)}.prio-normal{background:rgba(3,169,244,.18)}
code,pre{font-family:var(--code-font-family, monospace);font-size:12px}
pre{margin:0;padding:12px;background:var(--secondary-background-color);border-radius:8px;white-space:pre-wrap}
.btn{min-height:40px;padding:0 16px;border-radius:20px;border:1px solid var(--divider-color);background:none;color:var(--primary-color);font-family:inherit;font-size:14px;font-weight:500;cursor:pointer}
.btn.primary{background:var(--primary-color);border-color:var(--primary-color);color:var(--text-primary-color,#fff)}
.btn.danger{background:var(--error-color,#db4437);border-color:var(--error-color,#db4437);color:#fff}
button.icon{width:40px;height:40px;border:0;border-radius:20px;background:none;color:var(--secondary-text-color);cursor:pointer;display:inline-flex;align-items:center;justify-content:center}
button.icon:hover{background:var(--secondary-background-color)}
button.icon.primary{color:var(--primary-color)}button.icon.danger{color:var(--error-color,#db4437)}
.spacer{display:inline-block;width:40px}
.switch{width:40px;height:22px;border-radius:11px;border:0;background:var(--disabled-color,#9e9e9e);position:relative;cursor:pointer;padding:0}
.switch span{position:absolute;left:3px;top:3px;width:16px;height:16px;border-radius:8px;background:#fff;transition:left .15s}
.switch.on{background:var(--primary-color)}.switch.on span{left:21px}
select,input{box-sizing:border-box;min-height:40px;padding:0 10px;border-radius:8px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);font-family:inherit;font-size:14px}
td select{min-width:110px}
.error{padding:12px 14px;border-radius:8px;background:rgba(244,67,54,.15);color:var(--error-color,#db4437)}
.hist{display:flex;flex-wrap:wrap;gap:12px 16px;padding:14px 16px;overflow:visible}
.hist .when{width:90px;display:flex;flex-direction:column;gap:4px;align-items:flex-start}
.hist .what{flex:1 1 260px;min-width:0}
.hist ul{list-style:none;margin:0;padding:0;flex:2 1 420px;display:flex;flex-direction:column;gap:6px}
.hist li{display:flex;gap:10px;align-items:baseline;font-size:13px;flex-wrap:wrap}
.hist li .pill{width:84px;text-align:center}.hist li .dev{min-width:160px}
.backdrop{position:fixed;inset:0;background:rgba(0,0,0,.5);display:flex;align-items:center;justify-content:center;z-index:10;padding:16px}
.dialog{background:var(--card-background-color);border-radius:16px;width:min(560px,100%);max-height:calc(100vh - 32px);display:flex;flex-direction:column}
.dh{display:flex;align-items:center;justify-content:space-between;padding:12px 12px 12px 20px;border-bottom:1px solid var(--divider-color)}
.db{padding:16px 20px;overflow:auto;display:flex;flex-direction:column;gap:14px}
.df{display:flex;justify-content:flex-end;gap:8px;padding:12px 20px;border-top:1px solid var(--divider-color)}
label{display:flex;flex-direction:column;gap:6px;font-size:12px;color:var(--secondary-text-color)}
label input,label select{font-size:14px}
label.check{flex-direction:row;align-items:center;gap:8px;font-size:14px;color:var(--primary-text-color)}
label.check input{min-height:0;width:18px;height:18px}
[hidden]{display:none!important}
fieldset{border:1px solid var(--divider-color);border-radius:8px;padding:8px 12px;display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:6px}
legend{font-size:12px;color:var(--secondary-text-color);padding:0 4px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px}
`;

customElements.define("notify-hub-panel", NotifyHubPanel);
