import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test, { mock } from "node:test"
import { setImmediate as settle } from "node:timers/promises"
import { createAppearance } from "../ui/appearance.js"
import { createMods, modsPage, modTabs, modTheme, panelData, readMods, themeProblem, themeTokens } from "../ui/mods.js"
import { overview } from "../ui/overviewCard.js"
import { conversation } from "../ui/state.js"

const key = "omh.desktop.mods.v1", guard = "omh.desktop.mods.starting"
const digest = n => String(n).repeat(64)
const dark = { bg: "#0d0e11", side: "#131418", tile: "#191b20", pop: "#1b1d23", raise: "#23252c", line: "#2b2d36",
  ink: "#f3f4f6", body: "#d6d9e0", dim: "#a4a8b3", faint: "#969aa7", pink: "#ed8cca", violet: "#c9a3ff", cyan: "#76d6ec",
  green: "#76deb2", amber: "#ebba7b", red: "#eb8e97" }
const theme = (colors = {}, layout = {}) => ({ base: "dark", colors, layout })
const panel = { id: "meter", name: "Meter <b>", version: "1", description: "", digest: digest(1), theme: null,
  panel: { title: "Meter" }, reads: ["usage"] }
const paper = { id: "paper", name: "Paper", digest: digest(2), theme: theme({ bg: "#101010" }, { chatWidth: 900 }), panel: null, reads: [] }

function setup({ saved, list = [panel, paper], off = false, started, now = 100000, themesOnly = false } = {}) {
  mock.timers.reset()
  mock.timers.enable({ apis: ["setTimeout"] })
  const map = new Map()
  if (saved) map.set(key, JSON.stringify(saved))
  if (started) map.set(guard, String(started))
  const storage = { getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, v), removeItem: k => map.delete(k) }
  const heard = {}, sent = [], notes = [], asked = [], invoked = [], applied = [], opened = []
  const inner = { postMessage: (data, origin) => sent.push({ data, origin }) }
  const host = { hidden: true, style: {}, classList: { toggle() {} }, children: [], addEventListener() {},
    replaceChildren(...items) { this.children = items } }
  const slot = { getBoundingClientRect: () => ({ left: 1, top: 2, width: 300, height: 400 }) }
  globalThis.window = { addEventListener: (name, run) => { heard[name] = run } }
  globalThis.document = { addEventListener() {}, activeElement: null, documentElement: {},
    querySelector: q => q === "#modHost" ? host : q === "#modSlot" ? slot : null,
    createElement: () => ({ attributes: {}, contentWindow: [inner], setAttribute(name, value) { this.attributes[name] = value } }) }
  globalThis.getComputedStyle = () => ({ colorScheme: "dark", getPropertyValue: () => " #111111" })
  const t = { list, off, map, sent, notes, asked, invoked, applied, opened, host, heard, inner, renders: 0, clock: now }
  const s = t.s = { connected: true, drawer: false, page: "mods", workbenchTab: "overview",
    c: conversation({ session_id: "live", stored_id: "A", info: { model: "m", cwd: "/p", usage: { context_used: 5, context_max: 10 } } }) }
  const mods = t.mods = createMods(s, {
    rpc: async (method, params) => { asked.push({ method, params }); if (t.fail) throw Error("gone")
      return method === "mods.list" ? { folder: "/Mods", off: t.off, mods: structuredClone(t.list) } : { html: "<p>mine</p>" } },
    invoke: async (name, args) => { invoked.push({ name, args }); return args.html === null ? "" : "omh-mod://localhost/x" },
    looks: { mod: (base, values) => applied.push({ base, values }) },
    modal: (title, html, options) => { t.dialog = title + html; s.modal = options }, close: () => { s.modal = null },
    render: () => { t.renders++ }, notify: text => notes.push(text), openPanel: tab => opened.push(tab),
    themesOnly, storage, basePalette: () => dark, now: () => t.clock,
  })
  t.allow = async id => { mods.act("modsToggle", id); mods.act("modsAllow"); await settle() }
  t.show = async id => { s.page = ""; s.drawer = true; s.workbenchTab = "mod-" + id; mods.sync(); await settle(); await settle() }
  return t
}
test.afterEach(() => { mock.timers.reset(); for (const name of ["window", "document", "getComputedStyle"]) delete globalThis[name] })

test("a mod stays off until the person sees what it does and allows those files", async () => {
  const t = setup()
  await t.mods.load()
  assert.deepEqual([modTabs(t.s), modTheme(t.s), t.applied.at(-1).base], [[], undefined, ""])
  await t.show("meter")
  assert.deepEqual(t.invoked, [], "A tab name alone opens nothing")
  t.s.page = "mods"
  t.mods.act("modsAllow")
  assert.equal(t.map.has(key), false, "Nothing is allowed without the open dialog")
  t.mods.act("modsToggle", "meter")
  assert.match(t.dialog, /Meter.*context use and token counts.*cannot read your messages/s)
  assert.doesNotMatch(t.dialog, /task list/)
  // The files change while the dialog is open. The yes covers only what was shown.
  t.list = [{ ...panel, digest: digest(9) }, paper]
  await t.mods.load()
  t.mods.act("modsAllow")
  assert.deepEqual(modTabs(t.s), [])
  await t.mods.load()
  assert.deepEqual(readMods({ getItem: k => t.map.get(k) }).allowed, [])
  assert.match(modsPage(t.s), /Its files changed, so it was turned off/)
  await t.allow("meter")
  assert.deepEqual(modTabs(t.s), [["mod-meter", "Meter"]])
  assert.doesNotMatch(modsPage(t.s), /<b>|files changed/)
})

test("changed files turn a mod off for good and close its panel", async () => {
  const t = setup({ saved: { allowed: [{ id: "meter", digest: digest(1) }, { id: "paper", digest: digest(2) }] } })
  await t.mods.load()
  await t.show("meter")
  assert.equal(t.host.children.length, 1)
  t.list = [{ ...panel, digest: digest(3) }, paper]
  await t.mods.load()
  t.mods.sync()
  assert.deepEqual([t.host.children, t.host.hidden, t.notes.length], [[], true, 1])
  t.list = [panel, paper]
  await t.mods.load()
  assert.deepEqual(modTabs(t.s), [], "The old files need a new yes too")
  assert.equal(modTheme(t.s).id, "paper")
  t.fail = true
  await t.mods.load()
  assert.match(t.s.mods.error, /could not be read/)
  assert.equal(modTheme(t.s).id, "paper")
})

test("a panel runs without an origin and hears only the data it may read", async () => {
  const t = setup({ saved: { allowed: [{ id: "meter", digest: digest(1) }] } })
  await t.mods.load()
  await t.show("meter")
  const [frame] = t.host.children
  assert.deepEqual(frame.attributes, { sandbox: "allow-scripts", referrerpolicy: "no-referrer" })
  assert.deepEqual(t.asked.at(-1), { method: "mods.panel", params: { id: "meter", digest: digest(1) } })
  assert.deepEqual([t.host.hidden, t.host.style.left, t.host.style.height], [false, "1px", "400px"])
  mock.timers.tick(1000)
  assert.equal(t.sent.length, 0, "Nothing is sent before the panel asks")
  const requests = t.asked.length, calls = t.invoked.length
  const ready = { omh: 1, type: "ready" }
  t.heard.message({ source: frame.contentWindow, data: ready })
  t.heard.message({ source: null, data: ready })
  for (const data of [null, "ready", { type: "ready" }, { omh: 1, type: "send", text: "hi" }, { omh: 1, type: "approve" }])
    t.heard.message({ source: t.inner, data })
  mock.timers.tick(1000)
  assert.equal(t.sent.length, 0)
  t.heard.message({ source: t.inner, data: ready })
  mock.timers.tick(1000)
  assert.equal(t.sent.length, 1)
  assert.deepEqual(Object.keys(t.sent[0].data.data), ["theme", "usage"])
  assert.deepEqual(t.sent[0].data.data.usage, { contextUsed: 5, contextMax: 10, inputTokens: null, outputTokens: null })
  t.mods.sync()
  mock.timers.tick(1000)
  assert.equal(t.sent.length, 1, "The same data is not sent twice")
  t.s.c.info.usage.context_used = 6
  for (let i = 0; i < 20; i++) t.mods.sync()
  mock.timers.tick(1000)
  assert.equal(t.sent.length, 2)
  assert.deepEqual([t.asked.length, t.invoked.length, t.s.modal], [requests, calls, undefined], "A panel cannot make the app do anything")
  t.mods.sync()
  assert.equal(t.host.children[0], frame, "Drawing the page again keeps the same frame")
  t.s.workbenchTab = "files"
  t.mods.sync()
  assert.deepEqual([t.host.children, t.invoked.at(-1).args], [[], { html: null }])
})

test("panel data never carries messages, drafts, keys or unlisted fields", () => {
  const c = conversation({ session_id: "live", info: { model: "m", title: "T", cwd: "/p", api_key: "k", usage: {} } })
  c.messages = [{ role: "user", text: "private words" }]
  c.draft = "half typed"
  c.tasks.todos = [{ id: "1", content: "Ship", status: "pending", note: "hidden" }]
  const all = panelData({ c }, ["conversation", "usage", "tasks"], { dark: true })
  assert.deepEqual(Object.keys(all.conversation), ["title", "folder", "model", "provider", "effort", "running"])
  assert.deepEqual(all.tasks, [{ text: "Ship", status: "pending" }])
  assert.doesNotMatch(JSON.stringify(all), /private|half|hidden|"k"/)
  assert.deepEqual(panelData({ c }, [], { dark: true }), { theme: { dark: true } })
})

test("there are three ways to start without mods", async () => {
  const saved = { allowed: [{ id: "meter", digest: digest(1) }, { id: "paper", digest: digest(2) }] }
  let t = setup({ saved, off: true })
  await t.mods.load()
  assert.deepEqual([t.applied.at(-1).base, modTabs(t.s)], ["", []])
  assert.match(modsPage(t.s), /file named “off”/)

  t = setup({ saved })
  await t.mods.load()
  assert.equal(t.applied.at(-1).base, "dark")
  t.mods.act("modsPause")
  assert.deepEqual([t.applied.at(-1).base, modTabs(t.s), JSON.parse(t.map.get(key)).paused], ["", [], true])
  t.mods.act("modsPause")
  assert.equal(t.applied.at(-1).base, "dark")

  // The last start put the mark down and never took it away.
  t = setup({ saved, started: 50000 })
  await t.mods.load()
  assert.deepEqual([t.applied.at(-1).base, modTabs(t.s), t.notes.length], ["", [], 1])
  assert.match(modsPage(t.s), /did not finish starting/)
  t.mods.act("modsPause")
  assert.equal(t.applied.at(-1).base, "dark")
  assert.equal(t.map.has(guard), true)
  mock.timers.tick(5000)
  assert.equal(t.map.has(guard), false, "A healthy start takes the mark away")
  t = setup({ saved, started: 98000 })
  await t.mods.load()
  assert.equal(t.applied.at(-1).base, "dark", "A second window beside a fresh one is not a failed start")
})

test("a theme only sets known tokens and must stay readable", async () => {
  assert.deepEqual(themeTokens(theme({ bg: "#101010", pink: "#ff88aa", brand: "#803050" }, { chatWidth: 900 })),
    { "--bg": "#101010", "--pink": "#ff88aa", "--brand": "#803050", "--wordmark": "#ff88aa", "--chat-width": "900px" })
  assert.equal(themeProblem(theme(), dark), "")
  assert.match(themeProblem(theme({ ink: "#111111" }), dark), /“ink” is too close to “bg”/)
  assert.match(themeProblem(theme({ raise: "#eeeeee" }), dark), /“raise”/)
  assert.match(themeProblem(theme({ brand: "#ffff00" }), dark), /brand/)
  const t = setup({ list: [{ ...paper, theme: theme({ ink: "#000000" }) }], saved: { allowed: [{ id: "paper", digest: digest(2) }] } })
  await t.mods.load()
  assert.equal(t.applied.at(-1).base, "")
  assert.doesNotMatch(modsPage(t.s), /modsToggle/)
})

test("the theme turned on last wins, and a separate panel window takes the theme only", async () => {
  const second = { ...paper, id: "night", name: "Night", digest: digest(4) }
  const t = setup({ list: [panel, paper, second], themesOnly: true })
  await t.mods.load()
  for (const id of ["night", "paper", "meter"]) await t.allow(id)
  assert.equal(modTheme(t.s).id, "paper")
  assert.deepEqual(modTabs(t.s), [])
  await t.show("meter")
  assert.equal(t.host.children.length, 0)
})

test("a mod's colors lie over the chosen theme and leave it unchanged", () => {
  const values = {}, root = { dataset: {}, style: { setProperty: (k, v) => { values[k] = v }, removeProperty: k => { delete values[k] } } }
  const map = new Map([["omh.desktop.appearance.v1", JSON.stringify({ theme: "rose" })]])
  const looks = createAppearance({ root, system: { matches: false, addEventListener() {} }, mac: false, invoke() {}, notify() {},
    redraw() {}, storage: { getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, v) } })
  looks.mod("light", { "--bg": "#fbf6ec", "--chat-width": "900px" })
  assert.deepEqual([root.dataset.palette, values["--bg"]], ["light", "#fbf6ec"])
  looks.mod("dark", { "--ink": "#ffffff" })
  assert.deepEqual([root.dataset.palette, values["--bg"], values["--chat-width"], values["--ink"]], ["dark", undefined, undefined, "#ffffff"])
  looks.mod("")
  assert.deepEqual([root.dataset.palette, values["--ink"], looks.state.theme], ["rose", undefined, "rose"])
})

test("the workbench offers an allowed panel, and its name stays text", async () => {
  const t = setup({ list: [{ ...panel, panel: { title: "<i>x</i>" } }], saved: { allowed: [{ id: "meter", digest: digest(1) }] } })
  await t.mods.load()
  Object.assign(t.s, { page: "", drawer: true, workbenchTab: "mod-meter", workbench: {} })
  const html = overview(t.s)
  assert.match(html, /wbTab:mod-meter.*&lt;i&gt;x/s)
  assert.match(html, /id="modSlot"/)
  t.s.mods.allowed = []
  assert.doesNotMatch(overview(t.s), /modSlot/)
})

test("the window's own script rule stays closed to mods", () => {
  const page = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8")
  const { csp } = JSON.parse(readFileSync(new URL("../src-tauri/tauri.conf.json", import.meta.url), "utf8")).app.security
  assert.match(csp, /script-src 'self';/)
  assert.match(csp, /frame-src http:\/\/127\.0\.0\.1:\* omh-mod: http:\/\/omh-mod\.localhost;/)
  assert.match(page, /<div id="app"><\/div>.*<div id="modHost" class="modHost" hidden><\/div>/)
})
