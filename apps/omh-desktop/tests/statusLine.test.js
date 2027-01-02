import assert from "node:assert/strict"
import test, { mock } from "node:test"
import { setImmediate as settle } from "node:timers/promises"
import { createStatusLine, readStatusLine, statusRow, statusSettings, statusText } from "../ui/statusLine.js"
import { body } from "../ui/views.js"
import { conversation } from "../ui/state.js"

const key = "omh.desktop.statusLine.v1"
const device = value => {
  const map = new Map(value === undefined ? [] : [[key, typeof value === "string" ? value : JSON.stringify(value)]])
  return { map, getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, v) }
}

function setup(saved, { hidden = false } = {}) {
  mock.timers.enable({ apis: ["setTimeout"] })
  const calls = [], saves = [], waiting = [], notes = [], row = { innerHTML: "" }, field = { value: "", focus() {} }
  let clock = 0, renders = 0, dialog
  const s = { connected: true, epoch: 1, page: "", c: conversation({ session_id: "live", stored_id: "A",
    info: { model: "m", usage: { context_used: 1 } } }) }
  globalThis.document = { hidden, querySelector: q => q === "#statusLine" ? row : q === "#statusCommand" ? field : null }
  const storage = device(saved)
  const line = createStatusLine(s, {
    rpc: (method, params) => {
      if (method === "statusline.save") {
        saves.push(params.command)
        return params.command === "refused" ? Promise.reject(Error("Disk full")) : Promise.resolve({ digest: params.command && "digest of " + params.command })
      }
      calls.push({ method, params }); return new Promise((resolve, reject) => waiting.push({ resolve, reject }))
    },
    modal: (title, html, options) => { dialog = { title, html }; s.modal = options },
    close: () => { s.modal = null }, render: () => { renders++; line.sync() }, notify: text => notes.push(text), storage, now: () => clock,
  })
  const pass = ms => { clock += ms; mock.timers.tick(ms) }
  const answer = async value => {
    const next = waiting.shift()
    if (value instanceof Error) next.reject(value)
    else next.resolve(value)
    await settle()
  }
  return { s, line, calls, saves, notes, row, field, storage, pass, answer, renders: () => renders, dialog: () => dialog }
}
test.afterEach(() => { mock.timers.reset(); delete globalThis.document })

test("it is off until the person saves a command, and damaged settings stay off", () => {
  for (const saved of [undefined, "{", "null", { on: true }, { on: true, command: "  " }, { on: "yes", command: "x" },
    { on: true, command: "no digest" }, { on: true, digest: "d", command: ["x"] }, { on: true, command: "x".repeat(2001) }])
    assert.equal(readStatusLine(device(saved)).on, false, JSON.stringify(saved))
  assert.deepEqual(readStatusLine(device({ on: true, command: " mine ", digest: "d" })), { on: true, command: "mine", digest: "d" })
  const t = setup()
  t.line.sync()
  t.pass(5000)
  assert.equal(t.calls.length, 0)
  assert.equal(statusRow(t.s), "")
  assert.doesNotMatch(body({ ...t.s, sessions: [], open: [] }), /statusLine/)
})

test("only the Settings dialog can set the command, and the adapter keeps it", async () => {
  const t = setup()
  t.line.act("statusLine")
  t.field.value = "sneaky"
  await t.line.act("statusLineSave")
  assert.equal(t.storage.map.size + t.saves.length, 0, "No page and no dialog means no change")
  t.s.page = "general"
  t.line.act("statusLine")
  assert.match(t.dialog().html, /runs this command on your computer, with your account/)
  t.field.value = "refused"
  await t.line.act("statusLineSave")
  assert.deepEqual([t.storage.map.size, t.notes, !!t.s.modal], [0, ["Disk full"], true], "What was typed stays open")
  t.field.value = "  ~/line.sh "
  await t.line.act("statusLineSave")
  const kept = { command: "~/line.sh", digest: "digest of ~/line.sh" }
  assert.deepEqual(JSON.parse(t.storage.map.get(key)), { ...kept, on: true })
  t.line.act("statusLine")
  assert.deepEqual(JSON.parse(t.storage.map.get(key)), { ...kept, on: false })
  assert.deepEqual(t.saves, ["refused", "~/line.sh"], "The switch does not touch the command")
  assert.match(statusSettings({ ...t.s, statusLine: { command: '<img src=x>"', on: false } }), /&lt;img src=x&gt;&quot;/)
  t.line.act("statusLineEdit")
  await t.line.act("statusLineRemove")
  assert.deepEqual(JSON.parse(t.storage.map.get(key)), { command: "", digest: "", on: false })
  assert.equal(t.saves.at(-1), "")
})

test("a change runs the command once after it settles, and only the row is painted", async () => {
  const t = setup({ on: true, command: "mine", digest: "d" })
  for (let i = 0; i < 5; i++) { t.s.c.info.usage = { context_used: i }; t.line.sync(); t.pass(50) }
  assert.equal(t.calls.length, 0)
  t.pass(100)
  assert.deepEqual(t.calls, [{ method: "statusline.run", params: { digest: "d", session_id: "live" } }])
  // More changes while it runs wait for it, then become one more run.
  for (let i = 10; i < 15; i++) { t.s.c.info.usage = { context_used: i }; t.line.sync(); t.pass(400) }
  assert.equal(t.calls.length, 1)
  await t.answer({ lines: ["<b>main</b>", "two", "three", "four"], error: "" })
  assert.match(t.row.innerHTML, /&lt;b&gt;main&lt;\/b&gt;.*two.*three/)
  assert.doesNotMatch(t.row.innerHTML, /four/)
  assert.equal(t.renders(), 0, "An answer never repaints the page")
  t.pass(999)
  assert.equal(t.calls.length, 1)
  t.pass(1)
  assert.equal(t.calls.length, 2)
  await t.answer({ lines: ["new"], error: "" })
  t.line.sync()
  t.pass(60000)
  assert.equal(t.calls.length, 2, "Nothing changed, so nothing runs")
  assert.match(statusRow(t.s), /new/, "A full render keeps the line")
})

test("nothing runs when the line has no conversation to describe", () => {
  const t = setup({ on: true, command: "mine", digest: "d" })
  for (const change of [{ page: "shop" }, { connected: false }, { offline: true }, { restoring: true },
    { c: conversation() }, { c: conversation({ session_id: "x", readOnly: true }) }]) {
    const before = { ...t.s }
    Object.assign(t.s, change)
    t.line.sync()
    t.pass(5000)
    Object.assign(t.s, { page: "", connected: true, offline: false, restoring: false, c: before.c })
    assert.equal(t.calls.length, 0, JSON.stringify(Object.keys(change)))
  }
  globalThis.document.hidden = true
  t.line.sync()
  t.pass(5000)
  assert.equal(t.calls.length, 0)
})

test("an answer belongs to the conversation that asked, and an old command's answer is not shown", async () => {
  const t = setup({ on: true, command: "mine", digest: "d" })
  const first = t.s.c
  t.line.sync()
  t.pass(300)
  t.s.c = conversation({ session_id: "other", info: {} })
  await t.answer({ lines: ["first chat"], error: "" })
  assert.doesNotMatch(statusRow(t.s), /first chat/)
  assert.match(statusRow({ ...t.s, c: first }), /first chat/)
  t.pass(1000)
  await t.answer({ lines: ["a", "b", "c"], error: "" })
  assert.equal(statusRow({ ...t.s, c: conversation({ session_id: "third" }) }).match(/slRow/g).length, 3,
    "A chat without a result yet keeps the height, so the draft does not move")
  assert.doesNotMatch(statusRow({ ...t.s, c: first, statusLine: { on: true, command: "another" } }), /first chat/)
})

test("a failing command says why and is tried less often", async () => {
  const t = setup({ on: true, command: "mine", digest: "d" })
  const gaps = []
  for (let i = 0; i < 9; i++) {
    t.s.c.info.usage = { context_used: i }
    t.line.sync()
    let waited = 0
    while (t.calls.length === i) { t.pass(100); waited += 100 }
    gaps.push(waited)
    await t.answer(i ? { lines: ["x"], error: "The command ended with code 7. <i>" } : Error("No reply"))
  }
  assert.match(t.row.innerHTML, /slError">Status line: The command ended with code 7\. &lt;i&gt;/)
  assert.deepEqual(gaps, [300, 1000, 2000, 4000, 8000, 16000, 32000, 60000, 60000])
})

test("a corrected command runs at once, in this window and in the others", async () => {
  const heard = {}
  globalThis.window = { addEventListener: (name, fn) => { heard[name] = fn } }
  const t = setup({ on: true, command: "broken", digest: "d" })
  delete globalThis.window
  const fail = async () => {
    for (let i = 0; i < 8; i++) {
      t.s.c.info.usage = { context_used: i + t.calls.length }
      t.line.sync()
      t.pass(60000)
      await t.answer({ lines: [], error: "The command ended with code 1." })
    }
    t.s.c.info.usage = { context_used: -1 }
    t.line.sync()
  }
  await fail()
  const before = t.calls.length
  t.s.page = "general"
  t.line.act("statusLineEdit")
  t.field.value = "fixed"
  await t.line.act("statusLineSave")
  t.line.sync()
  t.pass(300)
  assert.equal(t.calls.length, before + 1, "The wait belonged to the old command")
  await t.answer({ lines: ["ok"], error: "" })
  await fail()
  const then = t.calls.length
  t.storage.setItem(key, JSON.stringify({ on: true, command: "fixed elsewhere", digest: "d2" }))
  heard.storage({ key })
  t.pass(300)
  assert.equal(t.calls.length, then + 1)
})

test("output becomes escaped text with theme colors only", () => {
  assert.equal(statusText("a<script>&"), "a&lt;script&gt;&amp;")
  assert.equal(statusText("\x1b[1;31mred\x1b[0m plain"), '<span class="sl-red slBold">red</span> plain')
  assert.equal(statusText("\x1b[38;5;196mr\x1b[39m\x1b[38;2;20;180;90mg\x1b[m."), '<span class="sl-red">r</span><span class="sl-green">g</span>.')
  assert.equal(statusText("\x1b[48;5;196mno background\x1b[38;2;1mbad"), "no backgroundbad")
  assert.equal(statusText("\x1b]8;;https://x.test\x07link\x1b]8;;\x07"), "link")
  assert.equal(statusText("\x1b[2J\x1b[10;10Hhome\x1bcx\x07\x9b31m"), "homex31m")
  assert.equal(statusText("a\u202eb\u2066c"), "abc")
  assert.equal(statusText("cut \x1b[3"), "cut 3")
})
