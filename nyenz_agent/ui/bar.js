"use strict";
// The small bar that stays over everything: Start, Pause, Undo and Stop while a job is shown, and my questions while the app is not in front.
let seen = "", sized = "", busy = false, note = "";

const act = (label, name, args, opt) => btn(label, async () => { note = ""; const r = await say(name, ...args); if (!r.ok) note = r.error; seen = ""; await look(); }, { small: true, ...opt });
async function say(name, ...args) { try { return await window.pywebview.api[name](...args); } catch { return { ok: false, error: "The app did not answer." }; } }
/** The whole bar can be dragged, except where something is pressed. */
const grip = () => h("i", { class: "grip", "aria-hidden": "true" });

function record(b) {
  const word = { ready: "Ready", on: "Watching", paused: "Paused" }[b.state];
  const text = b.state === "ready" ? "Get ready, then press Start" : b.count ? `${b.count} ${b.count === 1 ? "step" : "steps"}. ${b.last}` : b.state === "on" ? "Do the job once, calmly" : "Nothing is watched now";
  return h("div", { class: "strip " + b.state }, grip(), h("i", { class: "dot" }), h("div", { class: "words" }, h("b", {}, word), h("span", {}, note || text)),
    b.state !== "on" && act(b.state === "ready" ? "Start" : "Go on", "record_start", [], { kind: "main-b", ic: "play" }),
    b.state === "on" && act("", "record_pause", [], { ic: "pause", title: "Pause" }),
    b.state !== "ready" && act("", "record_undo", [], { ic: "undo", title: "Undo the last step", disabled: !b.count }),
    b.state !== "ready" && act("Stop", "stop_record", [], { ic: "square", kind: b.state === "on" ? "main-b" : "" }),
    b.state === "ready" && act("", "record_cancel", [], { ic: "x", title: "Close" }));
}
const TITLE = { approve: "May I do this?", check: "Human check", sign_in: "Please sign in", question: "A question for you", me: "Your turn", cut_off: "The laptop went off", click: "I need a click", stuck: "This step didn't work", yours: "Your turn" };
function question(b) {
  const answer = (label, v, opt) => act(label, "reply", [b.id, v], opt);
  const open = act("Open the app", "open_app", [], { ic: "app-window" });
  const buttons = b.wants_text ? [open]
    : b.kind === "approve" ? [answer("No", "no", { ic: "x" }), answer("Yes, do it", "yes", { kind: "main-b", ic: "check" })]
    : ["stuck", "yours"].includes(b.kind) ? [answer("Skip", "skip", { ic: "arrow-right" }), answer(b.kind === "yours" ? "You do it" : "Try again", "again", { ic: "rotate-ccw" }), answer("I did it", "done", { kind: "main-b", ic: "check" })]
    : [b.parked && ["cut_off", "click", "me"].includes(b.kind) && answer("Do it again", "again", { ic: "rotate-ccw" }), answer("Continue", "", { kind: "main-b", ic: "play" })];
  return h("div", { class: "note" }, h("header", {}, grip(), icon("hand"), h("b", { class: "grow" }, TITLE[b.kind] || "I need you"), h("span", { class: "from" }, b.name + (b.more ? `, ${b.more} more` : "")), act("", "bar_close", [], { ic: "x", title: "Hide this" })),
    h("p", {}, b.message), note && h("p", { class: "bad" }, note),
    h("div", { class: "row end" }, b.page && act("Show the page", "show_page", [b.id], { ic: "app-window" }), b.copy && act("Copy the text", "copy_text", [b.copy], { ic: "copy" }), buttons));
}
async function look() {
  if (busy) return;
  busy = true;
  const r = await say("bar");
  busy = false;
  if (!r.ok) return;
  document.documentElement.dataset.theme = r.theme; document.documentElement.classList.toggle("calm", !!r.calm);
  const now = JSON.stringify([r.bar, note]);
  if (now === seen) return;
  seen = now;
  const spot = $("#bar");
  spot.replaceChildren(...(r.bar ? [r.bar.mode === "record" ? record(r.bar) : question(r.bar)] : []));
  const inside = spot.firstChild?.getBoundingClientRect();
  if (inside) { const size = [Math.ceil(inside.width), Math.ceil(inside.height)]; if (sized !== size.join()) { sized = size.join(); await say("bar_size", ...size); } }
}
document.addEventListener("pointerdown", (e) => { if (!e.target.closest("button")) say("bar_drag"); });
document.addEventListener("contextmenu", (e) => e.preventDefault());
let timer = 0;
/** Asks for news only while the bar shows. The app wakes it. */
window.nyenzBar = (on) => { clearInterval(timer); if (on) { look(); timer = setInterval(look, 350); } else { sized = ""; seen = ""; $("#bar").replaceChildren(); } };
const ready = () => { window.nyenzReady = true; };
if (window.pywebview?.api?.bar) ready(); else window.addEventListener("pywebviewready", ready);
