"use strict";
let S = null;          // the newest state from the app
let page = "desk";
let live = [];         // parts of the page that redraw when their own facts change
let full = null;       // the running task with its steps and log
let openRun = "";      // the task shown on the Answers page
let lit = "";          // a new row is lit for a moment

/** A part that redraws only when `facts()` changes, so typing and scrolling are never disturbed. */
function part(facts, draw, props) {
  const el = h("div", props || { style: "display:contents" });
  let seen;
  const go = () => { const now = JSON.stringify(facts()); if (now === seen) return; seen = now; el.replaceChildren(...[draw()].flat(3).filter(Boolean)); };
  live.push(go); go();
  return el;
}

const PAGES = {
  desk: { name: "Desk", ic: "monitor", draw: drawDesk },
  chats: { name: "Chats", ic: "messages-square", draw: drawChats },
  tasks: { name: "Saved tasks", ic: "list-checks", draw: drawTasks },
  answers: { name: "Answers", ic: "message-square-text", draw: drawAnswers },
  accounts: { name: "Accounts", ic: "users", draw: drawAccounts },
  brain: { name: "AI brain", ic: "brain", draw: drawBrain },
  laptop: { name: "Laptop", ic: "laptop", draw: drawLaptop },
  settings: { name: "Settings", ic: "settings", draw: drawSettings },
};
const STATUS = {
  queued: ["In line", "wait"], running: ["Working", "good"], needs_you: ["Needs you", "wait"], parked: ["Waiting for you", "wait"], sleeping: ["Waits for a limit", "wait"],
  done: ["Finished", "good"], failed: ["Stopped by a problem", "bad"], stopped: ["Stopped", "quiet"],
};
const STEP_ICON = { open: "app-window", send: "send", read: "message-square-text", paste: "clipboard-paste", press: "keyboard", copy: "copy", wait: "clock", me: "hand", do: "sparkles", button: "mouse-pointer-2", popups: "x", type: "pencil", signin: "log-in", signout: "log-out", attach: "paperclip", tofile: "save", download: "download", model: "gauge" };
const STEP_WORD = { open: "Open", send: "Ask", read: "Wait for answer", paste: "Paste", press: "Press keys", copy: "Copy", wait: "Wait", me: "Your turn", do: "Do", button: "Press button", popups: "Close pop-ups", type: "Type", signin: "Sign in", signout: "Sign out", attach: "Attach", tofile: "Save file", download: "Download", model: "Model" };
const OPEN = ["queued", "running", "needs_you", "parked", "sleeping"];
const runs = () => S.runs;
const waiting = () => runs().filter((r) => r.ask).length;
const nowRun = () => runs().find((r) => r.id === S.current);

function go(to) {
  closeDrop(); page = to; live = [];
  $("#main").replaceChildren(...PAGES[to].draw());
  $("#main").scrollTop = 0;
  if (to === "desk" && window.nyenzReady) refresh(); // the small screen is only kept up to date while it shows
  drawTop(); drawStatus();
}
function drawTop() {
  const n = waiting();
  $("#top").replaceChildren(h("div", { class: "brand" }, h("img", { src: "icon.png", alt: "" }), h("span", { "aria-label": "Nyenz Automation Agent" }, h("small", {}, "Nyenz"), "Automation Agent")),
    h("nav", { class: "pages", "aria-label": "Pages" }, Object.entries(PAGES).map(([id, p]) => h("button", { class: "nav" + (id === page ? " on" : ""), "aria-label": p.name, "aria-current": id === page ? "page" : null, onclick: () => go(id) },
      icon(p.ic), h("span", {}, p.name), id === "desk" && n > 0 && h("b", {}, n)))),
    btn(S.paused ? "Go on" : "Pause", async () => { await ask("pause", !S.paused); await refresh(); }, { ic: S.paused ? "play" : "pause", small: true }));
}

// ------------------------------------------------------------------ what is happening now, on every page
const span = (s) => { s = Math.max(0, Math.round(s)); return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`; };
let statusSeen = "";
function nowLine() {
  const r = nowRun(), wait = asks()[0], line = runs().filter((x) => x.status === "queued").length, now = Date.now() / 1000;
  const side = runs().filter((x) => x.status === "running" && x.id !== S.current).length;
  const more = [side && `${side} more open`, line && `${line} in line`].filter(Boolean).join(", ");
  if (S.recording) { const n = S.recording.steps.length, state = S.recording.state; return state === "ready" ? { tone: "wait", ic: "circle-dot", head: "Ready to watch", what: "Press Start on the small bar when you want to begin", act: ["Start", "begin"] }
    : { tone: state === "on" ? "bad" : "wait", ic: state === "on" ? "circle-dot" : "pause", head: state === "on" ? "Watching you" : "Paused", what: n ? `${n} ${n === 1 ? "step" : "steps"} so far. Last: ${S.recording.steps.at(-1)}` : "Do the job once, the way you always do it", act: ["Stop", "watched"] }; }
  if (wait && (!r || r.id === wait.id)) return { tone: "wait", ic: "hand", head: "Waiting for you", what: `${wait.name}: ${wait.ask.message}`, time: span(now - wait.ask.since), act: page === "desk" ? null : ["Show", "desk"] };
  if (S.voice.state === "listening") return { tone: "good", ic: "mic", head: "Listening", what: "Say what I should do. I stop by myself when you are quiet", act: ["Cancel", "hush"] };
  if (S.voice.state === "writing") return { tone: "good", ic: "", head: "Writing", what: "Turning what you said into text" };
  if (S.paused) return { tone: "wait", ic: "pause", head: "Paused", what: r ? `${r.name}, at step ${Math.min(r.at + 1, r.total)} of ${r.total}` : line ? `${line} ${line === 1 ? "task waits" : "tasks wait"} until you press Go on` : "New tasks wait until you press Go on", act: ["Go on", "go"] };
  if (r) { const held = /^(You are using|The laptop is locked)/.test(r.now); return { tone: held ? "wait" : "good", ic: held ? "hand" : "", head: held ? "Waiting" : "Working", what: `Step ${Math.min(r.at + 1, r.total)} of ${r.total}: ${r.now && r.now !== "Working" ? r.now : full?.labels?.[r.at] || r.name}`, time: span(now - (r.step_since || now)) + (S.heavy ? `, ${S.heavy}` : "") + (more ? ` \u00b7 ${more}` : ""), act: ["Stop", "stop"] }; }
  const last = runs().filter((x) => x.ended && now - x.ended < 900 && !OPEN.includes(x.status)).sort((a, b) => b.ended - a.ended)[0];
  const nap = runs().filter((x) => x.status === "sleeping").sort((a, b) => a.wake_at - b.wake_at)[0];
  if (nap) return { tone: "wait", ic: "clock", head: "Waiting for a limit", what: `${nap.name} goes on by itself at about ${when(nap.wake_at)}`, act: ["Try now", "nap", nap.id] };
  if (last) return { tone: last.status === "done" ? "good" : last.status === "failed" ? "bad" : "", ic: last.status === "done" ? "check" : "square", head: last.status === "done" ? "Finished" : "Stopped", what: last.name + (last.error ? ": " + last.error : ""), act: last.can_learn && !last.learned ? ["Remember this way", "keep", last.id] : last.can_keep ? ["Remember what I did", "mine", last.id] : ["Open", "answers", last.id] };
  return { tone: "", ic: "circle-help", head: "Ready", what: S.brain.ready ? "Write a task below" : "Write a task below. For more than simple commands, download a brain on the AI brain page" };
}
function drawStatus() {
  const n = nowLine(), key = JSON.stringify(n);
  if (key === statusSeen) return;
  statusSeen = key;
  const box = $("#status"), old = box.querySelector(".mono"), same = box.dataset.key === JSON.stringify({ ...n, time: 0 });
  if (same && old) { old.textContent = n.time || ""; return; } // only the clock moved: the buttons stay as they are
  box.dataset.key = JSON.stringify({ ...n, time: 0 });
  box.className = "status " + n.tone;
  const run = { hush: async () => { await ask("voice", "cancel"); await refresh(); }, nap: async () => { await ask("wake_now", n.act[2]); await refresh(); }, begin: beginWatching, watched: stopWatching, keep: () => keepWay(n.act[2]), mine: () => keepMine(n.act[2]), desk: () => go("desk"), answers: () => { openRun = n.act[2]; go("answers"); }, go: async () => { await ask("pause", false); await refresh(); }, stop: async () => { const r = nowRun(); if (r) await ask("stop", r.id); await refresh(); } };
  box.replaceChildren(...[n.ic ? icon(n.ic) : h("i", { class: "live" }), h("b", {}, n.head), h("span", { class: "what" }, n.what), h("span", { class: "mono" }, n.time || ""),
    n.act && btn(n.act[0], run[n.act[1]], { small: true, kind: n.tone === "wait" ? "main-b" : "", title: null })].filter(Boolean));
}

// ------------------------------------------------------------------ learning a job
async function keepWay(id) { const r = await ask("remember", id); if (!r.ok) return; await refresh(); toast("Remembered. The same words now do it without thinking.", "good", { name: "See the steps", run: () => { wantTask = r.task.id; go("tasks"); } }); }
async function keepMine(id) { const r = await ask("keep_mine", id); if (!r.ok) return; await refresh(); toast("Remembered. Next time I do that step the way you did.", "good", { name: "See the steps", run: () => { wantTask = r.task.id; go("tasks"); } }); }
async function watch() { if ((await ask("record")).ok) await refresh(); }
async function beginWatching() { await ask("record_start"); await refresh(); }
async function stopWatching() { await ask("stop_record"); await refresh(); }
/** The shown job is ready, wherever Stop was pressed: its steps open here. */
async function learned(job) {
  ask("took_learned");
  if (!job.steps.length) return toast("I saw nothing I can repeat. Start again and do the job in another window.", "wait");
  draft = { name: "", steps: job.steps }; savedCopy = ""; if (page !== "tasks") go("tasks"); else openDraft?.();
  toast(`I learned ${job.steps.length} ${job.steps.length === 1 ? "step" : "steps"}. Look through them, give them a name and save.`);
}
let wantTask = "", openDraft = null;

// ------------------------------------------------------------------ the command bar, on every page
function drawCommand() {
  const box = h("textarea", { class: "in", "aria-label": "What should I do?", rows: 1, maxlength: 50000, spellcheck: "false", placeholder: "What should I do? For example: open Notepad and write milk, bread, eggs" });
  const fit = () => { box.style.height = "46px"; box.style.height = Math.min(150, box.scrollHeight) + "px"; };
  const start = async () => {
    if (!box.value.trim()) return wrong(box, "Write what I should do first.");
    const r = await ask("start_task", box.value);
    if (r.ok) { box.value = ""; fit(); await added(r.id, r.known); }
  };
  box.addEventListener("input", () => { fit(); if (box.classList.contains("wrong")) { box.classList.remove("wrong"); document.querySelectorAll(".toast.bad").forEach((t) => t.remove()); } });
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); start(); } });
  heard = (words) => { box.value = (box.value.trim() ? box.value.trim() + " " : "") + words; fit(); box.focus(); box.setSelectionRange(box.value.length, box.value.length); };
  $("#command").replaceChildren(h("div", { class: "say" }, icon("mouse-pointer-2"), box, h("span", { id: "mic" })), btn("Do it", start, { kind: "main-b", ic: "play" }));
}
let heard = null, micSeen = "", saidCount = -1, micError = "";
async function getHearing() { if (await confirmBox("Download the hearing part?", `It turns what you say into text on this laptop, so nothing you say goes to the internet. One download of ${gb(S.voice.size)}.`, "Download")) { await ask("voice", "get"); await refresh(); } }
/** The microphone button: ready, listening (its ring follows the voice), writing. */
function drawMic() {
  const v = S.voice, d = v.download && !v.download.finished && !v.download.error ? v.download : null, spot = $("#mic");
  if (!spot) return;
  if (saidCount < 0) saidCount = v.count;
  if (v.count !== saidCount) { saidCount = v.count; heard?.(v.text); }
  if (v.error !== micError) { micError = v.error; if (v.error) toast(v.error, "wait"); }
  if (v.download?.error && micError !== v.download.error) { micError = v.download.error; toast(v.download.error, "bad"); }
  spot.style.setProperty("--loud", v.state === "listening" ? v.level : 0);
  const now = [v.state, v.here, d && Math.floor((d.done / d.total) * 100)].join();
  if (now === micSeen && spot.firstChild) return;
  micSeen = now;
  spot.className = v.state;
  spot.replaceChildren(d ? h("span", { class: "hint mono" }, `${Math.floor((d.done / d.total) * 100)}%`) : btn("", async () => {
    if (v.state === "writing") return;
    if (v.state === "listening") await ask("voice", "finish"); else if (!v.here) await getHearing(); else { micError = ""; await ask("voice", "start"); }
    await refresh();
  }, { ic: v.state === "listening" ? "square" : "mic", title: v.state === "listening" ? "Stop listening" : v.state === "writing" ? "Writing down what you said" : "Say it instead of typing", disabled: v.state === "writing" }));
}
let lineTab = "open";
async function added(id, known) {
  lit = id; lineTab = "open"; await refresh(); if (page !== "desk") go("desk"); else redraw();
  S.paused ? toast("Kept in line. I am paused, so nothing starts yet.", "wait", { name: "Go on", run: async () => { await ask("pause", false); await refresh(); } }) : toast(known ? `I know this one: ${known}.` : S.current && S.current !== id ? "Added to the line." : "Starting.");
  setTimeout(() => { if (lit === id) { lit = ""; redraw(); } }, 3500);
}

// ------------------------------------------------------------------ Desk
function drawDesk() {
  return [part(() => [S.update.state, S.update.version, S.update.percent, S.update.error, S.current, S.went_back], drawUpdate),
    h("div", { class: "split right" },
      h("div", { class: "pane" },
        h("section", { class: "panel desk", "aria-label": "Your screen in small" },
          part(() => { const r = nowRun(); return [full?.id, r && [r.id, r.at, r.total, r.status], S.paused, r && r.now, S.warning]; }, deskHead, {}),
          h("div", { class: "screen-box" }, deskScreen())),
        part(() => [full && full.id, full && full.at, full && full.status, full?.log.at(-1), full?.steps.map((s) => s.who || "")], drawTrack)),
      h("aside", { class: "rail", "aria-label": "Tasks" }, part(() => [lineTab, lit, runs().map((r) => [r.id, r.status, r.at, r.name, r.ask && r.ask.message, r.error])], drawLine, { style: "display:contents" })))];
}
function deskHead() {
  const r = nowRun();
  return h("div", { class: "head" }, r && r.status === "running" && !S.paused && h("i", { class: "live" }), h("div", {}, h("h1", {}, r ? r.name : S.paused ? "Paused" : "Ready"),
    h("p", { class: "hint" }, S.warning || (r ? full?.labels?.[r.at] || r.now || "Working" : S.paused ? "Nothing starts until you press Go on." : "This is your screen in small. Write a task below, and leave the laptop on."))),
  r && [h("span", { class: "mono" }, `step ${Math.min(r.at + 1, r.total)} of ${r.total}`), btn("Stop", async () => { await ask("stop", r.id); await refresh(); }, { ic: "square", small: true })]);
}
const asks = () => runs().filter((r) => r.ask).sort((a, b) => (b.id === S.current) - (a.id === S.current)).map((r) => ({ id: r.id, name: r.name, status: r.status, ask: r.ask }));
/** Windows and questions are separate parts: a window that moves never disturbs an answer being typed or a button being pressed. */
function deskScreen() {
  const pct = (n) => (n * 100).toFixed(2) + "%", busy = () => !!S.current && !S.paused;
  const el = h("div", { class: "screen" },
    part(() => [S.desk.windows, busy(), asks().length], () => S.desk.windows.length ? [...S.desk.windows].reverse().map((w) => h("div", { class: "mini" + (busy() && w.front ? " here" : ""), style: `left:${pct(w.x)};top:${pct(w.y)};width:${pct(w.w)};height:${pct(w.h)}` },
      h("span", {}, w.name || w.title), busy() && w.front && !asks().length && pointer())) : !asks().length && h("div", { class: "rest" }, h("h3", {}, "No windows are open"), h("span", {}, "They show here as soon as I open one."))),
    part(() => asks(), () => { const wait = asks(); return wait.length > 0 && h("div", { class: "over" }, drawAsk(wait[0]), wait.length > 1 && h("span", { class: "hint" }, `${wait.length - 1} more ${wait.length === 2 ? "question" : "questions"} after this one`)); }));
  const ratio = () => el.style.setProperty("--ratio", (S.desk.screen[0] / S.desk.screen[1]).toFixed(4));
  live.push(ratio); ratio();
  return el;
}
const pointer = () => { const p = icon("mouse-pointer-2"); p.classList.add("ptr"); return p; };
const typed = {};
function drawAsk(r) {
  const a = r.ask, say = async (v) => { delete typed[r.id]; await ask("reply", r.id, v); await refresh(); };
  const title = { approve: "May I do this?", check: "Human check", sign_in: "Please sign in", question: "A question for you", me: "Your turn", cut_off: "The laptop went off", click: "I need a click", stuck: "This step didn't work", yours: "Your turn" }[a.kind] || "I need you";
  const answer = a.wants_text && input(typed[r.id], (v) => (typed[r.id] = v), { place: "Your answer, or do it yourself and press Continue" });
  if (answer) answer.addEventListener("keydown", (e) => e.key === "Enter" && say(typed[r.id] || ""));
  return h("div", { class: "ask", role: "alertdialog", "aria-label": title }, h("div", { class: "row" }, icon("hand"), h("h2", { class: "grow" }, title), r.status === "parked" && h("span", { class: "hint" }, r.name)),
    h("p", {}, a.message), a.window && h("span", { class: "hint" }, "In: " + a.window), answer,
    h("div", { class: "row end" }, a.page && btn("Show the page", async () => { await ask("show_page", r.id); await refresh(); }, { ic: "app-window" }), a.copy && btn("Copy the text", async () => { if ((await ask("copy_text", a.copy)).ok) toast("Copied. Now paste it with Ctrl+V."); }, { ic: "copy" }),
      r.status === "parked" && btn("Stop task", async () => { await ask("stop", r.id); await refresh(); }, { ic: "square" }),
      a.kind === "approve" ? [btn("No", () => say("no"), { ic: "x" }), btn("Yes, do it", () => say("yes"), { kind: "main-b", ic: "check" })]
        : ["stuck", "yours"].includes(a.kind) ? [btn("Skip this step", () => say("skip"), { ic: "arrow-right" }), btn(a.kind === "yours" ? "You do it" : "Try again", () => say("again"), { ic: a.kind === "yours" ? "mouse-pointer-2" : "rotate-ccw" }), btn("I did it", () => say("done"), { kind: "main-b", ic: "check" })]
        : [r.status === "parked" && ["cut_off", "click", "me"].includes(a.kind) && btn("Do it again", () => say("again"), { ic: "rotate-ccw" }), btn("Continue", () => say(typed[r.id] || ""), { kind: "main-b", ic: "play" })]));
}
const WHO = [{ id: "agent", name: "The agent does it" }, { id: "me", name: "I do it", about: "It stops here and calls you" }, { id: "skip", name: "Skip it" }];
/** The steps as a track: done, now, next. Press a coming step to do it yourself. Only the strip itself moves, never the page. */
function drawTrack() {
  if (!full) return null;
  const id = full.id, mine = { me: " mine", skip: " skip" };
  const who = (e, s, i) => { const el = e.currentTarget; menu(el, WHO, s.who || "agent", async (v) => { const r = await ask("step_by", id, i, v); await refresh(); if (r.ok && v === "me") toast("I stop at that step and call you."); }); };
  const strip = h("div", { class: "track", tabindex: "-1" }, full.steps.map((s, i) => h(i > full.at ? "button" : "div", { class: "block" + (i < full.at ? " done" : i === full.at ? " now" : mine[s.who] || ""), onclick: i > full.at && ((e) => who(e, s, i)) }, icon(i < full.at ? "check" : s.who === "me" ? "hand" : STEP_ICON[s.kind]), h("b", {}, i >= full.at && s.who ? { me: "You do it", skip: "Skipped" }[s.who] : STEP_WORD[s.kind]),
    h("small", {}, s.kind === "read" ? s.window : s.kind === "send" ? `${s.window}: ${s.text}` : s.window && s.kind === "open" ? s.window : [s.model, s.effort].filter(Boolean).join(" ") || s.what || s.text || s.keys || s.message || s.save || (s.seconds ? s.seconds + " seconds" : "")))));
  requestAnimationFrame(() => { const n = strip.children[Math.min(full?.at ?? 0, strip.children.length - 1)]; if (!n) return; const left = n.offsetLeft - strip.offsetLeft; strip.scrollLeft = left + n.offsetWidth <= strip.clientWidth ? 0 : left - 60; });
  const last = full.log.at(-1);
  return h("section", { class: "trackbox", "aria-label": "Steps" }, strip, full.steps.length > full.at + 1 && h("span", { class: "hint" }, "Press a coming step to do it yourself or skip it."), last && h("div", { class: "say-line" }, h("time", {}, clock(last.t)), h("span", { class: "grow" }, last.text)));
}
function drawLine() {
  const sets = { open: runs().filter((r) => OPEN.includes(r.status)), done: runs().filter((r) => r.status === "done"), other: runs().filter((r) => ["failed", "stopped"].includes(r.status)) };
  const none = { open: "Nothing is in line.", done: "No task has finished yet.", other: "Nothing was stopped." };
  return [h("header", {}, h("h2", {}, "Tasks")), h("div", { class: "in-pad" }, tabs(lineTab, [{ id: "open", name: "Open", count: sets.open.length }, { id: "done", name: "Finished", count: sets.done.length }, { id: "other", name: "Stopped", count: sets.other.length }], (v) => { lineTab = v; redraw(); })),
    h("div", { class: "scroll" }, sets[lineTab].length ? sets[lineTab].map((r) => h("button", { class: "item" + (lit === r.id ? " lit" : ""), onclick: () => { openRun = r.id; go("answers"); } }, h("b", {}, r.name, r.background && h("span", { class: "tag" }, "In the background")),
      h("small", { class: r.error ? "bad" : "" }, r.error || (r.ask ? r.ask.message : r.status === "sleeping" ? `Goes on by itself at about ${when(r.wake_at)}` : r.status === "done" ? day(r.ended || r.created) : `${STATUS[r.status][0]}, step ${Math.min(r.at + 1, r.total)} of ${r.total}`)))) : h("p", { class: "empty" }, none[lineTab]))];
}
function drawUpdate() {
  const u = S.update;
  if (!["available", "downloading", "installing"].includes(u.state)) return S.went_back && h("section", { class: "card" }, h("b", {}, `Version ${S.went_back} did not work on this laptop`), h("p", { class: "hint" }, "I put your old version back by myself. Nothing was lost. The next update will be tried as usual."));
  return h("section", { class: "card" }, h("div", { class: "row" }, h("div", { class: "grow" }, h("b", {}, `Version ${u.version} is ready`), h("p", { class: "hint" }, u.error || (u.state === "available" ? "Your tasks and answers are kept. If the new version doesn't work, the old one comes back by itself."
    : u.state === "downloading" ? `Downloading, ${u.percent}%` : "Installing. The app closes and opens again."))), u.state === "available" && btn("Update now", async () => { await ask("install_update"); await refresh(); }, { kind: "main-b", ic: "download" })), u.state === "downloading" && bar(u.percent / 100));
}

// ------------------------------------------------------------------ Chats
const SITES = [["ChatGPT", "https://chatgpt.com/"], ["Claude", "https://claude.ai/new"], ["Gemini", "https://gemini.google.com/app"], ["DeepSeek", "https://chat.deepseek.com/"], ["Qwen", "https://chat.qwen.ai/"], ["Grok", "https://grok.com/"], ["Copilot", "https://copilot.microsoft.com/"]];
const MODES = {
  same: ["Same question", "One question goes to every chat", '<path d="M14 17h10M24 17l12-11M24 17h12M24 17l12 11"/><rect class="d" x="2" y="10" width="12" height="14" rx="3"/><rect x="37" y="1" width="14" height="9" rx="2.5"/><rect x="37" y="12.5" width="14" height="9" rx="2.5"/><rect x="37" y="24" width="14" height="9" rx="2.5"/>'],
  each: ["A question each", "Every chat gets its own", '<path d="M14 5.5h22M14 17h22M14 28.5h22"/><rect class="d" x="2" y="1" width="12" height="9" rx="2.5"/><rect class="d" x="2" y="12.5" width="12" height="9" rx="2.5"/><rect class="d" x="2" y="24" width="12" height="9" rx="2.5"/><rect x="37" y="1" width="14" height="9" rx="2.5"/><rect x="37" y="12.5" width="14" height="9" rx="2.5"/><rect x="37" y="24" width="14" height="9" rx="2.5"/>'],
  pass: ["Pass answers along", "Each answer goes to the next chat", '<path d="M15 12h4M35 12h4M46 20v8H8v-8M8 20l-3 3M8 20l3 3"/><rect class="d" x="2" y="5" width="12" height="13" rx="3"/><rect x="21" y="5" width="12" height="13" rx="3"/><rect x="40" y="5" width="12" height="13" rx="3"/>'],
};
let plan = null, installed = [];
const newChat = (n) => ({ name: SITES[n % SITES.length][0], url: SITES[n % SITES.length][1], browser: S.settings.browser || installed[0]?.id || "", profile: "", question: "" });
const nameOf = (c, i) => c.name.trim() || `Chat ${i + 1}`;
function drawChats() {
  const box = h("div", { class: "split" });
  const draw = () => {
    const mode = plan.mode, n = plan.chats.length;
    const q = input(plan.question, (v) => (plan.question = v), { area: true, place: mode === "pass" ? `Goes to ${nameOf(plan.chats[0], 0)} first` : "Goes to every chat" });
    const start = async () => {
      if (mode !== "each" && !plan.question.trim()) return wrong(q, "Write the question first.");
      const r = await ask("start_chats", plan);
      if (r.ok) await added(r.id);
    };
    const pic = (m) => { const t = document.createElement("template"); t.innerHTML = `<svg viewBox="0 0 54 34" aria-hidden="true">${MODES[m][2]}</svg>`; return t.content.firstChild; }; // fixed drawings from above only
    box.replaceChildren(
      h("aside", { class: "rail" }, h("header", {}, h("h1", {}, "Chats")), h("div", { class: "scroll", style: "gap:14px;padding:0 12px 12px" },
        h("div", { class: "modes", role: "radiogroup", "aria-label": "How the words travel" }, Object.entries(MODES).map(([id, [name, about]]) => h("button", { class: "mode" + (id === mode ? " on" : ""), role: "radio", "aria-checked": String(id === mode), "aria-label": name, onclick: () => { plan.mode = id; draw(); } }, pic(id), h("span", {}, name, h("small", {}, about))))),
        mode !== "each" && field(mode === "pass" ? "First question" : "Question", q),
        mode === "pass" && [field("Words before each passed answer", input(plan.note, (v) => (plan.note = v), { place: "Improve this answer:" })), field("How many rounds", pick(String(plan.rounds), Array.from({ length: 10 }, (_, i) => ({ id: String(i + 1), name: i ? `${i + 1} rounds` : "1 round" })), (v) => { plan.rounds = +v; draw(); }))],
        wherePick(plan), h("p", { class: "hint" }, "I use your own browser, where you are signed in. If a page asks you to prove you are human, you click it and I carry on.")),
        h("div", { class: "in-pad", style: "padding-top:12px" }, btn("Start chats", start, { kind: "main-b", ic: "play" }))),
      h("div", { class: "pane" }, h("div", { class: "bar-row" }, h("span", { class: "hint grow" }, installed.filter((b) => b.profiles.length).map((b) => `${b.profiles.length} ${b.name} ${b.profiles.length === 1 ? "profile" : "profiles"} found`).join(", ") || "No browser profiles found"),
          btn("Scan again", async () => { installed = (await ask("browsers")).browsers || []; draw(); toast("Looked again."); }, { ic: "refresh-cw", small: true }), many(plan.chats[0]) > 1 && btn("One chat for each profile", () => { const c = plan.chats[0], b = browserOf(c); plan.chats = b.profiles.slice(0, 9).map((p) => ({ ...c, browser: b.id, profile: p.folder })); draw(); }, { ic: "plus", small: true })),
        h("div", { class: "flow" }, plan.chats.map((c, i) => seat(c, i, draw, mode === "pass" && (i < n - 1 ? `Then ${nameOf(plan.chats[i + 1], i + 1)}` : plan.rounds > 1 ? `Back to ${nameOf(plan.chats[0], 0)}, ${plan.rounds} rounds` : "Final answer"), i === n - 1)),
        n < 9 && h("button", { class: "seat add", onclick: () => { plan.chats.push(newChat(n)); draw(); } }, icon("plus"), "Add a chat"))));
  };
  (async () => {
    await loadModels();
    installed = (await ask("browsers")).browsers || []; // looked up again each time, so a new profile is there at once
    if (!plan) {
      const last = await ask("last_chats");
      plan = { mode: "same", question: "", note: "", rounds: 1, chats: [], ...(last.plan || {}) };
      if (!plan.chats.length) plan.chats = [newChat(0), newChat(1)];
    }
    draw();
  })();
  return [box];
}
const browserOf = (c) => installed.find((x) => x.id === c.browser) || installed.find((x) => x.id === S.settings.browser) || installed[0];
const many = (c) => browserOf(c)?.profiles.length || 0;
const profileField = (b, value, set) => field(`${b.name} profile`, pick(value || "", [{ id: "", name: "Last used" }, ...b.profiles.map((p) => ({ id: p.folder, name: p.name }))], set));
const hostOf = (u) => String(u || "").replace(/^https?:\/\//, "").split("/")[0];
const accountsFor = (c) => S.accounts.filter((a) => hostOf(ACCOUNT_SITES[a.site]?.[1] || a.url) === hostOf(c.url));
function seat(c, i, draw, next, lastOne) {
  if (c.account && !S.accounts.some((a) => a.id === c.account)) c.account = "";
  const mine = accountsFor(c), chosen = S.accounts.find((a) => a.id === c.account);
  const known = SITES.find((s) => s[1] === c.url), b = browserOf(c), twin = plan.chats.findIndex((x) => x.url === c.url && (c.account ? x.account === c.account : !x.account && x.browser === c.browser && x.profile === c.profile));
  return h("section", { class: "seat" }, h("header", {}, h("span", { class: "n" }, i + 1), h("h3", {}, nameOf(c, i)), plan.chats.length > 1 && btn("", () => { plan.chats.splice(i, 1); draw(); }, { ic: "x", title: `Remove ${nameOf(c, i)}` })),
    h("div", {}, field("Website", pick(known ? known[1] : "other", [...SITES.map((s) => ({ id: s[1], name: s[0] })), { id: "other", name: "Another site" }], (v) => { const s = SITES.find((x) => x[1] === v); c.url = s ? s[1] : ""; c.name = s ? s[0] : ""; c.account = ""; draw(); })),
      !known && [field("Name", input(c.name, (v) => (c.name = v), { place: "My chat", max: 40 })), field("Web address", input(c.url, (v) => (c.url = v), { place: "https://...", max: 400 }))],
      mine.length > 0 && field("Account", pick(c.account || "", [{ id: "", name: "The one signed in now" }, ...mine.map((a) => ({ id: a.id, name: a.name, about: readyText(a) }))], (v) => { c.account = v; draw(); })), chosen && busyUntil(chosen) > 0 && h("p", { class: "warn" }, readyText(chosen)),
      !c.account && field("Browser", pick(c.browser, installed.map((x) => ({ id: x.id, name: x.name })), (v) => { c.browser = v; c.profile = ""; draw(); }, { place: "Usual browser", disabled: !installed.length })),
      !c.account && b?.profiles.length > 0 && profileField(b, c.profile, (v) => { c.profile = v; draw(); }), twin < i && h("p", { class: "warn" }, `Same ${c.account ? "account" : "site and profile"} as chat ${twin + 1}`),
      ...modelFields(c, c.url, draw), plan.mode === "each" && field("Its question", input(c.question, (v) => (c.question = v), { area: true }))),
    next && h("footer", {}, icon(lastOne ? (plan.rounds > 1 ? "repeat" : "check") : "arrow-right"), next));
}

// ------------------------------------------------------------------ Saved tasks
const KINDS = {
  do: ["Do something (AI)", "Say it in your own words"], open: ["Open", "A website, app or folder"], send: ["Ask a chat", "Paste a question and send it"], model: ["Choose the model", "Such as Sonnet 5.6, High"], read: ["Wait for the answer", "Save what the chat answers"],
  button: ["Press a button", "By its name, such as Log out"], popups: ["Close pop-ups", "Not now, No thanks, Reject all"],
  type: ["Type in a box", "By its name, such as Search"], signin: ["Sign in", "With one of your accounts"], signout: ["Sign out", "Of one of your accounts"],
  attach: ["Attach files", "Put files into a chat"], download: ["Download", "Press Download and wait for the file"], tofile: ["Save as a file", "Write saved text to a file"],
  copy: ["Copy", "Selected text, or what a button copied"], paste: ["Paste text", "Where the cursor is"], press: ["Press keys", "Such as ctrl+t"], wait: ["Wait", "Some seconds"], me: ["Wait for me", "I do something myself"],
};
let draft = null, savedCopy = "";
const fresh = () => ({ name: "", says: "", steps: [{ kind: "open", what: "", window: "", slot: "as_is" }] });
const changed = () => draft && JSON.stringify(draft) !== savedCopy;
const mayLeave = async () => !changed() || confirmBox("Leave without saving?", "The changes you made to this task will be lost.", "Leave");
function drawTasks() {
  const box = h("div", { class: "split" });
  let list = [];
  const edit = (t) => { draft = t && structuredClone(t); savedCopy = JSON.stringify(draft); draw(); };
  const load = async () => { await loadModels(); installed = (await ask("browsers")).browsers || []; list = (await ask("tasks")).tasks || []; const t = list.find((x) => x.id === wantTask); wantTask = ""; t ? edit(t) : draw(); };
  openDraft = () => draw();
  const draw = () => box.replaceChildren(
    h("aside", { class: "rail" }, h("header", {}, h("h1", { class: "grow" }, "Saved tasks"), btn("New", async () => { if (await mayLeave()) edit(fresh()); }, { ic: "plus", small: true, kind: "main-b" })),
      h("div", { class: "in-pad" }, btn("Show me once", async () => { if (await mayLeave()) { draft = null; draw(); await watch(); } }, { ic: "circle-dot" })),
      h("div", { class: "scroll" }, list.length ? list.map((t) => h("button", { class: "item" + (draft?.id === t.id ? " on" : ""), onclick: async () => { if (draft?.id !== t.id && (await mayLeave())) edit(t); } }, h("b", {}, t.name), h("small", {}, `${t.steps.length} ${t.steps.length === 1 ? "step" : "steps"}`))) : h("p", { class: "empty" }, "No saved tasks yet."))),
    h("div", { class: "pane" }, draft ? editor(draw, load, edit) : h("div", { class: "blank" }, h("h2", {}, "Build a task once, start it with one press"), h("p", {}, "Put the steps under each other: open, paste, press, ask a chat, or say it in your own words."), h("div", { class: "row" }, btn("New task", () => edit(fresh()), { ic: "plus", kind: "main-b" }), btn("Show me once", watch, { ic: "circle-dot" })))));
  let was = null;
  const watching = part(() => S.recording, () => { const on = !!S.recording; if (was !== null && was !== on) box.style.display = on ? "none" : ""; if (was === null && on) box.style.display = "none"; was = on; return on && watchPanel(); });
  load();
  return [watching, box];
}
function watchPanel() {
  const { steps, state } = S.recording, call = (name) => async () => { await ask(name); await refresh(); };
  return h("section", { class: "panel watch" }, h("div", { class: "head" }, state === "on" && h("i", { class: "live" }), h("div", { class: "grow" }, h("h1", {}, { ready: "Ready to watch", on: "I am watching", paused: "Paused" }[state]),
      h("p", { class: "hint" }, state === "ready" ? "Open the windows you need first. Nothing is watched before you press Start. The small bar stays over everything, and you can drag it." : "Do the job once, calmly. The small bar has Pause, Undo and Stop.")),
      state === "ready" ? [btn("Close", call("record_cancel"), { ic: "x" }), btn("Start", beginWatching, { kind: "main-b", ic: "play" })]
        : [state === "on" ? btn("Pause watching", call("record_pause"), { ic: "pause" }) : btn("Go on", beginWatching, { ic: "play" }), btn("Undo", call("record_undo"), { ic: "undo", disabled: !steps.length }), btn("Stop", stopWatching, { kind: "main-b", ic: "square" })]),
    steps.length ? h("ol", {}, steps.map((s, i) => h("li", {}, h("b", {}, i + 1), h("span", {}, s)))) : h("p", { class: "hint" }, "Your steps show here one by one."),
    h("p", { class: "hint" }, "I never read passwords. A password box becomes a step that you do yourself."));
}
function editor(draw, load, edit) {
  const names = () => [...new Set(draft.steps.filter((s) => ["open", "signin"].includes(s.kind) && s.window).map((s) => s.window))];
  const title = input(draft.name, (v) => (draft.name = v), { place: "Example: Morning windows", max: 80 });
  const says = field("Other words that start it (its name always does)", input(draft.says, (v) => (draft.says = v), { place: "Example: log out of ChatGPT", max: 300 }));
  const save = async () => { if (!draft.name.trim()) { wrong(title, "Give the task a name."); return null; } const r = await ask("save_task", draft); if (!r.ok) return null; draft = structuredClone(r.task); savedCopy = JSON.stringify(draft); toast("Saved."); await load(); return draft; };
  const start = async () => { const t = changed() || !draft.id ? await save() : draft; if (!t) return; const r = await ask("start_steps", t.name, t.steps, t.id || "", !!t.background); if (r.ok) await added(r.id); };
  const remove = async () => { const t = draft; await ask("delete_task", t.id); edit(null); await load(); toast(`Deleted ${t.name}.`, "good", { name: "Bring it back", run: async () => { await ask("restore_task", t.id); if (page === "tasks") await load(); } }); };
  const move = (i, by) => { const [s] = draft.steps.splice(i, 1); draft.steps.splice(i + by, 0, s); draw(); };
  return [h("div", { class: "title" }, h("div", {}, title), draft.id && btn("Delete", remove, { ic: "trash-2" }), !draft.id && btn("Close", async () => { if (await mayLeave()) edit(null); }, { ic: "x" }), btn("Save", save, { ic: "save" }), btn("Start", start, { kind: "main-b", ic: "play" })),
    h("div", { class: "pair" }, says, wherePick(draft)), h("div", { class: "steps" }, draft.steps.map((s, i) => h("div", { class: "step" }, h("div", { class: "n" }, h("b", {}, i + 1)), h("div", { class: "inner" }, h("div", { class: "fields" }, stepFields(s, names, draw), (s.note || s.who || opened.has(s)) && moreFields(s)),
      h("div", { class: "acts" }, btn("", () => { opened.has(s) ? opened.delete(s) : opened.add(s); draw(); }, { ic: "pencil", title: "Note and who does it" }), btn("", () => move(i, -1), { ic: "arrow-up", title: "Move up", disabled: i === 0 }), btn("", () => move(i, 1), { ic: "arrow-down", title: "Move down", disabled: i === draft.steps.length - 1 }),
        btn("", () => { draft.steps.splice(i, 1); draw(); }, { ic: "trash-2", title: "Remove step", disabled: draft.steps.length === 1 })))))),
    h("div", { class: "row" }, btn("Add a step", () => { draft.steps.push({ kind: "do", text: "" }); draw(); }, { ic: "plus" }), h("span", { class: "hint grow" }, "To use saved text in a later step, write its name in double curly brackets, like {{ChatGPT}}."))];
}
/** On the screen with the mouse, or in web pages of its own while the person uses the laptop. */
const wherePick = (o) => field("Where it works", pick(o.background ? "back" : "", [{ id: "", name: "On my screen", about: "With the mouse and keyboard" }, { id: "back", name: "In the background", about: "In its own web pages, while you use the laptop. Needs the add-on, see Settings" }], (v) => (o.background = !!v)));
/** The buttons of the window behind this one, to choose from instead of typing a name. */
function findButton(set) {
  const el = btn("Show its buttons", async () => { const r = await ask("window_buttons"); if (!r.ok) return; r.buttons.length ? menu(el, r.buttons.map((n) => ({ id: n, name: n, about: r.window })), "", set) : toast(`I see no buttons in ${r.window}.`, "wait"); }, { ic: "mouse-pointer-2" });
  return el;
}
/** The model and effort of a chat. The names come from the site's own menu; any other name can be typed. */
let modelNames = {}, efforts = [];
function modelFields(o, url, draw) {
  const list = [...new Set(url ? modelNames[hostOf(url)] || [] : Object.values(modelNames).flat())];
  const pickOne = btn("", () => menu(pickOne, list.map((n) => ({ id: n, name: n })), o.model || "", (v) => { o.model = v; draw(); }), { ic: "chevron-down", title: "Models I know" });
  return [field("Model", h("div", { class: "with" }, input(o.model, (v) => (o.model = v), { place: "As it is now", max: 60 }), list.length > 0 && pickOne)),
    field("Effort", pick(o.effort || "", [{ id: "", name: "As it is now" }, ...efforts.map((n) => ({ id: n, name: n }))], (v) => (o.effort = v)))];
}
const loadModels = async () => { const r = await ask("models"); if (r.ok) { modelNames = r.models; efforts = r.efforts; } };
const opened = new WeakSet(); // steps whose note is showing
function moreFields(s) {
  return h("div", { class: "more" }, field("Who does it", pick(s.who || "agent", WHO, (v) => (s.who = v))), field("Note: what to do if something unexpected happens", input(s.note, (v) => (s.note = v), { place: "Example: If a pop-up asks to save the password, press Never.", max: 400 }), "", true));
}
function stepFields(s, names, draw) {
  const tick = (key, label) => h("div", { class: "tick" }, toggle(!!s[key], (v) => { s[key] = v; }, label), label);
  const text = (label, key, place, opt = {}) => field(label, input(s[key], (v) => (s[key] = v), { place, area: opt.area, max: opt.max }), opt.hint, opt.wide);
  const win = (label = "In which window") => field(label, pick(s.window || "", [...(["send", "read", "model"].includes(s.kind) ? [] : [{ id: "", name: "The one in front" }]), ...names().map((n) => ({ id: n, name: n }))], (v) => (s.window = v), { place: names().length ? "Choose" : "Name a window in an Open step" }));
  const placeField = () => field("Place", pick(s.slot || "as_is", [{ id: "as_is", name: "Leave as it opens" }, { id: "auto", name: "Share the screen", about: "All windows with this choice, side by side" }, { id: "auto-left", name: "Share the left half" }, { id: "auto-right", name: "Share the right half" }, { id: "full", name: "Whole screen" }, { id: "left", name: "Left half" }, { id: "right", name: "Right half" }, { id: "top-left", name: "Top left quarter" }, { id: "top-right", name: "Top right quarter" }, { id: "bottom-left", name: "Bottom left quarter" }, { id: "bottom-right", name: "Bottom right quarter" }, { id: "third-1", name: "Left third" }, { id: "third-2", name: "Middle third" }, { id: "third-3", name: "Right third" }], (v) => (s.slot = v)));
  const account = () => field("Account", pick(s.account || "", S.accounts.map((a) => ({ id: a.id, name: a.name, about: `${siteName(a)}, ${a.plan}` })), (v) => { s.account = v; if (s.kind === "signin" && !s.window) s.window = S.accounts.find((a) => a.id === v).name; draw(); }, { place: S.accounts.length ? "Choose" : "Add one on the Accounts page" }));
  const kind = field("Step", pick(s.kind, Object.entries(KINDS).map(([id, [name, about]]) => ({ id, name, about })), (v) => { for (const k of Object.keys(s)) if (!["kind", "window", "text", "note", "who"].includes(k)) delete s[k]; s.kind = v; if (v === "open" || v === "signin") s.slot = "as_is"; if (v === "wait") s.seconds = 5; if (v === "copy") s.what = "selection"; draw(); }));
  return [kind, ...({
    open: () => [text("What", "what", "chatgpt.com, Notepad, Downloads..."), text("Call this window", "window", "Example: Notes", { max: 60 }),
      placeField(),
      installed.length > 0 && field("Browser", pick(s.browser || "", [{ id: "", name: "Not a website" }, ...installed.map((x) => ({ id: x.id, name: x.name }))], (v) => { s.browser = v; s.profile = ""; draw(); })),
      s.browser && many(s) > 0 && profileField(browserOf(s), s.profile, (v) => (s.profile = v))],
    button: () => [win(), s.spot && field("It looks like this", h("div", { class: "look" }, h("img", { src: `data:image/png;base64,${s.spot.pic}`, alt: "The button you pressed" }), btn("Use a name instead", () => { delete s.spot; draw(); }, { small: true }))), text("The button's name", "what", "Example: Log out", { max: 80 }), field("Or choose it", findButton((v) => { s.what = v; draw(); })), field("If there are more", pick(s.pick || (s.nth ? String(s.nth) : ""), [{ id: "", name: "The best match" }, { id: "last", name: "The lowest one" }, ...[1, 2, 3, 4, 5, ...(s.nth > 5 ? [s.nth] : [])].map((n) => ({ id: String(n), name: `Number ${n} from the top` }))], (v) => { delete s.nth; delete s.pick; if (v === "last") s.pick = v; else if (v) s.nth = +v; })), tick("optional", "Go on if it isn't there")],
    popups: () => [win()],
    attach: () => [win("Which chat"), field("Or choose them", btn("Choose files", async () => { const r = await ask("choose_file"); if (r.ok && r.paths) { s.what = r.paths; draw(); } }, { ic: "paperclip" })), text("Files", "what", "One file on each line. {{Download}} is the file downloaded before", { area: true, wide: true })],
    download: () => [win(), text("The button's name", "what", "Example: Download", { max: 80 }), field("Or choose it", findButton((v) => { s.what = v; draw(); })), text("Save where it is as", "save", "Download", { max: 60 })],
    tofile: () => [text("File name", "what", "Example: Answer.txt", { max: 80, hint: "Goes to Documents, Nyenz Automation Agent. An older file is never written over." }), text("What goes in it", "text", "{{ChatGPT}}", { area: true, wide: true })],
    signin: () => [account(), text("Call this window", "window", "Example: ChatGPT", { max: 60 }), placeField()], signout: () => [account(), win()],
    type: () => [win(), text("The box's name", "what", "Empty: where the cursor is", { max: 80 }), tick("enter", "Press Enter after"), text("Text", "text", "", { area: true, wide: true })],
    model: () => [win("Which chat"), ...modelFields(s, "", draw)],
    send: () => [win("Which chat"), text("Question", "text", "", { area: true, wide: true })],
    read: () => [win("Which chat"), text("Save the answer as", "save", s.window || "Answer", { max: 60 }), field("What to take", pick(s.take || "", [{ id: "", name: "The whole answer" }, { id: "code", name: "Only the code" }, { id: "panel", name: "The side panel", about: "Such as Claude's artifact beside the chat" }], (v) => (s.take = v)))],
    copy: () => [win(), field("Copy", pick(s.what || "selection", [{ id: "selection", name: "What is selected" }, { id: "all", name: "Everything (Ctrl+A)" }, { id: "clipboard", name: "What a Copy button copied" }, { id: "mine", name: "My own last message" }], (v) => (s.what = v))), text("Save as", "save", "Copied", { max: 60 })],
    paste: () => [win(), tick("enter", "Press Enter after"), text("Text", "text", "", { area: true, wide: true })], press: () => [win(), text("Keys", "keys", "ctrl+t", { max: 40 })],
    wait: () => [field("Seconds", input(String(s.seconds || 5), (v) => (s.seconds = parseInt(v.replace(/\D/g, ""), 10) || 0), { max: 5 }))],
    me: () => [text("Tell me", "message", "Example: Check the text, then press Continue", { wide: true })], do: () => [text("What should I do?", "text", "Example: Search for shoes on this page", { area: true, wide: true })],
  }[s.kind]())];
}

// ------------------------------------------------------------------ Answers
const logLine = (l) => h("div", { class: { step: "begin", good: "good", bad: "bad", warn: "wait", ask: "wait", quiet: "quiet" }[l.tone] || "" }, h("time", {}, clock(l.t)), h("span", {}, l.text));
let logOpen = false;
function drawAnswers() {
  const right = h("div", { class: "pane" });
  let run = null, seen = "";
  const past = () => runs().filter((r) => !OPEN.includes(r.status) || r.id === openRun);
  const load = async () => { if (!openRun) { run = null; return draw(); } const id = openRun, r = await ask("run", id); if (id !== openRun) return; run = r.ok ? r.run : null; if (!run) openRun = ""; draw(); };
  const show = (id) => { openRun = id; seen = ""; redraw(); };
  const again = async (start) => { const r = await ask("again", run.id, start); if (r.ok) await added(run.id); };
  const draw = () => {
    if (!run) return right.replaceChildren(h("div", { class: "blank" }, h("h2", {}, "Answers come back here"), h("p", {}, past().length ? "Choose a task on the left to read what it brought back." : "When a task finishes, you read and copy its answers side by side."), !past().length && btn("Ask my chats", () => go("chats"), { ic: "messages-square", kind: "main-b" })));
    const open = OPEN.includes(run.status), id = run.id, names = [...run.order, ...(run.saved.Result && !run.order.includes("Result") ? ["Result"] : [])];
    right.replaceChildren(h("div", { class: "title" }, h("div", {}, h("h1", {}, run.name), h("p", { class: STATUS[run.status][1] }, STATUS[run.status][0] + (run.error ? ": " + run.error : ""))),
      run.status === "sleeping" && btn("Try now", async () => { await ask("wake_now", id); await refresh(); }, { ic: "play", kind: "main-b" }), open && btn("Stop", async () => { await ask("stop", id); await refresh(); }, { ic: "square" }), ["failed", "stopped"].includes(run.status) && btn("Go on from this step", () => again(false), { kind: "main-b", ic: "play" }),
      !open && btn("Do it all again", () => again(true), { ic: "refresh-cw" }), run.way?.length > 0 && run.status === "done" && !run.learned && btn("Remember this way", async () => { await keepWay(id); seen = ""; redraw(); }, { ic: "brain" }), runs().find((r) => r.id === id)?.can_keep && btn("Remember what I did", async () => { await keepMine(id); seen = ""; redraw(); }, { ic: "brain" }), run.order.length > 0 && btn("Save as a file", async () => { const r = await ask("export", id); if (r.ok && r.path) toast("Saved: " + r.path); }, { ic: "save" }),
      !open && btn("Delete", async () => { if (!(await ask("delete_run", id)).ok) return; openRun = ""; await refresh(); toast("Deleted.", "good", { name: "Bring it back", run: async () => { await ask("restore_run", id); await refresh(); } }); }, { ic: "trash-2" })),
    names.length > 0 && h("div", { class: "answers" }, names.map((n) => h("article", { class: "answer" }, h("header", {}, h("h3", {}, n), btn("Copy", async () => { if ((await ask("copy_text", run.saved[n])).ok) toast("Copied."); }, { ic: "copy", small: true })), h("pre", { tabindex: "0" }, run.saved[n])))),
    h("section", { class: "card fold" + (logOpen || !names.length ? " open" : "") }, h("button", { "aria-expanded": String(logOpen || !names.length), onclick: () => { logOpen = !(logOpen || !names.length); draw(); } }, icon("chevron-down"), "What happened"), (logOpen || !names.length) && h("div", { class: "log" }, run.log.map(logLine))));
  };
  live.push(() => { const r = runs().find((x) => x.id === openRun), now = JSON.stringify([openRun, r && [r.status, r.at, r.now], !r && past().length]); if (now !== seen) { seen = now; load(); } });
  draw();
  const left = h("aside", { class: "rail" }, h("header", {}, h("h1", {}, "Answers")), part(() => [openRun, past().map((r) => [r.id, r.status])], () => past().length ? past().map((r) => h("button", { class: "item" + (r.id === openRun ? " on" : ""), onclick: () => show(r.id) }, h("b", {}, r.name),
    h("span", { class: "row" }, h("small", {}, day(r.created)), r.status !== "done" && h("span", { class: "st " + STATUS[r.status][1] }, STATUS[r.status][0].split(" by")[0])))) : h("p", { class: "empty" }, "No answers yet."), { class: "scroll" }),
    S.old_results && h("div", { class: "in-pad", style: "padding-top:12px" }, btn("Answers from the old version", () => ask("open_folder", "old"), { small: true })));
  redraw();
  return [h("div", { class: "split" }, left, right)];
}

// ------------------------------------------------------------------ Accounts
const ACCOUNT_SITES = { chatgpt: ["ChatGPT", "https://chatgpt.com/"], claude: ["Claude", "https://claude.ai/new"], gemini: ["Gemini", "https://gemini.google.com/app"], other: ["Another site", ""] };
const siteName = (a) => (a.site === "other" ? hostOf(a.url) : ACCOUNT_SITES[a.site][0]);
const when = (t) => { const d = new Date(t * 1000), same = d.toDateString() === new Date().toDateString(); return d.toLocaleString([], same ? { hour: "numeric", minute: "2-digit" } : { weekday: "short", hour: "numeric", minute: "2-digit" }); };
const busyUntil = (a) => Math.max(0, (a.ready_at || 0) - Date.now() / 1000);
const readyText = (a) => (busyUntil(a) > 0 ? `Ready ${a.ready_about ? "about " : "at "}${when(a.ready_at)}, ${span(Math.ceil(busyUntil(a) / 60) * 60).replace(/ 0 (s|min)$/, "")} left` : a.limited_at && !a.ready_at ? "Used up. No time is known" : a.limited_at ? "Should be ready again" : "Ready");
let editing = null, timing = "";
function drawAccounts() {
  const box = h("div", { class: "flow accounts" });
  const draw = () => {
    const rows = S.accounts.map((a) => (editing?.id === a.id ? accountForm(draw) : accountCard(a, draw)));
    box.replaceChildren(...rows, editing && !editing.id ? accountForm(draw) : h("button", { class: "seat add", onclick: () => { editing = { name: "", site: "chatgpt", email: "", plan: "free", browser: S.settings.browser || installed[0]?.id || "", profile: "", url: "" }; draw(); } }, icon("plus"), "Add an account"));
  };
  let seen = "";
  live.push(() => { const now = JSON.stringify([S.accounts, Math.floor(Date.now() / 30000)]); if (now !== seen) { const typing = box.contains(document.activeElement) && document.activeElement.matches("input"); if (typing) return; seen = now; draw(); } });
  ask("browsers").then((r) => { installed = r.browsers || []; draw(); });
  draw();
  return [h("div", { class: "title" }, h("div", {}, h("h1", {}, "Accounts"), h("p", { class: "hint" }, "Add as many as you have. I never ask for a password: you sign in once, and I use it from then on."))), box];
}
function accountCard(a, draw) {
  const b = installed.find((x) => x.id === a.browser), p = b?.profiles.find((x) => x.folder === a.profile), left = busyUntil(a), twin = S.accounts.some((x) => x.id !== a.id && x.site === a.site && (x.url || "") === (a.url || "") && x.browser === a.browser && x.profile === a.profile);
  const timer = async (m, words = "") => { const r = await ask("set_timer", a.id, m, words); if (r.ok) { timing = ""; await refresh(); toast(m || words ? `I tell you when ${a.name} should be ready.` : `${a.name} is marked ready.`); } };
  const words = timing === a.id && input("", () => {}, { place: "3:40 PM, Monday 9 AM, in 2 hours", max: 60 });
  if (words) { words.addEventListener("keydown", (e) => { if (e.key === "Enter") timer(0, words.value); }); setTimeout(() => words.focus()); }
  const set = btn("Timer", () => menu(set, [{ id: "0", name: "Ready now" }, { id: "words", name: "Type the time", about: "As the site says it" }, ...[[60, "1 hour"], [120, "2 hours"], [180, "3 hours"], [300, "5 hours"], [1440, "1 day"], [10080, "1 week"]].map(([m, n]) => ({ id: String(m), name: "In " + n }))], "", (v) => { if (v === "words") { timing = a.id; draw(); } else timer(+v); }), { ic: "clock", small: true });
  const go2 = async (what) => { const r = await ask("start_account", a.id, what); if (r.ok) await added(r.id); };
  return h("section", { class: "seat acc" }, h("header", {}, h("h3", {}, a.name), h("span", { class: "plan" }, a.plan === "paid" ? "Paid" : "Free"), btn("", () => { editing = { ...a }; draw(); }, { ic: "pencil", title: `Change ${a.name}` }),
        btn("", async () => { await ask("delete_account", a.id); await refresh(); draw(); toast(`Deleted ${a.name}.`, "good", { name: "Bring it back", run: async () => { await ask("restore_account", a.id); await refresh(); } }); }, { ic: "trash-2", title: `Delete ${a.name}` })),
    h("div", {}, h("div", { class: "ready " + (left > 0 || (a.limited_at && !a.ready_at) ? "wait" : "good") }, icon(left > 0 ? "clock" : "check"), h("b", {}, readyText(a))), left > 0 && a.limit_said && h("p", { class: "hint" }, `It said: ${a.limit_said}`),
      h("p", { class: "facts" }, h("b", {}, siteName(a)), a.email && h("span", {}, a.email), h("span", {}, `${b?.name || "Usual browser"}, ${p?.name || "last used profile"}`), a.signed_in && h("span", { class: "good" }, "Signed in there now")), a.note && h("p", { class: "hint" }, a.note),
      twin && h("p", { class: "hint" }, "Shares its profile with another account, so I sign in and out to change. A profile of its own is faster and safer."),
      words && field("When is it ready again", words), words && h("div", { class: "row" }, btn("Set", () => timer(0, words.value), { small: true, kind: "main-b" }), btn("Cancel", () => { timing = ""; draw(); }, { small: true })),
      h("div", { class: "row" }, btn("Sign in", () => go2("signin"), { ic: "log-in", small: true }), a.site !== "gemini" && btn("Sign out", () => go2("signout"), { ic: "log-out", small: true }), set)));
}
function accountForm(draw) {
  const e = editing, b = installed.find((x) => x.id === e.browser), name = input(e.name, (v) => (e.name = v), { place: "Example: Claude work", max: 60 });
  const save = async () => { if (!e.name.trim()) return wrong(name, "Give the account a name."); const r = await ask("save_account", e); if (!r.ok) return; editing = null; await refresh(); draw(); toast("Saved."); };
  return h("section", { class: "seat acc form" }, h("header", {}, h("h3", {}, e.id ? "Change account" : "New account")), h("div", {}, field("Name", name),
    field("Site", pick(e.site, Object.entries(ACCOUNT_SITES).map(([id, x]) => ({ id, name: x[0] })), (v) => { e.site = v; draw(); })), e.site === "other" && field("Web address", input(e.url, (v) => (e.url = v), { place: "https://...", max: 400 })),
    field("Gmail or other email", input(e.email, (v) => (e.email = v), { place: "name@gmail.com", max: 120 })), field("Plan", pick(e.plan, [{ id: "free", name: "Free" }, { id: "paid", name: "Paid" }], (v) => (e.plan = v))),
    field("Browser", pick(e.browser, installed.map((x) => ({ id: x.id, name: x.name })), (v) => { e.browser = v; e.profile = ""; draw(); }, { place: "Usual browser" })), b?.profiles.length > 0 && profileField(b, e.profile, (v) => (e.profile = v)),
    field("Note for yourself", input(e.note, (v) => (e.note = v), { place: "Example: for simple jobs", max: 300 })), h("div", { class: "row end" }, btn("Cancel", () => { editing = null; draw(); }), btn("Save", save, { kind: "main-b", ic: "save" }))));
}

// ------------------------------------------------------------------ Laptop
function drawLaptop() {
  const top = h("section", { class: "panel lap" }), list = h("section", { class: "card" }), disk = h("section", { class: "card" });
  let gone = false;
  const meter = (name, pct, text) => h("div", { class: "meter" + (pct >= 90 ? " bad" : pct >= 75 ? " wait" : "") }, h("span", {}, name), h("b", {}, pct == null ? "\u2013" : `${pct}%`), bar((pct || 0) / 100), h("small", {}, text));
  const look = async () => {
    const r = await ask("laptop"); if (gone || !r.ok) return;
    top.replaceChildren(h("div", { class: "head" }, h("div", { class: "grow" }, h("h1", { class: r.tone }, r.word), h("p", {}, r.why))), h("div", { class: "meters" }, meter("Processor", r.cpu, "all programs together"), meter("Memory", r.memory, `${gb(r.memory_used)} of ${gb(r.memory_total)}`), meter("Graphics chip", r.graphics, r.graphics == null ? "Windows gives no number" : "the AI brain and videos"), meter("Disk", r.disk, `${gb(r.disk_free)} free`)));
    const most = Math.max(...r.programs.map((g) => g.memory), 1);
    list.replaceChildren(h("div", { class: "row" }, h("h2", { class: "grow" }, "What is running, heaviest first"), h("span", { class: "hint" }, "I only look. I close nothing.")), h("div", { class: "progs" }, h("div", { class: "prog-row cap" }, h("span", {}, "Program"), h("span", {}, "Processor"), h("span", {}, "Memory")),
      r.programs.map((g) => h("div", { class: "prog-row" + (g.mine ? " mine" : "") }, h("span", {}, g.name, h("small", {}, `${g.count} ${g.count === 1 ? "part" : "parts"}`)), h("b", {}, g.cpu.toFixed(g.cpu < 10 ? 1 : 0) + "%"), h("b", {}, gb(g.memory)), h("i", { style: `width:${Math.max(1, (g.memory * 100) / most)}%` })))));
  };
  const room = async () => {
    const r = await ask("space"); if (gone || !r.ok) return;
    const act = { models: btn("Choose", () => go("brain"), { small: true }), logs: btn("Empty", async () => { if ((await ask("clean_space", "logs")).ok) { await room(); toast("Emptied."); } }, { small: true }),
      data: btn("Clear finished tasks", async () => { if (await confirmBox("Clear finished tasks?", "Finished and stopped tasks leave the list with their answers. Saved tasks and accounts stay. They are kept in the bin for 90 days.", "Clear") && (await ask("clean_space", "data")).ok) { await room(); await refresh(); toast("Cleared."); } }, { small: true }) };
    disk.replaceChildren(h("h2", {}, "What this app takes on the disk"), h("div", {}, r.parts.map((p) => h("div", { class: "set" }, h("div", {}, h("b", {}, p.name), h("span", { class: "hint" }, gb(p.size))), act[p.id] || h("span")))), h("p", { class: "hint" }, "Pictures of your screen are never kept, so they take nothing."));
  };
  top.append(h("p", { class: "hint" }, "Looking...")); look(); setTimeout(() => !gone && look(), 900); room();
  const tick = setInterval(() => { if (page !== "laptop" || !top.isConnected) { gone = true; clearInterval(tick); } else if (!asleep) look(); }, 2000);
  return [top, h("div", { class: "cols lapcols" }, list, disk)];
}

// ------------------------------------------------------------------ AI brain
let results = [], editKey = "";
function drawBrain() {
  const load = async () => { results = (await ask("test_results")).results || []; redraw(); };
  let was = false;
  live.push(() => { const now = !!S.test?.running; if (was && !now) load(); was = now; });
  load();
  return [
    h("div", { class: "title" }, h("div", {}, h("h1", {}, "AI brain"), h("p", { class: "hint" }, "Decides what to press when a task is more than a simple command. When the first can't answer, the next one takes over.")),
      part(() => [S.settings.brain_order, S.settings.online_ok], () => S.settings.online_ok && h("div", { style: "width:270px" }, pick(S.settings.brain_order, [{ id: "online_first", name: "Online first, laptop as backup" }, { id: "local_only", name: "Only this laptop (private)" }], async (v) => { await ask("set", "brain_order", v); await refresh(); })))),
    part(() => [S.test], () => S.test?.running && h("section", { class: "card" }, h("div", { class: "row" }, h("b", { class: "grow" }, `Testing ${S.test.brain}: ${S.test.done ? `job ${S.test.done} of ${S.test.of} done` : "waking it up"}`), btn("Stop", () => ask("stop_test"), { ic: "square", small: true })), bar(S.test.done / S.test.of))),
    part(() => [S.settings.online_ok], () => h("section", { class: "card" }, h("div", { class: "set", style: "padding:0;border:0" }, h("div", {}, h("b", {}, "Use online brains"), h("span", { class: "hint" }, "Faster and smarter, with a free daily limit. Pictures and text of the window I work in go to Google or OpenRouter, so keep the ERP, banking and passwords off the screen.")),
      toggle(S.settings.online_ok, async (v) => { const r = await ask("set", "online_ok", v); await refresh(); return r.ok; }, "Use online brains")))),
    h("div", { class: "relay" }, part(() => [S.online.map((o) => [o.has_key, o.resting > 0]), S.settings.online_ok, S.settings.brain_order, S.test?.running, results, editKey], () => laneOrder().map((l, i) => l.online ? onlineLane(l.online, l.on ? i + 1 : 0) : null)),
      h("section", { class: "panel lane" }, part(() => [laneOrder().map((l) => l.on)], () => place(laneOrder().filter((l) => l.on).length), {}), h("div", {}, h("h2", {}, "This laptop"), h("p", { class: "hint" }, "Free and private. Works without internet.")),
        part(() => [S.local.models, S.local.download, S.local.graphics, S.settings.allow_processor, S.test?.running, results], drawLocal, { class: "lane" }))),
    part(() => [S.voice.here, S.voice.download], () => { const v = S.voice, d = v.download && !v.download.finished ? v.download : null; return h("section", { class: "card" }, h("div", { class: "row" }, icon("mic"), h("div", { class: "grow" }, h("b", {}, "Talking to it"), h("p", { class: "hint" }, d?.error || (v.here ? "Press the microphone below and speak English. The words appear in the bar, so you can check them first. What you say stays on this laptop." : `Say it instead of typing. One download of ${gb(v.size)}, then it works without internet.`))),
      v.here ? btn("Remove", async () => { if (await confirmBox("Remove the hearing part?", `This frees ${gb(v.size)}. You can download it again.`, "Remove")) { await ask("voice", "remove"); await refresh(); } }, { small: true, ic: "trash-2" }) : d && !d.error ? btn("Stop", async () => { await ask("voice", "stop_get"); await refresh(); }, { small: true, ic: "square" }) : btn(d ? "Go on" : "Download", async () => { await ask("voice", "get"); await refresh(); }, { small: true, ic: "download" })), d && !d.error && bar(d.done / d.total)); })];
}
const usesOnline = () => S.settings.online_ok && S.settings.brain_order === "online_first";
const laneOrder = () => [...S.online.map((o) => ({ online: o, on: usesOnline() })), { on: true }];
const place = (n) => h("div", { class: "place" }, n ? h("b", {}, n) : null, n === 1 ? "Asked first" : n ? "Takes over next" : "Not used now");
const startTest = (id) => async () => { await ask("start_test", id); await refresh(); };
function numbers(key) {
  const r = results.find((x) => x.key === key);
  if (!r) return h("p", { class: "hint" }, "Not tested yet. The speed test gives five small jobs and touches nothing on your screen.");
  if (r.error) return h("p", { class: "bad" }, r.error);
  return h("div", {}, h("div", { class: "nums" }, h("div", {}, h("b", { class: r.right >= 4 ? "good" : r.right >= 3 ? "wait" : "bad" }, `${r.right}/${r.of}`), "right"), h("div", {}, h("b", {}, r.plain != null ? r.plain + "s" : "?"), "a step"), h("div", {}, h("b", {}, r.picture != null ? r.picture + "s" : "?"), "a picture")),
    h("p", { class: "hint", style: "margin-top:6px" }, `Tested ${day(r.at)}` + (r.graphics == null ? "" : r.graphics ? ", on the graphics chip" : ", on the processor")));
}
function onlineLane(o, n) {
  let value = "";
  const box = input("", (v) => (value = v), { secret: true, place: "Paste the key here", max: 400 });
  const save = async () => { if (!value.trim()) return wrong(box, "Paste the key first."); if (!(await ask("save_key", o.id, value)).ok) return; editKey = ""; if (S.settings.online_ok) { const r = await ask("test_key", o.id); if (r.ok) toast(`${o.name} works. It answered in ${r.seconds} seconds.`); } else toast("Key saved. Turn on online brains to use it."); await refresh(); };
  return h("section", { class: "card lane" + (n ? "" : " off") }, place(n), h("div", {}, h("h2", {}, o.name), h("p", { class: o.has_key ? (o.resting ? "wait" : "good") : "hint" }, o.has_key ? (o.resting ? "Free limit reached, resting" : "Key saved") : "Needs a free key")),
    o.has_key ? [numbers(o.id), h("div", { class: "row" }, btn("Speed test", startTest(o.id), { small: true, ic: "gauge", disabled: !!S.test?.running || !S.settings.online_ok }), btn("Remove key", async () => { await ask("save_key", o.id, ""); await refresh(); }, { small: true, ic: "trash-2" }))]
      : [field("Key", box), h("div", { class: "row" }, btn("Save", save, { ic: "key-round", small: true }), btn("Get a free key", () => ask("open_page", o.id), { small: true, ic: "globe" }))]);
}
function drawLocal() {
  const L = S.local, d = L.download, g = L.graphics, chosen = L.models.find((m) => m.chosen);
  return [
    h("div", { class: "row" }, icon("cpu"), h("span", { class: "grow" }, g == null ? h("span", { class: "wait" }, "Checking the graphics chip...") : g.length ? h("b", { class: "good" }, g[0].name) : h("b", { class: "wait" }, "No graphics chip found")), btn("", async () => { await ask("check_graphics"); await refresh(); }, { small: true, ic: "refresh-cw", title: "Check the graphics chip again" })),
    g && !g.length && h("div", { class: "row", style: "flex-wrap:nowrap" }, h("span", { class: "grow hint" }, "Update the Intel graphics driver, then check again. Or let it use the processor, which is slower."), toggle(S.settings.allow_processor, async (v) => { const r = await ask("set", "allow_processor", v); await refresh(); return r.ok; }, "Allow the processor")),
    chosen?.installed && [numbers(chosen.id), h("div", { class: "row" }, btn("Speed test", startTest("local"), { small: true, ic: "gauge", disabled: !!S.test?.running }))],
    ...L.models.map((m) => {
      const mine = d && d.model === m.id && !d.finished;
      return h("div", { class: "glass", style: "display:grid;gap:8px" }, h("div", { class: "row" }, h("div", { class: "grow" }, h("b", {}, m.label), h("div", { class: "hint" }, `${m.name}, ${gb(m.size)}`)),
        m.installed ? [m.chosen ? h("span", { class: "st good" }, "In use") : btn("Use", async () => { await ask("set", "local_model", m.id); await refresh(); }, { small: true }),
          btn("", async () => { if (await confirmBox("Remove this model?", `${m.name} leaves this laptop and frees ${gb(m.size)}. You can download it again.`, "Remove")) { await ask("remove_model", m.id); await refresh(); } }, { small: true, ic: "trash-2", title: "Remove " + m.name })]
          : mine && !d.error ? btn("Stop", async () => { await ask("stop_download"); await refresh(); }, { small: true, ic: "square" }) : btn(mine ? "Go on" : "Download", async () => { await ask("download_model", m.id); await refresh(); }, { small: true, ic: "download", kind: m.id === "tiny" ? "main-b" : "", disabled: !!d && !d.finished && !d.error })),
      mine && !d.error && [bar(d.done / d.total), h("span", { class: "hint" }, d.done >= d.total ? "Checking the file" : `${gb(d.done)} of ${gb(d.total)}` + (d.speed > 0 ? `, about ${Math.max(1, Math.round((d.total - d.done) / d.speed / 60))} min left` : ""))], mine && d.error && h("span", { class: "bad" }, d.error));
    })];
}

// ------------------------------------------------------------------ Settings
const THEMES = [["dispatch", "Dispatch", ["#EBEFED", "#1D5F5B", "#DAE2DF", "#FFC62E"]], ["night", "Night shift", ["#111716", "#29433F", "#27312F", "#FFC93C"]], ["plum", "Plum and lime", ["#F1EDF1", "#61396A", "#E3DAE4", "#D2E24C"]]];
function drawSettings() {
  const set = async (k, v) => { const r = await ask("set", k, v); await refresh(); return r.ok; };
  const row = (name, about, control, wide) => h("div", { class: "set" }, h("div", {}, h("b", {}, name), about && h("span", { class: "hint" }, about)), h("div", { class: wide ? "side-c" : "" }, control));
  const flip = (k, name, about) => row(name, about, toggle(S.settings[k], (v) => set(k, v), name));
  const choose = (k, name, about, list) => row(name, about, pick(S.settings[k], list, (v) => set(k, v)), true);
  const num = (list, unit) => list.map((n) => ({ id: n, name: `${n} ${unit}` }));
  const browserBox = h("div", { style: "display:contents" });
  ask("browsers").then((r) => { installed = r.browsers || []; browserBox.replaceChildren(choose("browser", "Browser for websites", "Choose the one where you are signed in.", [{ id: "", name: "First one found" }, ...installed.map((b) => ({ id: b.id, name: b.name }))])); });
  return [h("h1", {}, "Settings"), h("div", { class: "cols" },
    h("section", { class: "card" }, h("h2", {}, "While it works"), h("div", {}, flip("start_with_windows", "Start with Windows", "Starts quietly beside the clock and goes on with open tasks."), flip("ask_on_top", "Ask me over everything", "When I need you and this app is not in front, a small bar shows my question over your other windows."), flip("side_by_side", "Use the waiting time", "While one task waits for an answer, the next one may start. Only one ever uses the mouse."), flip("quiet", "Leave me the mouse", "While you use the mouse, buttons are pressed without it where Windows allows that."), flip("close_popups", "Close pop-ups by itself", "Only harmless ones: Not now, No thanks, Reject all."), flip("keep_awake", "Keep the laptop awake", "Only while a task runs. The screen stays on too, so Windows does not lock itself."),
      choose("park_minutes", "Wait for me", "After this long I start the next task and keep my question open.", num([1, 5, 10, 30, 60], "min")), choose("ai_max_turns", "Most AI steps in one task", "Stops a task that is going nowhere.", num([10, 20, 40, 60], "steps")), browserBox)),
    h("div", { class: "stack" }, h("section", { class: "card" }, h("h2", {}, "Look"), part(() => [S.settings.theme], () => THEMES.map(([id, name, c]) => h("button", { class: "theme" + (S.settings.theme === id ? " on" : ""), "aria-pressed": String(S.settings.theme === id), onclick: async () => { document.documentElement.dataset.theme = id; await set("theme", id); } },
      h("div", { class: "pic", style: `background:${c[0]}` }, h("div", { style: `background:${c[1]}` }), h("div", {}, h("span", { style: `background:${c[2]}` }), h("span", { style: `background:${c[3]};width:45%` }), h("span", { style: `background:${c[2]}` }))), name)), { class: "themes" }), flip("calm", "Less movement", "Turns the small animations off.")), addonCard(),
    h("section", { class: "card" }, h("h2", {}, "Updates and help"), h("div", {}, flip("auto_update", "Update by itself", "Only when no task is open."),
      row("Version " + S.version, "", part(() => [S.update.state, S.update.version], () => btn(S.update.state === "newest" ? "You have the newest" : "Look for an update", async () => { await ask("check_update"); await refresh(); if (S.update.state === "available") toast(`Version ${S.update.version} is ready on the Desk page.`); }, { ic: "refresh-cw", small: true }))),
      row("When something went wrong", "The log has technical details only, never your texts or keys.", btn("Open log", () => ask("open_folder", "log"), { small: true })), row("Files I saved for you", "In Documents, Nyenz Automation Agent.", btn("Open folder", () => ask("open_folder", "files"), { small: true })), row("Your tasks and answers", "Kept on this laptop only.", btn("Open folder", () => ask("open_folder", "data"), { small: true }))))))];
}

/** The add-on that lets a task work in web pages of its own. Added once for each browser profile, by the person. */
function addonCard() {
  const box = h("div", {});
  let info = null, open = "", said = "";
  const load = async () => { const r = await ask("addon"); if (r.ok) { info = r; draw(); } };
  const steps = (p) => h("ol", { class: "how" },
    h("li", {}, "Open the browser's page for add-ons.", btn("Open that page", () => ask("addon_page", p.browser, p.profile), { small: true, ic: "app-window" })),
    h("li", {}, "At the top right of that page, switch on Developer mode."),
    h("li", {}, "Press Load unpacked. A window to choose a folder opens."),
    h("li", {}, "Copy this address, paste it in that window's Folder box and press Select Folder.", h("code", {}, info.folder), btn("Copy the address", async () => { if ((await ask("copy_text", info.folder)).ok) toast("Copied. Paste it in the Folder box."); }, { small: true, ic: "copy" })),
    h("li", {}, "Come back here and press Check.", btn("Check", async () => { const r = await ask("addon_check", p.browser, p.profile); if (r.ok) { open = ""; toast(`${p.name} is ready for work in the background.`); } await load(); }, { small: true, ic: "check", kind: "main-b" })));
  const draw = () => box.replaceChildren(...(!info ? [h("p", { class: "hint" }, "Looking at your browsers...")] : info.profiles.length ? info.profiles.map((p) => { const id = p.browser + p.profile; return h("div", { class: "prof" }, h("div", { class: "row" }, h("div", { class: "grow" }, h("b", {}, p.name), h("p", { class: "hint" }, p.has ? (p.on ? "Ready" : "Added. It wakes up when a task needs it") : "Not added yet")),
      btn(open === id ? "Close" : p.has ? "Check" : "Add it", async () => { if (p.has && open !== id) { const r = await ask("addon_check", p.browser, p.profile); if (r.ok) toast(`${p.name} is ready.`); else open = id; await load(); } else { open = open === id ? "" : id; draw(); } }, { small: true, ic: open === id ? "x" : p.has ? "check" : "plus" })), open === id && steps(p)); })
    : [h("p", { class: "hint" }, "I found no Brave, Chrome or Edge on this laptop.")]));
  draw(); load();
  return h("section", { class: "card" }, h("h2", {}, "Work in the background"), h("p", { class: "hint" }, "A task can work in its own web pages while you use the laptop. It needs a small add-on in the browser profile, added once. The add-on talks to this app only. You stay the one who signs in and proves that you are human."), box);
}

// ------------------------------------------------------------------ keeping up to date
function redraw() { for (const f of [...live]) f(); drawStatus(); drawMic(); }
let asleep = false, rouse = null, asked = 0, topSeen = "", pinged = new Set();
async function refresh() {
  const mine = ++asked;
  let r;
  try { r = await window.pywebview.api.poll(S ? S.stamp : "", page); } catch { return; }
  if (!r.ok || mine < asked) return; // an older answer never replaces a newer one
  asleep = !!r.hidden; document.documentElement.classList.toggle("asleep", asleep);
  if (r.same) { if (!asleep && S) redraw(); return; }
  S = r; full = r.full;
  document.documentElement.classList.toggle("calm", !!S.settings.calm);
  if (S.learned && !pinged.has("l" + S.learned.id)) { pinged.add("l" + S.learned.id); learned(S.learned); }
  for (const run of runs()) if (run.ask && !pinged.has(run.id + run.ask.since)) { pinged.add(run.id + run.ask.since); if (page !== "desk") toast(`${run.name} needs you`, "wait", { name: "Show", run: () => go("desk") }); }
  for (const n of S.news) if (!pinged.has("n" + n.t)) { pinged.add("n" + n.t); toast(n.text, "good", { name: "Accounts", run: () => go("accounts") }); }
  const now = JSON.stringify([waiting(), S.paused]);
  if (now !== topSeen) { topSeen = now; drawTop(); }
  redraw();
}
async function begin() {
  await refresh();
  if (!S) return setTimeout(begin, 300);
  document.documentElement.dataset.theme = S.settings.theme;
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && S.voice.state === "listening") ask("voice", "cancel"); });
  document.addEventListener("contextmenu", (e) => { if (!e.target.closest(".in, pre")) e.preventDefault(); });
  drawCommand(); go("desk");
  (async function loop() { for (;;) { await new Promise((k) => { rouse = k; setTimeout(k, asleep || document.hidden ? 5000 : S.voice.state !== "idle" ? 180 : 700); }); await refresh(); } })();
  window.nyenzWake = () => rouse?.(); document.addEventListener("visibilitychange", () => document.hidden || rouse?.());
  window.nyenzReady = true;
}
if (window.pywebview?.api?.state) begin(); else window.addEventListener("pywebviewready", begin);
