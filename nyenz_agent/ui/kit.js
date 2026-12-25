"use strict";
// Shared pieces: every button, box, dropdown, tab bar, pop-up and message in the app comes from here.

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "style") el.style.cssText = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter((k) => k != null && k !== false && k !== "").map((k) => (k instanceof Node ? k : document.createTextNode(String(k)))));
  return el;
}
function icon(name) {
  const box = document.createElement("template");
  box.innerHTML = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`; // fixed shapes from icons.js only
  return box.content.firstChild;
}
const $ = (s, root = document) => root.querySelector(s);

async function ask(name, ...args) {
  let r;
  try { r = await window.pywebview.api[name](...args); } catch { r = { ok: false, error: "The app did not answer. Close it fully and open it again." }; }
  if (!r.ok) toast(r.error, "bad");
  return r;
}

function toast(text, tone = "good", action) {
  const close = () => el.remove();
  const el = h("div", { class: "toast " + tone, style: `--tone: var(--${tone})` }, h("span", { style: "color: var(--ink)" }, text),
    action && h("button", { class: "btn small", onclick: () => { close(); action.run(); } }, action.name),
    h("button", { class: "btn icon", "aria-label": "Close message", onclick: close }, icon("x")));
  const box = $("#toasts");
  box.append(el);
  while (box.children.length > 4) box.firstChild.remove();
  setTimeout(close, action || tone === "bad" ? 9000 : 4500);
}

/** A button that shows it is working and can't be pressed twice. */
function btn(label, run, { kind = "", ic, busy = "One moment...", small, title, disabled } = {}) {
  const el = h("button", { class: `btn ${kind} ${small ? "small" : ""} ${label ? "" : "icon"}`, "aria-label": label ? null : title, disabled }, ic && icon(ic), label);
  el.addEventListener("click", async () => {
    if (el.disabled) return;
    el.disabled = true;
    const old = [...el.childNodes];
    const slow = label && setTimeout(() => el.replaceChildren(busy), 180);
    try { await run(el); } finally { clearTimeout(slow); el.replaceChildren(...old); el.disabled = !!disabled; }
  });
  return el;
}

function field(label, control, hint, wide) {
  const el = h("div", { class: "f" + (wide ? " wide" : "") }, label && h("span", { class: "cap" }, label), control, hint && h("span", { class: "hint" }, hint));
  if (label) control.setAttribute("aria-label", label);
  return el;
}
function input(value, set, { place = "", area, secret, max = 50000 } = {}) {
  const el = h(area ? "textarea" : "input", { class: "in", placeholder: place, maxlength: max, value: value || "", spellcheck: "false", autocomplete: "off", type: area ? null : secret ? "password" : "text",
    oninput: () => { if (el.classList.contains("wrong")) { el.classList.remove("wrong"); document.querySelectorAll(".toast.bad").forEach((t) => t.remove()); } set(el.value); if (area) fit(); } });
  const fit = () => { el.style.height = "auto"; el.style.height = Math.min(260, Math.max(88, el.scrollHeight + 2)) + "px"; };
  if (area) requestAnimationFrame(fit);
  return el;
}
function wrong(el, text) {
  el.classList.remove("wrong"); void el.offsetWidth; el.classList.add("wrong");
  el.scrollIntoView({ block: "center" }); el.focus(); toast(text, "bad");
}

let openDrop = null;
function closeDrop() { openDrop?.(); openDrop = null; }
/** Our own dropdown. It opens where there is room, above everything, and works with the keyboard. */
/** A list that opens at `el`, where there is room, and is never cut off. */
function menu(el, options, value, choose) {
  if (openDrop) return closeDrop();
  const r = el.getBoundingClientRect(), below = innerHeight - r.bottom - 14, above = r.top - 14, up = below < 220 && above > below, wide = Math.max(r.width, 200);
  const box = h("div", { class: "drop", role: "listbox", style: `left:${Math.max(8, Math.min(r.left, innerWidth - wide - 8))}px;width:${wide}px;max-height:${Math.min(320, up ? above : below)}px;` + (up ? `bottom:${innerHeight - r.top + 5}px` : `top:${r.bottom + 5}px`) },
    options.map((o) => h("button", { class: o.id === value ? "on" : "", role: "option", onclick: () => { closeDrop(); el.focus(); choose(o.id); } }, o.name, o.about && h("small", {}, o.about))));
  const away = (e) => { if (!box.contains(e.target) && !el.contains(e.target)) closeDrop(); };
  const key = (e) => {
    const all = [...box.children], at = all.indexOf(document.activeElement);
    if (e.key === "Escape") { closeDrop(); el.focus(); }
    else if (e.key === "ArrowDown") all[(at + 1) % all.length]?.focus();
    else if (e.key === "ArrowUp") all[(at - 1 + all.length) % all.length]?.focus();
    else return;
    e.preventDefault();
  };
  $("#layer").append(box); el.classList.add("open"); (box.querySelector(".on") || box.firstChild)?.focus();
  setTimeout(() => document.addEventListener("pointerdown", away)); document.addEventListener("keydown", key); addEventListener("resize", closeDrop);
  openDrop = () => { box.remove(); el.classList.remove("open"); document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", key); removeEventListener("resize", closeDrop); };
  openDrop.at = el; openDrop.top = el.getBoundingClientRect().top;
}
function pick(value, options, set, { place = "Choose", disabled } = {}) {
  const label = h("span"), el = h("button", { class: "pick", type: "button", disabled, "aria-haspopup": "listbox" }, label, icon("chevron-down"));
  const show = () => { const o = options.find((x) => x.id === value); label.textContent = o ? o.name : place; };
  el.addEventListener("click", () => menu(el, options, value, (v) => { value = v; show(); set(v); }));
  show();
  return el;
}
// a list closes only when its button really moved away under it
document.addEventListener("scroll", () => { if (openDrop && Math.abs(openDrop.at.getBoundingClientRect().top - openDrop.top) > 4) closeDrop(); }, true);

function tabs(value, options, set) {
  const el = h("div", { class: "tabs", role: "tablist" }, options.map((o) => h("button", { class: "tab" + (o.id === value ? " on" : ""), role: "tab", "aria-selected": String(o.id === value), onclick: () => {
    for (const b of el.children) { b.classList.toggle("on", b.dataset.id === o.id); b.setAttribute("aria-selected", String(b.dataset.id === o.id)); }
    set(o.id);
  }, "data-id": o.id }, o.name + (o.count != null ? " " : ""), o.count != null && h("i", {}, o.count))));
  return el;
}
function toggle(on, set, label) {
  const el = h("button", { class: "switch" + (on ? " on" : ""), role: "switch", "aria-checked": String(!!on), "aria-label": label, onclick: async () => {
    const now = !el.classList.contains("on");
    el.classList.toggle("on", now); el.setAttribute("aria-checked", String(now));
    if ((await set(now)) === false) { el.classList.toggle("on", !now); el.setAttribute("aria-checked", String(!now)); }
  } });
  return el;
}
const bar = (part) => h("div", { class: "prog" }, h("i", { style: `transform:scaleX(${Math.max(0, Math.min(1, part || 0))})` }));

/** A question in a pop-up. The X closes it without doing anything. */
function confirmBox(title, text, yes) {
  return new Promise((done) => {
    const end = (v) => { veil.remove(); document.removeEventListener("keydown", key); done(v); };
    const key = (e) => e.key === "Escape" && end(false);
    const go = h("button", { class: "btn main-b", onclick: () => end(true) }, yes);
    const veil = h("div", { class: "veil" }, h("div", { class: "box", role: "dialog", "aria-modal": "true", "aria-label": title },
      h("header", {}, title, h("button", { class: "btn icon", "aria-label": "Close", onclick: () => end(false) }, icon("x"))), h("p", {}, text), h("div", { class: "row end" }, go)));
    document.body.append(veil); document.addEventListener("keydown", key); go.focus();
  });
}

const gb = (n) => (n >= 1e9 ? (n / 1e9).toFixed(1) + " GB" : Math.round(n / 1e6) + " MB");
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const day = (t) => { const d = new Date(t * 1000), n = new Date(); return (d.toDateString() === n.toDateString() ? "Today" : d.toLocaleDateString([], { day: "numeric", month: "short" })) + " " + clock(t); };
