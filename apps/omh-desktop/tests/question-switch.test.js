import assert from "node:assert/strict"
import test from "node:test"
import { setImmediate as settle } from "node:timers/promises"

const handlers = {}, held = []
const addEventListener = (name, fn) => { handlers[name] = fn }
globalThis.HTMLElement = class { closest() { return null } matches() { return false } }
globalThis.HTMLInputElement = class extends HTMLElement {}
globalThis.HTMLTextAreaElement = class extends HTMLElement {}
const app = { addEventListener, innerHTML: "" }
const preview = { previewHost: { hidden: false }, wbPreviewFrame: { dataset: {}, remove() { delete preview.wbPreviewFrame } } }
let holding = ""
const replies = {
  environment: { profile: "default", profiles: [{ name: "default", configured: true, omh: true }], hermes: true },
  connect: { model: "local", provider: "local" },
  "session.list": { sessions: [{ id: "A", title: "Alpha", resumable: true }, { id: "B", title: "Beta", resumable: true }] },
  "session.resume": ({ session_id }) => ({ session_id: "live-" + session_id, stored_id: session_id, history: [{ role: "user", text: "Earlier" }] }),
}
const reply = ({ id, method, params }) => {
  const result = replies[method] || {}
  handlers["omh-message"]({ payload: { id, result: typeof result === "function" ? result(params) : result } })
}
const core = {
  async invoke(name, { request } = {}) {
    if (name !== "send") return {}
    if (request.method === holding) held.push(request)
    else reply(request)
  },
}
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { platform: "MacIntel" } })
Object.defineProperty(globalThis, "localStorage", { configurable: true,
  value: { getItem: key => key.startsWith("omh.desktop.displayName") ? "" : null, setItem() {}, removeItem() {} } })
globalThis.window = { addEventListener, __TAURI__: { event: { listen: addEventListener }, core } }
globalThis.innerHeight = 900
globalThis.document = {
  addEventListener, documentElement: { addEventListener }, activeElement: null, hasFocus: () => true,
  getElementById: id => preview[id] || null, querySelectorAll: () => [], querySelector: key => key === "#app" ? app : undefined,
}
globalThis.matchMedia = () => ({ matches: true, addEventListener })
globalThis.cancelAnimationFrame = () => {}
const click = async action => { handlers.click({ target: { closest: () => ({ dataset: { action } }) } }); await settle() }
const emit = (session, event, params = {}) =>
  handlers["omh-message"]({ payload: { event, params: { session_id: "live-" + session, ...params } } })

// Painting waits while a word is being composed, so the question on screen can belong to the chat just left.
test("an answer typed during a switch stays with the question on screen", async () => {
  await import("../ui/desktop.js")
  await settle()
  const ask = (session, more) => emit(session, "decision", { request_id: "ask-" + session, kind: "clarify", prompt: "Name for " + session, ...more })
  const choose = { questions: [{ question: "Which one?", choices: [] }] }
  const type = (id, value, key = "ask-A") => {
    const root = { dataset: { key } }
    const field = { id, type: "text", value, dataset: { question: "0" },
      closest: key => key === ".interview" ? id === "answer" ? null : root : key === ".decision" ? root : { querySelector: () => null }, matches: () => false }
    handlers.input({ target: field })
  }
  const shown = () => app.innerHTML.match(/<input id="(?:answer|other-0)"[^>]*value="([^"]*)"/)?.[1]
  await click("session:0")
  await click("session:1")
  for (const [id, more] of [["answer", {}], ["other-0", choose]]) {
    for (const session of ["A", "B"]) ask(session, more)
    await click("session:0")
    assert.equal(shown(), "", id)
    type(id, "first")
    handlers.compositionstart({ target: { id } })
    await click("session:1")
    type(id, "first 한")
    handlers.compositionend({ target: { id } })
    await settle()
    assert.match(app.innerHTML, /data-key="ask-B"/)
    assert.equal(shown(), "", "The chat that opened keeps its own empty answer")
    await click("session:0")
    assert.equal(shown(), "first 한", "The words stay with the question they answer")
    if (id === "answer") {
      type(id, "for a question that is gone", "ask-old")
      await click("session:1")
      await click("session:0")
      assert.equal(shown(), "first 한", "Words for an earlier question do not enter this one")
    }
    for (const session of ["A", "B"]) emit(session, "decision.resolved", { request_id: "ask-" + session })
  }
})

// App windows refuse about:blank, so a frame sent there would keep its page running.
test("stopping Preview takes its page out", async () => {
  await import("../ui/desktop.js")
  assert.ok(preview.wbPreviewFrame)
  await click("prevStop")
  assert.equal(preview.wbPreviewFrame, undefined)
  assert.equal(preview.previewHost.hidden, true)
})
