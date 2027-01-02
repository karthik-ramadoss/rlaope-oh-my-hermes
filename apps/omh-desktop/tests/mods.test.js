import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test, { mock } from "node:test"
import { setImmediate as settle } from "node:timers/promises"
import { createAppearance } from "../ui/appearance.js"
import { createMods, modInUse, modsPage, modTabs, modTheme, panelData, readMods, themeProblem, themeTokens } from "../ui/mods.js"
import { overview } from "../ui/overviewCard.js"
import { conversation } from "../ui/state.js"

const key = "omh.desktop.mods.v1", guard = "omh.desktop.mods.starts", look = "omh.desktop.mods.look"
const digest = n => String(n).repeat(64)
const dark = { bg: "#0d0e11", side: "#131418", tile: "#191b20", pop: "#1b1d23", raise: "#23252c", line: "#2b2d36",
  ink: "#f3f4f6", body: "#d6d9e0", dim: "#a4a8b3", faint: "#969aa7", pink: "#ed8cca", violet: "#c9a3ff", cyan: "#76d6ec",
  green: "#76deb2", amber: "#ebba7b", red: "#eb8e97" }
const theme = (colors = {}, layout = {}) => ({ base: "dark", colors, layout })
const panel = { id: "meter", name: "Meter <b>", version: "1", description: "", digest: digest(1), theme: null,
  panel: { title: "Meter" }, reads: ["usage"] }
const paper = { id: "paper", name: "Paper", digest: digest(2), theme: theme({ bg: "#101010" }, { chatWidth: 900 }), panel: null, reads: [] }

function setup({ saved, list = [panel, paper], off = false, started, device, now = 100000, themesOnly = false, first = true } = {}) {
  mock.timers.reset()
  mock.timers.enable({ apis: ["setTimeout"] })
  const map = device || new Map()
  if (saved) map.set(key, JSON.stringify(saved))
  if (started) map.set(guard, String(started))
  const storage = { getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, v), removeItem: k => map.delete(k) }
  const heard = {}, sent = [], notes = [], asked = [], invoked = [], applied = [], opened = []
  const inner = { postMessage: (data, origin) => sent.push({ data, origin }) }
  const host = { hidden: true, style: {}, classList: { toggle() {} }, children: [], addEventListener() {},
    replaceChildren(...items) { this.children = items } }
  const slot = { getBoundingClientRect: () => ({ left: 1, top: 2, width: 300, height: 400 }) }
  globalThis.window = { addEventListener: (name, run) => { heard[name] = run } }
  const typed = {}, listened = []
  globalThis.document = { addEventListener: (name, run) => { typed[name] = run; listened.push(name) }, activeElement: null, documentElement: {},
    querySelector: q => q === "#modHost" ? host : q === "#modSlot" ? slot : null,
    createElement: () => ({ attributes: {}, blur() { document.activeElement = null }, contentWindow: [inner], setAttribute(name, value) { this.attributes[name] = value } }) }
  globalThis.getComputedStyle = () => ({ colorScheme: "dark", getPropertyValue: () => " #111111" })
  const t = { list, off, map, sent, notes, asked, invoked, applied, opened, host, heard, inner, typed, listened, renders: 0, clock: now }
  const s = t.s = { connected: true, drawer: false, page: "mods", workbenchTab: "overview",
    c: conversation({ session_id: "live", stored_id: "A", info: { model: "m", cwd: "/p", usage: { context_used: 5, context_max: 10 } } }) }
  const mods = t.mods = createMods(s, {
    rpc: async (method, params) => { asked.push({ method, params }); if (t.fail) throw Error("gone")
      return method === "mods.list" ? { folder: "/Mods", off: t.off, mods: structuredClone(t.list) } : { html: "<p>mine</p>" } },
    invoke: async (name, args) => { invoked.push({ name, args }); return args.html === null ? "" : "omh-mod://localhost/x" },
    looks: { mod: (base, values) => applied.push({ base, values }) }, first,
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
  assert.match(t.dialog, /Meter.*context use and token counts.*runs the mod’s own code.*no messages, files or commands.*could still send out what it reads.*only mods you trust/s)
  assert.doesNotMatch(t.dialog, /without network|no network/)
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
  assert.deepEqual(modTabs(t.s), [["mod-meter", "Mod · Meter"]])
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

  // One start that ended early can be a person who quit at once.
  t = setup({ saved })
  await t.mods.start()
  const device = t.map
  assert.equal(device.get(guard), "1")
  t = setup({ device })
  await t.mods.start()
  assert.equal(t.applied.at(-1).base, "dark")
  t = setup({ device })
  await t.mods.start()
  assert.deepEqual([t.applied.at(-1)?.base, modTabs(t.s), t.notes.length], ["", [], 1])
  assert.match(modsPage(t.s), /did not finish starting with your mods twice in a row/)
  // It stays so, and is said once.
  t = setup({ device })
  await t.mods.start()
  assert.deepEqual([t.s.mods.stopped, t.notes.length], [true, 0])
  t.mods.act("modsPause")
  assert.deepEqual([t.applied.at(-1).base, t.map.has(guard)], ["dark", true], "This start is counted from here")
  mock.timers.tick(5000)
  assert.equal(t.map.has(guard), false, "A start that settles takes the count away")
})

test("resuming holds for a person who uses only a panel", async () => {
  const device = setup({ saved: { allowed: [{ id: "meter", digest: digest(1) }] }, started: 2 }).map
  let t = setup({ device })
  await t.mods.start()
  assert.equal(t.s.mods.stopped, true)
  t.mods.act("modsPause")
  for (let i = 0; i < 3; i++) {
    t = setup({ device })
    await t.mods.start()
    assert.deepEqual([t.s.mods.stopped, modTabs(t.s).length, t.notes.length], [false, 1, 0])
  }
})

test("a quit takes the count away, and another window neither counts nor pauses this one", async () => {
  const saved = { allowed: [{ id: "paper", digest: digest(2) }] }
  let t = setup({ saved })
  await t.mods.start()
  const device = t.map
  const other = setup({ device, first: false })
  await other.mods.start()
  assert.equal(device.get(guard), "1", "Only the app's first window is a start")
  other.heard.pagehide()
  assert.equal(device.get(guard), "1")
  t.mods.leaving()
  assert.equal(device.has(guard), false)

  t = setup({ device })
  await t.mods.start()
  device.set(guard, "2")
  for (const name of [guard, key]) t.heard.storage({ key: name })
  await settle()
  assert.deepEqual([t.s.mods.stopped, modTheme(t.s).id], [false, "paper"], "A window that runs well stays as it is")
  // Resuming in one window resumes the others.
  t = setup({ device, first: false })
  await t.mods.start()
  assert.equal(t.s.mods.stopped, true)
  device.delete(guard)
  t.heard.storage({ key: guard })
  assert.deepEqual([t.s.mods.stopped, t.applied.at(-1).base], [false, "dark"])
})

test("no mod in use means no work at start", async () => {
  const t = setup()
  await t.mods.start()
  assert.deepEqual([t.asked, t.listened, t.applied, t.map.size], [[], [], [], 0])
  await t.mods.load()
  await t.allow("meter")
  assert.deepEqual(t.listened, [])
  await t.show("meter")
  assert.deepEqual(t.listened.sort(), ["focusin", "keydown"])
})

test("the last colors can be paused when the folder cannot be read", async () => {
  const device = setup({ saved: { allowed: [{ id: "paper", digest: digest(2) }] } }).map
  let t = setup({ device })
  await t.mods.start()
  t = setup({ device })
  t.fail = true
  await t.mods.start()
  assert.equal(t.applied.at(-1).base, "dark")
  assert.match(modsPage(t.s), /could not be read[\s\S]*Pause all mods/)
  t.mods.act("modsPause")
  assert.equal(t.applied.at(-1).base, "")
})

test("a start wears the last colors at once, and only for files still allowed", async () => {
  const saved = { allowed: [{ id: "paper", digest: digest(2) }] }
  const device = setup({ saved }).map
  let t = setup({ device })
  await t.mods.start()
  t.mods.leaving()
  const worn = t.applied.at(-1)
  t = setup({ device })
  assert.deepEqual([t.applied, t.asked], [[worn], []])
  for (const change of [{ digest: digest(8) }, { base: "x" }, { tokens: { "--bg": "url(x)" } }, { tokens: { "--wall-photo": "#000000" } }]) {
    device.set(look, JSON.stringify({ id: "paper", digest: digest(2), base: "dark", tokens: {}, ...change }))
    assert.deepEqual(setup({ device }).applied, [], JSON.stringify(change))
  }
})

test("a width alone keeps the chosen theme", async () => {
  const wide = { ...paper, id: "wide", name: "Wide", theme: { base: "", colors: {}, layout: { chatWidth: 1000 } } }
  const t = setup({ list: [wide] })
  await t.mods.load()
  await t.allow("wide")
  assert.match(t.dialog, /<li>Make the chat 1000 pixels wide<\/li><\/ul>/)
  assert.deepEqual(t.applied.at(-1), { base: "", values: { "--chat-width": "1000px" } })
  assert.equal(modInUse(t.s), "")
  const light = setup({ list: [{ ...paper, theme: { base: "light", colors: {}, layout: {} } }] })
  await light.mods.load()
  light.mods.act("modsToggle", "paper")
  assert.match(light.dialog, /Switch the app to the light palette/)
})

test("a mod turned on in one window reaches another that had not seen it", async () => {
  const t = setup({ list: [panel], saved: { allowed: [{ id: "meter", digest: digest(1) }] } })
  await t.mods.start()
  t.list = [panel, paper]
  t.map.set(key, JSON.stringify({ allowed: [{ id: "meter", digest: digest(1) }, { id: "paper", digest: digest(2) }] }))
  t.heard.storage({ key })
  await settle()
  assert.equal(modTheme(t.s)?.id, "paper")
})

test("a panel gets the keyboard only from the pointer or a Tab that led there", async () => {
  const t = setup({ saved: { allowed: [{ id: "meter", digest: digest(1) }] } })
  await t.mods.start()
  await t.show("meter")
  const [frame] = t.host.children
  const box = { isConnected: true, focus() { document.activeElement = box } }
  const grab = () => { document.activeElement = frame; t.heard.blur(); mock.timers.tick(0); return document.activeElement }
  assert.equal(grab(), null, "With nothing focused before, the frame still lets go")
  t.typed.focusin({ target: box })
  assert.equal(grab(), box)
  t.typed.keydown({ key: "Tab", defaultPrevented: true })
  assert.equal(grab(), box, "The composer used this Tab")
  t.typed.keydown({ key: "Tab" })
  t.typed.focusin({ target: box })
  assert.equal(grab(), box, "This Tab went to a control of the app")
  t.typed.keydown({ key: "Tab" })
  assert.equal(grab(), frame)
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
  looks.mod("", { "--chat-width": "1000px" })
  assert.deepEqual([root.dataset.palette, values["--chat-width"]], ["rose", "1000px"])
  looks.mod("")
  assert.equal(values["--chat-width"], undefined)
})

test("the workbench offers an allowed panel, and its name stays text", async () => {
  const t = setup({ list: [{ ...panel, panel: { title: "<i>x</i>" } }], saved: { allowed: [{ id: "meter", digest: digest(1) }] } })
  await t.mods.load()
  Object.assign(t.s, { page: "", drawer: true, workbenchTab: "mod-meter", workbench: {} })
  const html = overview(t.s)
  assert.match(html, /wbTab:mod-meter.*&lt;i&gt;x/s)
  assert.match(html, /wbTab:mod-meter"[^>]*>Mod · /)
  assert.match(html, /class="modHead row">.*From the mod “Meter &lt;b&gt;”.*id="modSlot"/s, "The app says whose panel it is")
  t.s.mods.allowed = []
  assert.doesNotMatch(overview(t.s), /modSlot/)
  assert.match(overview(t.s), /data-action="wbTab:overview"[^>]*class="wbTab sel"/, "Turning it off leaves a tab chosen")
})

test("the window's own script rule stays closed to mods", () => {
  const page = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8")
  const { csp } = JSON.parse(readFileSync(new URL("../src-tauri/tauri.conf.json", import.meta.url), "utf8")).app.security
  assert.match(csp, /script-src 'self';/)
  assert.match(csp, /frame-src http:\/\/127\.0\.0\.1:\* omh-mod: http:\/\/omh-mod\.localhost;/)
  assert.match(page, /<div id="app"><\/div>.*<div id="modHost" class="modHost" hidden><\/div>/)
})
