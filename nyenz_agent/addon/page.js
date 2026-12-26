// Reads the page the way a screen reader does, and presses, writes and copies in it. No mouse, no keyboard, no clipboard.
(() => {
  if (globalThis.nyenzPage) return;
  const refs = new Map(); let last = 0, copied = "";
  window.addEventListener("nyenz-copied", (e) => (copied = e.detail));
  const TYPE = { button: 50000, link: 50005, textbox: 50004, searchbox: 50004, combobox: 50003, listbox: 50003, checkbox: 50002, switch: 50002, radio: 50013, menuitemradio: 50013, menuitem: 50011, menuitemcheckbox: 50011, option: 50007, tab: 50019, treeitem: 50024, slider: 50015 };
  const text = (e) => (e.innerText ?? e.textContent ?? "").replace(/\s+/g, " ").trim();
  function role(e) {
    const said = e.getAttribute("role")?.split(" ")[0];
    if (said && TYPE[said]) return said === "combobox" && !/^(input|textarea|select)$/i.test(e.tagName) && !e.isContentEditable ? "button" : said;
    const tag = e.tagName;
    if (tag === "BUTTON" || tag === "SUMMARY") return "button";
    if (tag === "A" && e.hasAttribute("href")) return "link";
    if (tag === "TEXTAREA") return "textbox";
    if (tag === "SELECT") return "combobox";
    if (tag === "INPUT") return { hidden: "", button: "button", submit: "button", reset: "button", image: "button", checkbox: "checkbox", radio: "radio", range: "slider", file: "" }[e.type] ?? "textbox";
    if (e.isContentEditable && !e.parentElement?.isContentEditable) return "textbox";
    return "";
  }
  function name(e, kind) {
    const by = e.getAttribute("aria-labelledby")?.split(/\s+/).map((i) => e.getRootNode().getElementById?.(i)).filter(Boolean).map(text).join(" ");
    const own = by || e.getAttribute("aria-label") || (e.labels?.length ? [...e.labels].map(text).join(" ") : "");
    if (own) return own.trim();
    if (kind === "textbox" || kind === "searchbox") return (e.getAttribute("placeholder") || e.getAttribute("data-placeholder") || e.querySelector?.("[data-placeholder]")?.getAttribute("data-placeholder") || e.title || "").trim();
    if (e.tagName === "INPUT") return (e.value || e.title || "").trim();
    return text(e) || e.querySelector("img[alt]")?.alt || e.querySelector("svg title")?.textContent || e.querySelector("[aria-label]")?.getAttribute("aria-label") || e.title || "";
  }
  function shown(e) {
    const r = e.getBoundingClientRect();
    if (r.width < 3 || r.height < 3) return null;
    return e.checkVisibility?.({ visibilityProperty: true }) === false || e.closest('[aria-hidden="true"], [inert]') ? null : r;
  }
  function* all(root) { for (const e of root.querySelectorAll("*")) { yield e; if (e.shadowRoot) yield* all(e.shadowRoot); } }
  const focused = () => { let e = document.activeElement; while (e?.shadowRoot?.activeElement) e = e.shadowRoot.activeElement; return e && e !== document.body ? e : null; };
  const valueOf = (e) => (e.type === "password" ? "" : e.isContentEditable ? e.innerText.replace(/\n$/, "") : e.value ?? "");
  const box = (e) => (e?.closest?.('[contenteditable]:not([contenteditable="false"])') && e.isContentEditable ? e.closest('[contenteditable]:not([contenteditable="false"])') : e);

  function look() {
    refs.clear();
    const controls = [], frames = [];
    for (const e of all(document)) {
      if (e.tagName === "IFRAME") { const r = shown(e); if (r && r.width > 60 && r.height > 30 && r.bottom > 0 && r.top < innerHeight) frames.push(/challenges\.cloudflare|hcaptcha|recaptcha/.test(e.src) ? "security challenge" : e.title || ""); continue; }
      const kind = role(e);
      if (!kind || controls.length >= 1500) continue;
      const r = shown(e);
      if (!r) continue;
      const id = ++last; refs.set(id, e);
      controls.push({ ref: id, type: TYPE[kind], name: name(e, kind).slice(0, 300), enabled: !(e.disabled || e.getAttribute("aria-disabled") === "true"), password: e.type === "password", value: TYPE[kind] === 50004 || TYPE[kind] === 50003 ? String(valueOf(e)).slice(0, 60000) : "",
        focus: focused() === e, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) });
    }
    return { title: document.title, url: location.href, w: innerWidth || 1280, h: innerHeight || 800, text: (document.body?.innerText || "").slice(0, 400000), controls, frames };
  }
  function press(id) {
    const e = refs.get(id);
    if (!e?.isConnected) return false;
    const kind = role(e), b = box(e);
    if (kind === "textbox" || kind === "searchbox") { b.focus(); return true; }
    e.scrollIntoView({ block: "nearest" });
    const r = e.getBoundingClientRect(), at = { bubbles: true, cancelable: true, composed: true, view: window, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2, button: 0, detail: 1 };
    const p = { ...at, pointerId: 1, pointerType: "mouse", isPrimary: true };
    for (const n of ["pointerover", "pointerenter", "pointermove"]) e.dispatchEvent(new PointerEvent(n, p));
    e.dispatchEvent(new MouseEvent("mouseover", at));
    e.dispatchEvent(new PointerEvent("pointerdown", { ...p, buttons: 1 })); e.dispatchEvent(new MouseEvent("mousedown", { ...at, buttons: 1 }));
    e.focus?.({ preventScroll: true });
    e.dispatchEvent(new PointerEvent("pointerup", p)); e.dispatchEvent(new MouseEvent("mouseup", at));
    e.click();
    return true;
  }
  const squash = (t) => t.replace(/\W+/g, "");
  /** Puts words in the box that has the cursor, first the way a paste does, which rich boxes understand best. */
  function write(words) {
    const e = box(focused());
    if (!e || e.type === "password") return false;
    const had = squash(valueOf(e)), data = new DataTransfer();
    data.setData("text/plain", words);
    const taken = !e.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true, composed: true }));
    if (taken || squash(valueOf(e)) !== had) return true;
    if (document.execCommand("insertText", false, words) && squash(valueOf(e)) !== had) return true;
    if (e.isContentEditable) e.textContent += words;
    else { const proto = e.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(proto, "value").set.call(e, e.value.slice(0, e.selectionStart ?? e.value.length) + words + e.value.slice(e.selectionEnd ?? e.value.length)); }
    e.dispatchEvent(new InputEvent("input", { bubbles: true, data: words, inputType: "insertText" }));
    return true;
  }
  const KEYS = { return: ["Enter", 13], escape: ["Escape", 27], tab: ["Tab", 9], up: ["ArrowUp", 38], down: ["ArrowDown", 40], left: ["ArrowLeft", 37], right: ["ArrowRight", 39], delete: ["Delete", 46], backspace: ["Backspace", 8], space: [" ", 32], home: ["Home", 36], end: ["End", 35], pageup: ["PageUp", 33], pagedown: ["PageDown", 34] };
  function key(which, mods) {
    const e = focused() || document.body, b = box(focused());
    if (mods.includes("control") && which === "a") {
      if (!b) { getSelection().selectAllChildren(document.body); return true; }
      if (b.isContentEditable) getSelection().selectAllChildren(b); else b.select?.();
      return true;
    }
    const [k, code] = KEYS[which] || (which.length === 1 ? [which, which.toUpperCase().charCodeAt(0)] : [null]);
    if (!k) return false;
    const more = { key: k, code: which === "return" ? "Enter" : k, keyCode: code, which: code, bubbles: true, cancelable: true, composed: true, ctrlKey: mods.includes("control"), shiftKey: mods.includes("shift"), altKey: mods.includes("option") };
    const free = e.dispatchEvent(new KeyboardEvent("keydown", more));
    if (free && which === "return") { e.dispatchEvent(new KeyboardEvent("keypress", more)); if (e.tagName === "INPUT" && e.form) e.form.requestSubmit(); else if (e.tagName === "BUTTON" || e.tagName === "A") e.click(); }
    if (free && which === "pagedown") scrollBy(0, innerHeight * 0.85);
    if (free && which === "pageup") scrollBy(0, -innerHeight * 0.85);
    if (free && which === "end" && b?.isContentEditable) getSelection().selectAllChildren(b), getSelection().collapseToEnd();
    if (free && (which === "delete" || which === "backspace") && b) document.execCommand("delete");
    (focused() || document.body).dispatchEvent(new KeyboardEvent("keyup", more));
    return true;
  }
  function files(list) {
    const e = box(focused()) || document.body, data = new DataTransfer();
    for (const f of list) data.items.add(new File([Uint8Array.from(atob(f.data), (c) => c.charCodeAt(0))], f.name, { type: f.type }));
    e.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true, composed: true }));
    return true;
  }
  globalThis.nyenzPage = { look, press, write, key, files, copied: (selection) => { const t = selection ? String(getSelection()) : copied; if (!selection) copied = ""; return t; } };
})();
