// In the page's own world, only in tabs that the app opened.
(() => {
  if (window.__nyenzEarly) return;
  window.__nyenzEarly = true;
  // many chats stop drawing their answer while their tab is behind another window
  Object.defineProperty(document, "hidden", { get: () => false, configurable: true });
  Object.defineProperty(document, "visibilityState", { get: () => "visible", configurable: true });
  document.hasFocus = () => true;
  for (const name of ["visibilitychange", "blur"]) window.addEventListener(name, (e) => { if (e.target === window || e.target === document) e.stopImmediatePropagation(); }, true);
  const draw = window.requestAnimationFrame.bind(window), stop = window.cancelAnimationFrame.bind(window);
  const open = new Map();
  let n = 1e9;
  window.requestAnimationFrame = (f) => { const id = ++n; const go = (t) => { const x = open.get(id); if (!x) return; open.delete(id); stop(x.a); clearTimeout(x.b); f(t); }; open.set(id, { a: draw(go), b: setTimeout(() => go(performance.now()), 60) }); return id; };
  window.cancelAnimationFrame = (id) => { const x = open.get(id); if (x) { open.delete(id); stop(x.a); clearTimeout(x.b); } else stop(id); };
  // the page's Copy buttons: their words go to the app, the person's clipboard stays as it is
  const give = (text) => text && window.dispatchEvent(new CustomEvent("nyenz-copied", { detail: String(text) }));
  if (navigator.clipboard) {
    navigator.clipboard.writeText = async (t) => give(t);
    navigator.clipboard.write = async (items) => { for (const i of items) if (i.types.includes("text/plain")) return give(await (await i.getType("text/plain")).text()); };
  }
  const exec = document.execCommand.bind(document);
  document.execCommand = (cmd, ...more) => {
    if (String(cmd).toLowerCase() !== "copy") return exec(cmd, ...more);
    const box = document.activeElement, data = new DataTransfer(), e = new ClipboardEvent("copy", { clipboardData: data, bubbles: true, cancelable: true });
    (box || document).dispatchEvent(e);
    give(data.getData("text/plain") || (box?.selectionStart != null ? box.value.slice(box.selectionStart, box.selectionEnd) : String(getSelection())));
    return true;
  };
})();
