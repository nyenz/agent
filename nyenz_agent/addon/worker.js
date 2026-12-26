// Asks the app on this computer (127.0.0.1 only) what to do, does it in the app's own tabs, and answers.
// It can only do the few things listed in DO. It never runs code that somebody sends it.
"use strict";
let busy = false;
const wait = (ms) => new Promise((k) => setTimeout(k, ms));
/** Chrome sometimes never answers about a page that is just changing. Then the answer is not waited for. */
const soon = (p, ms) => Promise.race([p, wait(ms).then(() => { throw new Error("no answer in time"); })]);
const where = async () => (await fetch(chrome.runtime.getURL("config.json") + "?" + Date.now())).json();
async function me() {
  const known = (await chrome.storage.local.get("me")).me;
  if (known) return known;
  const id = crypto.randomUUID();
  await chrome.storage.local.set({ me: id });
  return id;
}
async function tell(path, body) {
  const c = await where();
  const r = await fetch(`http://127.0.0.1:${c.port}/${path}`, { method: "POST", headers: { "X-Nyenz": c.secret }, body: JSON.stringify({ me: await me(), version: chrome.runtime.getManifest().version, ...body }) });
  if (!r.ok) throw new Error(String(r.status));
  return r.json();
}

// ---- its own tabs
const mine = async () => (await chrome.storage.session.get("mine")).mine || { window: 0, tabs: [] };
const keep = (m) => chrome.storage.session.set({ mine: m });
const isMine = async (tab) => (await mine()).tabs.includes(tab);
async function ready(tab, ms) {
  for (const end = Date.now() + ms; Date.now() < end; await wait(150)) { const t = await chrome.tabs.get(tab).catch(() => null); if (!t) throw new Error("closed"); if (t.status === "complete" && !t.pendingUrl) return t; }
  return chrome.tabs.get(tab);
}
const here = (tab, func, args = [], world = "ISOLATED") => chrome.scripting.executeScript({ target: { tabId: tab }, func, args, world, injectImmediately: true }).then((r) => r[0]?.result);
async function page(tab, name, ...args) {
  const call = () => here(tab, (n, a) => (globalThis.nyenzPage ? { v: globalThis.nyenzPage[n](...a) } : null), [name, args]);
  let r = await soon(call(), 12000);
  if (!r) { await soon(chrome.scripting.executeScript({ target: { tabId: tab }, files: ["page.js"], injectImmediately: true }), 8000); r = await soon(call(), 12000); }
  return r?.v;
}
/** The page goes on working while nobody looks at it, and its Copy buttons give their words to the app instead of the person's clipboard. */
const early = (tab) => soon(chrome.scripting.executeScript({ target: { tabId: tab }, files: ["early.js"], world: "MAIN", injectImmediately: true }), 1500).catch(() => {});
chrome.tabs.onUpdated.addListener(async (tab, info, t) => {
  if (info.status === "loading" && (await isMine(tab))) early(tab);
  if (info.status === "complete") greet(t);
});
/** The app opened its hello page to find out which profile this is. */
const greeted = new Set();
async function greet(t) {
  const c = await where().catch(() => null);
  if (!c || greeted.has(t.id) || !t.url?.startsWith(`http://127.0.0.1:${c.port}/hello?n=`)) return;
  greeted.add(t.id);
  try { await tell("hello", { n: new URL(t.url).searchParams.get("n") }); } catch { greeted.delete(t.id); return; } // the page loads itself again, and with it this
  if ((await chrome.tabs.query({})).length > 1) chrome.tabs.remove(t.id); else chrome.tabs.update(t.id, { url: "chrome://newtab" }); // the last tab stays, or the browser would close
  work();
}
chrome.tabs.onRemoved.addListener(async (tab) => { const m = await mine(); if (m.tabs.includes(tab)) { m.tabs = m.tabs.filter((x) => x !== tab); await keep(m); } });

async function openPage({ url }) {
  if (!/^https?:\/\//.test(url)) throw new Error("only web pages");
  const m = await mine();
  let t = null;
  if (m.window) t = await soon(chrome.tabs.create({ windowId: m.window, url, active: true }), 6000).catch(() => null);
  if (!t) {
    const w = await soon(chrome.windows.create({ url, focused: false, state: "minimized" }), 8000);
    m.window = w.id; t = w.tabs[0];
  }
  m.tabs = [...m.tabs, t.id];
  await keep(m);
  await early(t.id);
  await ready(t.id, 20000);
  return { tab: t.id };
}
let line = Promise.resolve(); // one page is opened at a time, so two tasks never lose each other's tabs
const DO = {
  open: (what) => (line = line.catch(() => {}).then(() => openPage(what))),
  async info({ tab }) { const t = await chrome.tabs.get(tab).catch(() => null); return t && (await isMine(tab)) ? { title: t.title || "", url: t.url || "", loading: t.status !== "complete" } : null; },
  async page({ tab, name, args }) { if (!(await isMine(tab))) throw new Error("not mine"); if (!["look", "press", "write", "key", "copied", "files"].includes(name)) throw new Error("unknown"); return page(tab, name, ...args); },
  async back({ tab }) { await chrome.tabs.goBack(tab); },
  async reload({ tab }) { await chrome.tabs.reload(tab); await ready(tab, 25000); },
  /** Shows the page to the person, for a human check, a sign-in or a question. */
  async show({ tab }) { const t = await chrome.tabs.update(tab, { active: true }); await chrome.windows.update(t.windowId, { focused: true, state: "normal" }); },
  async hide() { const m = await mine(); if (m.window) await chrome.windows.update(m.window, { state: "minimized" }).catch(() => {}); },
  async close({ tab }) { if (await isMine(tab)) await chrome.tabs.remove(tab).catch(() => {}); },
  async renew() { setTimeout(() => chrome.runtime.reload(), 300); },
};
async function one(job) {
  let out;
  try { out = { id: job.id, ok: true, value: (await DO[job.do](job.with || {})) ?? null }; } catch (e) { out = { id: job.id, ok: false, error: String(e?.message || e).slice(0, 200) }; }
  for (let n = 0; n < 4; n++) { try { await tell("done", out); return; } catch { await wait(250 * (n + 1)); } }
}
const took = new Set(); // work that arrived. The app sends again what it doesn't find here, and nothing is ever done twice
/** Runs while the app has something to do. When the app rests or is closed, the clock below looks again now and then. */
async function work() {
  if (busy) return;
  busy = true;
  const awake = setInterval(() => chrome.runtime.getPlatformInfo(), 20000); // Chrome puts an add-on to sleep after 30 quiet seconds
  try { for (;;) { const r = await tell("next", { got: [...took].slice(-60) }); for (const job of r.jobs) if (!took.has(job.id)) { took.add(job.id); one(job); } if (r.rest) break; } } catch { /* the app is closed */ }
  clearInterval(awake); busy = false;
}
chrome.alarms.create("look", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(work); chrome.runtime.onStartup.addListener(work); chrome.runtime.onInstalled.addListener(work);
work();
chrome.tabs.query({}).then((all) => all.forEach(greet)); // the browser was just started with that page
