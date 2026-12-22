"use strict";
let S = null;          // the newest state from the app
let page = "work";
let live = [];         // parts of the page that redraw when their own facts change
let openRun = "";      // the task whose details are shown
let lit = "";          // a new row is lit for a moment

/** A part that redraws only when `facts()` changes, so typing and scrolling are never disturbed. */
function part(facts, draw, props) {
  const el = h("div", props || { style: "display:contents" });
  let seen;
  const go = () => { const now = JSON.stringify(facts()); if (now === seen) return; seen = now; const kids = [draw()].flat(3).filter(Boolean); el.replaceChildren(...kids); };
  live.push(go); go();
  return el;
}

const PAGES = {
  work: { name: "Work", ic: "play", draw: drawWork },
  chats: { name: "Chats", ic: "messages-square", draw: drawChats },
  saved: { name: "Saved tasks", ic: "list-checks", draw: drawSaved },
  answers: { name: "Answers", ic: "history", draw: drawAnswers },
  brain: { name: "AI brain", ic: "brain", draw: drawBrain },
  settings: { name: "Settings", ic: "settings", draw: drawSettings },
};
const STATUS = {
  queued: ["In line", "wait"], running: ["Working", "good"], needs_you: ["Needs you", "wait"], parked: ["Waiting for you", "wait"],
  done: ["Finished", "good"], failed: ["Stopped by a problem", "bad"], stopped: ["Stopped", "quiet"],
};
const OPEN = ["queued", "running", "needs_you", "parked"];
const runs = () => S.runs;
const waiting = () => runs().filter((r) => r.ask).length;

function go(to) {
  closeDrop(); page = to; live = live.filter((f) => f.keep);
  $("#main").replaceChildren(...PAGES[to].draw());
  $("#main").scrollTop = 0;
  drawSide();
}
function drawSide() {
  const n = waiting();
  $("#side").replaceChildren(h("div", { class: "brand" }, h("img", { src: "icon.png", alt: "" }), h("span", {}, "Nyenz Agent")),
    ...Object.entries(PAGES).map(([id, p]) => h("button", { class: "nav" + (id === page ? " on" : ""), "aria-label": p.name, "aria-current": id === page ? "page" : null, onclick: () => go(id) },
      icon(p.ic), h("span", {}, p.name), id === "work" && n > 0 && h("b", {}, n))),
    h("div", { class: "foot" }, h("strong", {}, S.brain.ready ? S.brain.name : "No AI brain yet"), h("span", {}, S.paused ? "Paused" : S.current ? "Working" : "Ready"), h("span", { class: "mono" }, "v" + S.version)));
}
const head = (title, text, ...right) => h("header", { class: "bar" }, h("h1", {}, title), right, text && h("p", {}, text));

// ------------------------------------------------------------------ Work
let taskText = "", workTab = "open";
function drawWork() {
  const box = input(taskText, (v) => (taskText = v), { area: true, place: "Example: open Notepad and write my shopping list: milk, bread, eggs" });
  const start = async () => {
    if (!taskText.trim()) return wrong(box, "Write what I should do first.");
    const r = await ask("start_task", taskText);
    if (r.ok) { taskText = ""; box.value = ""; workTab = "open"; await added(r.id); }
  };
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) start(); });
  return [
    head("Work", "", part(() => [S.paused], () => btn(S.paused ? "Go on" : "Pause everything", async () => { await ask("pause", !S.paused); await refresh(); }, { ic: S.paused ? "play" : "pause" }))),
    part(() => [S.update.state, S.update.version, S.update.percent, S.update.error, S.current], drawUpdate),
    part(nowFacts, drawNow),
    h("section", { class: "card" }, field("What should I do?", box),
      part(() => [S.brain], () => h("div", { class: "row" }, h("span", { class: "hint grow" }, S.brain.ready ? "Open, scroll, type and press commands work without AI. For the rest I use " + S.brain.name + "."
        : "Simple commands such as open Notepad work now. For bigger jobs, set up the AI brain first."), !S.brain.ready && btn("Set up AI brain", () => go("brain"), { ic: "brain" }), btn("Start", start, { kind: "main-b", ic: "play" })))),
    part(() => [workTab, runs().map((r) => [r.id, r.status, r.at, r.name, r.ask && r.ask.message, r.error]), openRun, lit], drawRuns, { style: "display:flex;flex-direction:column;gap:var(--gap);min-height:230px;flex:1 0 auto" }),
  ];
}
async function added(id) {
  lit = id; openRun = ""; await refresh(); toast("Added. I start right away when nothing else is running.");
  setTimeout(() => { if (lit === id) { lit = ""; redraw(); } }, 3500);
}
const nowRun = () => runs().find((r) => r.id === S.current);
const asking = () => runs().filter((r) => r.ask).sort((a, b) => (a.id === S.current ? -1 : b.id === S.current ? 1 : 0));
let nowLog = [];
const nowFacts = () => { const r = nowRun(); return [r && [r.id, r.now, r.at, r.total, r.status], asking().map((a) => [a.id, a.ask, a.status]), S.paused, nowLog.length && nowLog.at(-1), S.warning]; };
function drawNow() {
  const r = nowRun(), waits = asking();
  if (!r && !waits.length) return h("section", { class: "panel" }, h("h2", {}, S.paused ? "Everything is paused" : "Ready for work"),
    h("p", { class: "hint" }, "You can leave the laptop on: tasks run one after the other. Press Esc twice to stop a task at once."));
  return h("section", { class: "panel" }, r && [
    h("div", { class: "row" }, r.status === "running" && !S.paused && h("i", { class: "beat" }), h("h2", { class: "grow" }, r.name), h("span", { class: "mono" }, `step ${Math.min(r.at + 1, r.total)} of ${r.total}`),
      btn("Stop", async () => { await ask("stop", r.id); await refresh(); }, { ic: "square", small: true })),
    h("p", { class: "hint", style: "margin:4px 0 12px" }, r.status === "needs_you" ? "Waiting for you" : r.now || "Working"), bar(r.at / r.total)],
  waits.map(drawAsk),
  r && nowLog.length > 0 && h("div", { class: "log", style: "margin-top:14px" }, nowLog.slice(-4).map(logLine)),
  S.warning && h("p", { class: "wait", style: "margin-top:10px" }, S.warning));
}
const logLine = (l) => h("div", { class: { step: "begin", good: "good", bad: "bad", warn: "wait", ask: "wait", quiet: "quiet" }[l.tone] || "" }, h("time", {}, clock(l.t)), h("span", {}, l.text));
const typed = {};
function drawAsk(r) {
  const a = r.ask, say = async (v) => { delete typed[r.id]; await ask("reply", r.id, v); await refresh(); };
  const title = { approve: "May I do this?", check: "Human check", sign_in: "Please sign in", question: "A question for you", me: "Your turn", cut_off: "The laptop went off", click: "I need a click" }[a.kind] || "I need you";
  const answer = a.wants_text && input(typed[r.id], (v) => (typed[r.id] = v), { place: "Your answer (or do it yourself and press Continue)" });
  if (answer) answer.addEventListener("keydown", (e) => e.key === "Enter" && say(typed[r.id] || ""));
  return h("div", { class: "glass ask" }, h("div", { class: "row" }, icon("hand"), h("b", { class: "grow wait" }, title), r.status === "parked" && h("span", { class: "hint" }, r.name)),
    h("p", {}, a.message), a.window && h("span", { class: "hint" }, "In: " + a.window), answer,
    h("div", { class: "row end" }, a.copy && btn("Copy the text", async () => { if ((await ask("copy_text", a.copy)).ok) toast("Copied. Now paste it with Ctrl+V."); }, { ic: "copy" }),
      r.status === "parked" && btn("Stop task", async () => { await ask("stop", r.id); await refresh(); }, { ic: "square" }),
      a.kind === "approve" ? [btn("No", () => say("no"), { ic: "x" }), btn("Yes, do it", () => say("yes"), { kind: "main-b", ic: "check" })]
        : [r.status === "parked" && ["cut_off", "click", "me"].includes(a.kind) && btn("Do it again", () => say("again"), { ic: "rotate-ccw" }), btn("Continue", () => say(typed[r.id] || ""), { kind: "main-b", ic: "play" })]));
}
function drawRuns() {
  const sets = { open: runs().filter((r) => OPEN.includes(r.status)), done: runs().filter((r) => r.status === "done"), other: runs().filter((r) => ["failed", "stopped"].includes(r.status)) };
  const list = sets[workTab], names = { open: "Nothing is in line. Write a task above, or start one from Chats or Saved tasks.", done: "No task has finished yet.", other: "Nothing has been stopped." };
  return [tabs(workTab, [{ id: "open", name: "Open", count: sets.open.length }, { id: "done", name: "Finished", count: sets.done.length }, { id: "other", name: "Stopped", count: sets.other.length }], (v) => { workTab = v; redraw(); }),
    h("div", { class: "list", style: "max-height:44dvh" }, list.length ? list.map((r) => h("button", { class: "line" + (lit === r.id ? " lit" : ""), onclick: () => showRun(r.id) },
      h("span", { class: "t" }, h("b", {}, r.name), h("small", {}, r.error || (r.ask ? r.ask.message : `${day(r.created)}, step ${Math.min(r.at + (r.status === "done" ? 0 : 1), r.total)} of ${r.total}`))),
      h("span", { class: "st " + STATUS[r.status][1] }, STATUS[r.status][0]))) : h("p", { class: "empty" }, names[workTab]))];
}
function drawUpdate() {
  const u = S.update;
  if (!["available", "downloading", "installing"].includes(u.state)) return S.went_back && h("section", { class: "card" }, h("b", {}, `Version ${S.went_back} did not work on this laptop`),
    h("p", { class: "hint" }, "I put your old version back by myself. Nothing was lost. The next update will be tried as usual."));
  return h("section", { class: "card" }, h("div", { class: "row" }, h("div", { class: "grow" }, h("b", {}, `Version ${u.version} is ready`), h("p", { class: "hint" }, u.error || (u.state === "available" ? "Your tasks and answers are kept. If the new version doesn't work, the old one comes back by itself."
    : u.state === "downloading" ? `Downloading, ${u.percent}%` : "Installing. The app closes and opens again."))), u.state === "available" && btn("Update now", async () => { await ask("install_update"); await refresh(); }, { kind: "main-b", ic: "download" })), u.state === "downloading" && bar(u.percent / 100));
}

// ------------------------------------------------------------------ one task
async function showRun(id) {
  const r = await ask("run", id);
  if (!r.ok) return;
  if (page !== "answers") { page = "answers"; }
  openRun = id; go("answers");
}
function drawAnswers() {
  if (openRun) return drawRun(openRun);
  return [head("Answers", "Everything your finished tasks brought back."),
    part(() => runs().filter((r) => !OPEN.includes(r.status)).map((r) => [r.id, r.status]), () => {
      const list = runs().filter((r) => !OPEN.includes(r.status));
      return h("div", { class: "list" }, list.length ? list.map((r) => h("button", { class: "line", onclick: () => { openRun = r.id; go("answers"); } }, h("span", { class: "t" }, h("b", {}, r.name), h("small", {}, day(r.created))),
        h("span", { class: "st " + STATUS[r.status][1] }, STATUS[r.status][0]))) : h("p", { class: "empty" }, "No answers yet. They appear here when a task finishes."));
    }),
    S.old_results && h("div", { class: "row" }, btn("Open answers from the old version", () => ask("open_folder", "old"), { ic: "history" }))];
}
function drawRun(id) {
  let full = null;
  const box = h("div", { style: "display:contents" });
  const load = async () => { const r = await ask("run", id); if (!r.ok) { openRun = ""; return go("answers"); } full = r.run; draw(); };
  const row = () => runs().find((r) => r.id === id);
  const draw = () => {
    const open = OPEN.includes(full.status);
    box.replaceChildren(head(full.name, "", btn("Back", () => { openRun = ""; go("answers"); }, { ic: "arrow-left" })),
      h("div", { class: "card" }, h("div", { class: "row" }, h("b", { class: "grow " + STATUS[full.status][1] }, STATUS[full.status][0] + (full.error ? ": " + full.error : "")),
        open && btn("Stop", async () => { await ask("stop", id); await refresh(); }, { ic: "square" }),
        ["failed", "stopped"].includes(full.status) && btn("Go on from this step", () => again(false), { kind: "main-b", ic: "play" }), !open && btn("Do it all again", () => again(true), { ic: "refresh-cw" }),
        full.order.length > 0 && btn("Save as a file", async () => { const r = await ask("export", id); if (r.ok && r.path) toast("Saved: " + r.path); }, { ic: "save" }),
        !open && btn("Delete", async () => { if (!(await ask("delete_run", id)).ok) return; openRun = ""; await refresh(); go("answers"); toast("Deleted.", "good", { name: "Bring it back", run: async () => { await ask("restore_run", id); await refresh(); } }); }, { ic: "trash-2" }))),
      full.order.length ? h("div", { class: "answers" }, full.order.map((name) => h("section", { class: "card answer" }, h("div", { class: "row" }, h("h2", { class: "grow" }, name),
        btn("Copy", async () => { if ((await ask("copy_text", full.saved[name])).ok) toast("Copied."); }, { ic: "copy", small: true })), h("pre", { tabindex: "0" }, full.saved[name])))) : "",
      full.saved.Result && !full.order.includes("Result") ? h("section", { class: "card answer" }, h("h2", {}, "Result"), h("pre", {}, full.saved.Result)) : "",
      h("section", { class: "card" }, h("h2", {}, "What happened"), h("div", { class: "log", style: "max-height:320px" }, full.log.map(logLine))));
  };
  const again = async (start) => { const r = await ask("again", id, start); if (r.ok) { openRun = ""; workTab = "open"; await refresh(); go("work"); } };
  let seen = "";
  live.push(() => { const r = row(); if (!r) return; const now = JSON.stringify([r.status, r.at, r.now]); if (now !== seen) { seen = now; load(); } });
  load();
  return [box];
}

// ------------------------------------------------------------------ Chats
const SITES = [["ChatGPT", "https://chatgpt.com/"], ["Claude", "https://claude.ai/new"], ["Gemini", "https://gemini.google.com/app"], ["DeepSeek", "https://chat.deepseek.com/"], ["Qwen", "https://chat.qwen.ai/"], ["Grok", "https://grok.com/"], ["Copilot", "https://copilot.microsoft.com/"]];
let plan = null, installed = [];
const newChat = (n) => ({ name: SITES[n % SITES.length][0], url: SITES[n % SITES.length][1], browser: S.settings.browser || installed[0]?.id || "", profile: "", question: "" });
function drawChats() {
  const box = h("div", { style: "display:contents" });
  const draw = () => {
    const mode = plan.mode, about = { same: "Every chat gets the same question. Their answers come back side by side.", each: "Every chat gets its own question at the same time.", pass: "The first chat answers. Its answer goes to the next chat, and so on. I copy and paste for you." }[mode];
    const q = input(plan.question, (v) => (plan.question = v), { area: true, place: mode === "pass" ? "The first question, sent to the first chat" : "Your question" });
    const start = async () => {
      if (mode !== "each" && !plan.question.trim()) return wrong(q, "Write the question first.");
      const r = await ask("start_chats", plan);
      if (r.ok) { workTab = "open"; go("work"); await added(r.id); }
    };
    box.replaceChildren(head("Chats", about),
      tabs(mode, [{ id: "same", name: "Same question" }, { id: "each", name: "A question each" }, { id: "pass", name: "Pass answers along" }], (v) => { plan.mode = v; draw(); }),
      h("section", { class: "card" }, plan.chats.map((c, i) => chatRow(c, i, draw)), h("div", { class: "row" }, plan.chats.length < 6 && btn("Add a chat", () => { plan.chats.push(newChat(plan.chats.length)); draw(); }, { ic: "plus" }),
        h("span", { class: "hint grow" }, "I use your own browser, where you are signed in already. If a page asks you to prove you are human, you click it and I carry on."))),
      mode !== "each" && h("section", { class: "card" }, field(mode === "pass" ? "First question" : "Question", q),
        mode === "pass" && h("div", { class: "cols" }, field("Words to put before each passed answer", input(plan.note, (v) => (plan.note = v), { place: "Example: Improve this answer:" })),
          field("How many rounds", pick(String(plan.rounds), Array.from({ length: 10 }, (_, i) => ({ id: String(i + 1), name: i ? `${i + 1} rounds` : "1 round" })), (v) => (plan.rounds = +v))))),
      h("div", { class: "row end" }, btn("Start", start, { kind: "main-b", ic: "play" })));
  };
  (async () => {
    if (!plan) {
      const [b, last] = [await ask("browsers"), await ask("last_chats")];
      installed = b.browsers || [];
      plan = { mode: "same", question: "", note: "", rounds: 1, chats: [], ...(last.plan || {}) };
      if (!plan.chats.length) plan.chats = [newChat(0), newChat(1)];
    }
    draw();
  })();
  return [box];
}
function chatRow(c, i, draw) {
  const known = SITES.find((s) => s[1] === c.url), b = installed.find((x) => x.id === c.browser);
  return h("div", { class: "step" }, h("span", { class: "n" }, i + 1), h("div", { class: "fields" },
    field("Chat", pick(known ? known[1] : "other", [...SITES.map((s) => ({ id: s[1], name: s[0] })), { id: "other", name: "Another site" }], (v) => { const s = SITES.find((x) => x[1] === v); c.url = s ? s[1] : ""; c.name = s ? s[0] : ""; draw(); })),
    !known && field("Name", input(c.name, (v) => (c.name = v), { place: "My chat", max: 40 })), !known && field("Web address", input(c.url, (v) => (c.url = v), { place: "https://...", max: 400 })),
    field("Browser", pick(c.browser, installed.map((x) => ({ id: x.id, name: x.name })), (v) => { c.browser = v; c.profile = ""; draw(); }, { place: "Usual browser", disabled: !installed.length })),
    b?.profiles.length > 1 && field("Account", pick(c.profile, [{ id: "", name: "Last used" }, ...b.profiles.map((p) => ({ id: p.folder, name: p.name }))], (v) => (c.profile = v))),
    plan.mode === "each" && field("Its question", input(c.question, (v) => (c.question = v), { area: true }), "", true)),
  h("div", { class: "acts" }, plan.chats.length > 1 && btn("", () => { plan.chats.splice(i, 1); draw(); }, { ic: "trash-2", title: "Remove this chat" })));
}

// ------------------------------------------------------------------ Saved tasks
const KINDS = {
  do: ["Do something (AI)", "Say it in your own words"], open: ["Open", "A website, app or folder"], send: ["Ask a chat", "Paste a question and send it"], read: ["Wait for the answer", "Save what the chat answers"],
  copy: ["Copy", "Save selected text"], paste: ["Paste text", "Where the cursor is"], press: ["Press keys", "Such as ctrl+t"], wait: ["Wait", "Some seconds"], me: ["Wait for me", "I do something myself"],
};
let draft = null, savedCopy = "";
const fresh = () => ({ name: "", steps: [{ kind: "open", what: "", window: "", slot: "as_is" }] });
const changed = () => draft && JSON.stringify(draft) !== savedCopy;
function drawSaved() {
  const box = h("div", { style: "display:contents" });
  const edit = (t) => { draft = structuredClone(t); savedCopy = JSON.stringify(draft); draw(); };
  const draw = async () => {
    if (draft) return box.replaceChildren(...editor(draw, box));
    const r = await ask("tasks");
    box.replaceChildren(head("Saved tasks", "Build a task once, then start it with one press.", btn("New task", () => edit(fresh()), { kind: "main-b", ic: "plus" })),
      h("div", { class: "list" }, r.tasks?.length ? r.tasks.map((t) => h("div", { class: "line" }, h("span", { class: "t" }, h("b", {}, t.name), h("small", {}, `${t.steps.length} ${t.steps.length === 1 ? "step" : "steps"}`)),
        btn("Start", async () => { const s = await ask("start_steps", t.name, t.steps); if (s.ok) { workTab = "open"; go("work"); await added(s.id); } }, { ic: "play", small: true }),
        btn("", () => edit(t), { ic: "pencil", title: "Change " + t.name }),
        btn("", async () => { await ask("delete_task", t.id); toast("Deleted " + t.name + ".", "good", { name: "Bring it back", run: async () => { await ask("restore_task", t.id); if (page === "saved" && !draft) draw(); } }); draw(); }, { ic: "trash-2", title: "Delete " + t.name })))
        : h("p", { class: "empty" }, "No saved tasks yet. Press New task to build your first one.")));
  };
  draw();
  return [box];
}
function editor(draw) {
  const names = () => [...new Set(draft.steps.filter((s) => s.kind === "open" && s.window).map((s) => s.window))];
  const save = async () => { if (!draft.name.trim()) { wrong(title, "Give the task a name."); return null; } const r = await ask("save_task", draft); if (!r.ok) return null; draft = r.task; savedCopy = JSON.stringify(draft); toast("Saved."); return draft; };
  const title = input(draft.name, (v) => (draft.name = v), { place: "Example: Morning windows", max: 80 });
  const move = (i, by) => { const [s] = draft.steps.splice(i, 1); draft.steps.splice(i + by, 0, s); draw(); };
  return [head(draft.id ? "Change task" : "New task", "", btn("Back", async () => { if (changed() && !(await confirmBox("Leave without saving?", "The changes you made to this task will be lost.", "Leave"))) return; draft = null; draw(); }, { ic: "arrow-left" })),
    h("section", { class: "card" }, field("Name", title)),
    h("section", { class: "card" }, draft.steps.map((s, i) => h("div", { class: "step" }, h("span", { class: "n" }, i + 1), h("div", { class: "fields" }, stepFields(s, names, draw)),
      h("div", { class: "acts" }, btn("", () => move(i, -1), { ic: "arrow-up", title: "Move up", disabled: i === 0 }), btn("", () => move(i, 1), { ic: "arrow-down", title: "Move down", disabled: i === draft.steps.length - 1 }),
        btn("", () => { draft.steps.splice(i, 1); draw(); }, { ic: "trash-2", title: "Remove step", disabled: draft.steps.length === 1 })))),
    h("div", { class: "row" }, btn("Add a step", () => { draft.steps.push({ kind: "do", text: "" }); draw(); }, { ic: "plus" }), h("span", { class: "hint grow" }, "To use saved text in a later step, write its name in double curly brackets, like {{ChatGPT}}."))),
    h("div", { class: "row end" }, btn("Save", save, { ic: "save" }), btn("Save and start", async () => { const t = await save(); if (!t) return; const r = await ask("start_steps", t.name, t.steps); if (r.ok) { draft = null; workTab = "open"; go("work"); await added(r.id); } }, { kind: "main-b", ic: "play" }))];
}
function stepFields(s, names, draw) {
  const text = (label, key, place, opt = {}) => field(label, input(s[key], (v) => (s[key] = v), { place, area: opt.area, max: opt.max }), opt.hint, opt.wide);
  const win = (label = "In which window") => field(label, pick(s.window || "", [...(["send", "read"].includes(s.kind) ? [] : [{ id: "", name: "The one in front" }]), ...names().map((n) => ({ id: n, name: n }))], (v) => (s.window = v), { place: names().length ? "Choose" : "Name a window in an Open step" }));
  const kind = field("Step", pick(s.kind, Object.entries(KINDS).map(([id, [name, about]]) => ({ id, name, about })), (v) => { for (const k of Object.keys(s)) if (k !== "kind" && k !== "window" && k !== "text") delete s[k]; s.kind = v; if (v === "open") s.slot = "as_is"; if (v === "wait") s.seconds = 5; if (v === "copy") s.what = "selection"; draw(); }));
  return [kind, ...({
    open: () => [text("What", "what", "chatgpt.com, Notepad, Downloads..."), text("Call this window", "window", "Example: Notes", { max: 60 }),
      field("Place", pick(s.slot || "as_is", [{ id: "as_is", name: "Leave as it opens" }, { id: "left", name: "Left half" }, { id: "right", name: "Right half" }, { id: "full", name: "Whole screen" }], (v) => (s.slot = v)))],
    send: () => [win("Which chat"), text("Question", "text", "", { area: true, wide: true })],
    read: () => [win("Which chat"), text("Save the answer as", "save", s.window || "Answer", { max: 60 })],
    copy: () => [win(), field("Copy", pick(s.what || "selection", [{ id: "selection", name: "What is selected" }, { id: "all", name: "Everything (Ctrl+A)" }], (v) => (s.what = v))), text("Save as", "save", "Copied", { max: 60 })],
    paste: () => [win(), text("Text", "text", "", { area: true, wide: true })], press: () => [win(), text("Keys", "keys", "ctrl+t", { max: 40 })],
    wait: () => [field("Seconds", input(String(s.seconds || 5), (v) => (s.seconds = parseInt(v.replace(/\D/g, ""), 10) || 0), { max: 5 }))],
    me: () => [text("Tell me", "message", "Example: Check the text, then press Continue", { wide: true })], do: () => [text("What should I do?", "text", "Example: Search for shoes on this page", { area: true, wide: true })],
  }[s.kind]())];
}

// ------------------------------------------------------------------ AI brain
function drawBrain() {
  const results = h("div", { style: "display:contents" });
  const load = async () => {
    const r = await ask("test_results");
    results.replaceChildren(r.results?.length ? h("div", { style: "overflow:auto;scrollbar-width:none" }, h("table", { class: "table" }, h("tr", {}, ["Brain", "Right", "Reading names", "Reading a picture", "Ran on"].map((t) => h("th", {}, t))),
      r.results.map((x) => h("tr", {}, h("td", {}, h("b", {}, x.brain), h("div", { class: "hint" }, x.error || day(x.at))), h("td", { class: "mono " + (x.right >= 4 ? "good" : x.right >= 3 ? "wait" : "bad") }, x.error ? "" : `${x.right} of ${x.of}`),
        h("td", { class: "mono" }, x.plain != null ? x.plain + " s" : ""), h("td", { class: "mono" }, x.picture != null ? x.picture + " s" : ""), h("td", {}, x.error ? "" : x.graphics == null ? "Online" : x.graphics ? h("span", { class: "good" }, "Graphics chip") : h("span", { class: "wait" }, "Processor"))))))
      : h("p", { class: "hint" }, "No test yet. The test gives a brain five small jobs with known answers. Nothing on your screen is touched."));
  };
  load();
  let was = false;
  live.push(() => { const now = !!S.test?.running; if (was && !now) load(); was = now; });
  const test = (id) => async () => { await ask("start_test", id); await refresh(); };
  return [
    head("AI brain", "The brain decides what to press when a task is more than a simple command."),
    h("div", { class: "cols" },
      h("section", { class: "panel" }, h("h2", {}, "On this laptop"), h("p", { class: "hint", style: "margin-bottom:12px" }, "Free and private. Works without internet after one download."),
        part(() => [S.local.models, S.local.download, S.local.graphics, S.local.free > 0, S.settings.allow_processor, S.test?.running], drawLocal, { style: "display:grid;gap:12px" })),
      h("section", { class: "card" }, h("h2", {}, "Online"), h("p", { class: "hint" }, "Faster and smarter, with a free daily limit."),
        part(() => [S.settings.online_ok], () => h("div", { class: "set" }, h("div", {}, h("b", {}, "Use online brains"), h("span", { class: "hint" }, "Pictures and text of the window I work in go to Google or OpenRouter. Keep the ERP, banking and passwords off the screen.")),
          toggle(S.settings.online_ok, async (v) => { const r = await ask("set", "online_ok", v); await refresh(); return r.ok; }, "Use online brains"))),
        part(() => [S.online.map((o) => [o.has_key, o.resting > 0]), S.settings.online_ok, S.test?.running], () => S.online.map((o) => keyRow(o, test)), { style: "display:grid;gap:14px" }),
        part(() => [S.settings.brain_order], () => field("Which brain first", pick(S.settings.brain_order, [{ id: "online_first", name: "Online first, laptop as backup" }, { id: "local_only", name: "Only this laptop (private)" }], async (v) => { await ask("set", "brain_order", v); await refresh(); }))))),
    h("section", { class: "card" }, h("h2", {}, "Speed test"), part(() => [S.test], () => S.test?.running && h("div", { style: "display:grid;gap:9px" }, h("div", { class: "row" }, h("span", { class: "grow" }, `${S.test.brain}: ${S.test.done ? `job ${S.test.done} of ${S.test.of} done` : "waking up the brain"}`), btn("Stop", () => ask("stop_test"), { ic: "square", small: true })), bar(S.test.done / S.test.of))), results),
  ];
  function drawLocal() {
    const L = S.local, d = L.download, g = L.graphics;
    return [
      h("div", { class: "glass row" }, h("span", { class: "grow" }, "Graphics chip: ", g == null ? h("span", { class: "wait" }, "checking...") : g.length ? h("b", { class: "good" }, g[0].name) : h("b", { class: "wait" }, "not found")), btn("Check again", async () => { await ask("check_graphics"); await refresh(); }, { small: true, ic: "refresh-cw" })),
      g && !g.length && h("div", { class: "row" }, h("span", { class: "grow hint" }, "Update the Intel graphics driver, then check again. Or let it use the processor, which is slower."), toggle(S.settings.allow_processor, async (v) => { const r = await ask("set", "allow_processor", v); await refresh(); return r.ok; }, "Allow the processor")),
      ...L.models.map((m) => {
        const mine = d && d.model === m.id && !d.finished;
        return h("div", { class: "glass", style: "display:grid;gap:9px" }, h("div", { class: "row" }, h("div", { class: "grow" }, h("b", {}, `${m.label}: ${m.name}`), h("div", { class: "hint" }, `${m.about} ${gb(m.size)}.`)),
          m.installed ? [m.chosen ? h("span", { class: "st good" }, "In use") : btn("Use", async () => { await ask("set", "local_model", m.id); await refresh(); }, { small: true }), m.chosen && btn("Speed test", test("local"), { small: true, ic: "gauge", disabled: !!S.test?.running }),
            btn("", async () => { if (await confirmBox("Remove this model?", `${m.name} leaves this laptop and frees ${gb(m.size)}. You can download it again.`, "Remove")) { await ask("remove_model", m.id); await refresh(); } }, { small: true, ic: "trash-2", title: "Remove " + m.name })]
            : mine && !d.error ? btn("Stop", async () => { await ask("stop_download"); await refresh(); }, { small: true, ic: "square" }) : btn(mine ? "Go on" : "Download", async () => { await ask("download_model", m.id); await refresh(); }, { small: true, ic: "download", kind: m.id === "tiny" ? "main-b" : "", disabled: !!d && !d.finished && !d.error })),
        mine && !d.error && [bar(d.done / d.total), h("span", { class: "mono" }, d.done >= d.total ? "Checking the file" : `${gb(d.done)} of ${gb(d.total)}` + (d.speed > 0 ? `, ${gb(d.speed)} a second, about ${Math.max(1, Math.round((d.total - d.done) / d.speed / 60))} min left` : ""))], mine && d.error && h("span", { class: "bad" }, d.error));
      })];
  }
}
let editKey = "";
function keyRow(o, test) {
  let value = "";
  const box = input("", (v) => (value = v), { secret: true, place: "Paste the key here", max: 400 });
  const save = async () => { if (!value.trim()) return wrong(box, "Paste the key first."); if (!(await ask("save_key", o.id, value)).ok) return; editKey = ""; if (S.settings.online_ok) { const r = await ask("test_key", o.id); if (r.ok) toast(`${o.name} works. It answered in ${r.seconds} seconds.`); } else toast("Key saved. Turn on online brains to use it."); await refresh(); };
  const has = o.has_key && editKey !== o.id;
  return h("div", { style: "display:grid;gap:8px" }, h("div", { class: "row" }, h("b", { class: "grow" }, o.name), h("span", { class: "st " + (o.has_key ? (o.resting ? "wait" : "good") : "quiet") }, o.has_key ? (o.resting ? "Free limit reached, resting" : "Key saved") : "No key yet")),
    has ? h("div", { class: "row" }, btn("Speed test", test(o.id), { small: true, ic: "gauge", disabled: !!S.test?.running || !S.settings.online_ok }), btn("Remove key", async () => { await ask("save_key", o.id, ""); await refresh(); }, { small: true, ic: "trash-2" }))
      : h("div", { class: "row" }, h("div", { class: "grow" }, box), btn("Save", save, { ic: "key-round" }), btn("Get a free key", () => ask("open_page", o.id), {})));
}

// ------------------------------------------------------------------ Settings
const THEMES = [["cream", "Cream and navy", ["#F2F2EC", "#15397A", "#E4E3DD", "#F26A0D"]], ["graphite", "Graphite night", ["#17181B", "#34373D", "#2C2F34", "#F0813A"]], ["forest", "Forest and gold", ["#EEF1EA", "#2C5337", "#DFE4DA", "#E0A326"]]];
function drawSettings() {
  const set = async (k, v) => { const r = await ask("set", k, v); await refresh(); return r.ok; };
  const row = (name, about, control, wide) => h("div", { class: "set" }, h("div", {}, h("b", {}, name), about && h("span", { class: "hint" }, about)), h("div", { class: wide ? "side-c" : "" }, control));
  const flip = (k, name, about) => row(name, about, toggle(S.settings[k], (v) => set(k, v), name));
  const choose = (k, name, about, list) => row(name, about, pick(S.settings[k], list, (v) => set(k, v)), true);
  const num = (k, list, unit) => list.map((n) => ({ id: n, name: `${n} ${unit}` }));
  const browserBox = h("div", { style: "display:contents" });
  ask("browsers").then((r) => { installed = r.browsers || []; browserBox.replaceChildren(choose("browser", "Browser for websites", "Choose the one where you are signed in.", [{ id: "", name: "First one found" }, ...installed.map((b) => ({ id: b.id, name: b.name }))])); });
  return [head("Settings"), h("div", { class: "cols" },
    h("div", { class: "stack" }, h("section", { class: "card" }, h("h2", {}, "Look"), part(() => [S.settings.theme], () => THEMES.map(([id, name, c]) => h("button", { class: "theme" + (S.settings.theme === id ? " on" : ""), "aria-pressed": String(S.settings.theme === id), onclick: async () => { document.documentElement.dataset.theme = id; await set("theme", id); } },
      h("div", { class: "pic", style: `background:${c[0]}` }, h("div", { style: `background:${c[1]}` }), h("div", {}, h("span", { style: `background:${c[2]}` }), h("span", { style: `background:${c[2]}` }), h("span", { style: `background:${c[3]};width:45%` }))), name)), { class: "themes" }),
      flip("calm", "Less movement", "Turns the small animations off.")),
    h("section", { class: "card" }, h("h2", {}, "Updates and help"), h("div", {}, flip("auto_update", "Update by itself", "Only when no task is open."),
      row("Version " + S.version, "", part(() => [S.update.state, S.update.version], () => btn(S.update.state === "newest" ? "You have the newest" : "Look for an update", async () => { await ask("check_update"); await refresh(); if (S.update.state === "available") toast(`Version ${S.update.version} is ready on the Work page.`); }, { ic: "refresh-cw", small: true }))),
      row("When something went wrong", "The log has technical details only, never your texts or keys.", btn("Open log", () => ask("open_folder", "log"), { small: true })), row("Your tasks and answers", "Kept on this laptop only.", btn("Open folder", () => ask("open_folder", "data"), { small: true }))))),
    h("section", { class: "card" }, h("h2", {}, "Running"), h("div", {}, flip("start_with_windows", "Start with Windows", "Starts quietly beside the clock and goes on with open tasks."), flip("keep_awake", "Keep the laptop awake", "Only while a task runs. The screen stays on too, so Windows does not lock itself."),
      choose("park_minutes", "Wait for me", "After this long I start the next task and keep my question open.", num("park_minutes", [1, 5, 10, 30, 60], "min")), choose("ai_max_turns", "Most AI steps in one task", "Stops a task that is going nowhere.", num("ai_max_turns", [10, 20, 40, 60], "steps")), browserBox)))];
}

// ------------------------------------------------------------------ keeping up to date
function redraw() { for (const f of live) f(); }
let asked = 0, side = "", pinged = new Set();
async function refresh() {
  const mine = ++asked;
  let r;
  try { r = await window.pywebview.api.state(); } catch { return; }
  if (!r.ok || mine < asked) return; // an older answer never replaces a newer one
  S = r;
  document.documentElement.classList.toggle("calm", !!S.settings.calm);
  if (S.current) { const d = await window.pywebview.api.run(S.current); nowLog = d.ok ? d.run.log : []; } else nowLog = [];
  for (const run of runs()) if (run.ask && !pinged.has(run.id + run.ask.since)) { pinged.add(run.id + run.ask.since); if (page !== "work" && !openRun) toast(`${run.name} needs you`, "wait", { name: "Show", run: () => go("work") }); }
  const now = JSON.stringify([waiting(), S.brain, S.paused, S.current]);
  if (now !== side) { side = now; drawSide(); }
  redraw();
}
async function begin() {
  await refresh();
  if (!S) return setTimeout(begin, 300);
  document.documentElement.dataset.theme = S.settings.theme;
  document.addEventListener("contextmenu", (e) => { if (!e.target.closest(".in, pre")) e.preventDefault(); });
  go("work");
  (async function loop() { for (;;) { await new Promise((k) => setTimeout(k, document.hidden ? 2500 : 700)); await refresh(); } })();
  window.nyenzReady = true;
}
if (window.pywebview?.api?.state) begin(); else window.addEventListener("pywebviewready", begin);
