import assert from "node:assert/strict"
import test from "node:test"
import { setImmediate as settle } from "node:timers/promises"

const handlers = {}, held = []
const addEventListener = (name, fn) => { handlers[name] = fn }
globalThis.HTMLElement = class { closest() { return null } matches() { return false } }
globalThis.HTMLInputElement = class extends HTMLElement {}
globalThis.HTMLTextAreaElement = class extends HTMLElement {}
const app = { addEventListener, innerHTML: "" }
let holding = ""
const replies = {
  environment: { profile: "default", profiles: [{ name: "default", configured: true, omh: true }], hermes: true },
  connect: { model: "local", provider: "local" },
  "session.list": { sessions: [{ id: "A", title: "Alpha", resumable: true }, { id: "B", title: "Beta", resumable: true }] },
  "session.resume": ({ session_id }) => ({ session_id: "live-" + session_id, stored_id: session_id, history: [1, 2, 3].flatMap(n => [{ role: "user", text: "Question " + n, row_id: n * 10 }, { role: "assistant", text: "Answer " + n, row_id: n * 10 + 1 }]) }),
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
  value: { getItem: key => key.startsWith("omh.desktop.displayName") ? "" : key.startsWith("omh.desktop.reasoning") ? "on" : null, setItem() {}, removeItem() {} } })
globalThis.window = { addEventListener, __TAURI__: { event: { listen: addEventListener }, core } }
globalThis.innerHeight = 900
globalThis.document = {
  addEventListener, documentElement: { addEventListener }, activeElement: null, hasFocus: () => true,
  createElement: () => ({ setAttribute() {}, remove() {} }), body: { append() {} },
  getElementById: () => null, querySelectorAll: () => [], querySelector: key => key === "#app" ? app : key === "#rewindPrompt" && app.innerHTML.includes('id="rewindPrompt"') ? { value: "Edited question", focus() {} } : undefined,
}
globalThis.matchMedia = () => ({ matches: true, addEventListener })
globalThis.cancelAnimationFrame = () => {}
const click = async action => { handlers.click({ target: { closest: () => ({ dataset: { action } }) } }); await settle() }
const emit = (session, event, params = {}) =>
  handlers["omh-message"]({ payload: { event, params: { session_id: "live-" + session, ...params } } })

// Hermes can start the new turn before it answers the rewind, while the old rows are still in the list.
test("live thinking stays above the answer after a rewind", async () => {
  await import("../ui/desktop.js")
  await settle()
  await click("session:0")
  await click("rewindTurn:0")
  assert.match(app.innerHTML, /id="rewindPrompt"/)
  holding = "prompt.submit"
  await click("confirmRewind")
  emit("A", "message.start", { turn_id: "t" })
  emit("A", "reasoning.delta", { text: "Weighing it up" })
  reply(held.shift())
  await settle()
  assert.doesNotMatch(app.innerHTML, /Question 2/)
  emit("A", "message.delta", { turn_id: "t", text: "Fresh answer" })
  await click("collapse")
  const at = text => { const i = app.innerHTML.lastIndexOf(text); assert.notEqual(i, -1, text); return i }
  assert.ok(at("Edited question") < at("Weighing it up"))
  assert.ok(at("Weighing it up") < at("Fresh answer"), "Thinking is drawn before the answer it led to")
})

test("only positions past the end are lowered", async () => {
  const { followCut } = await import("../ui/replyTiming.js")
  const cut = values => { const c = { messages: [1, 2], ...values }; followCut(c); return [c.turnStart, c.reasoningAt] }
  assert.deepEqual(cut({ turnStart: 6, reasoningAt: 7 }), [2, 2])
  assert.deepEqual(cut({ turnStart: 0, reasoningAt: 1 }), [0, 1])
  assert.deepEqual(cut({}), [undefined, undefined])
})
