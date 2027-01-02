import assert from "node:assert/strict"
import test from "node:test"
import { setImmediate as settle } from "node:timers/promises"

// Counts what each paint replaces. Anything inside a replaced part loses its selection, focus and open state.
test("a sidebar change replaces only the sidebar, and another conversation gets a page of its own", async () => {
  const handlers = {}
  const addEventListener = (name, fn) => { handlers[name] = fn }
  globalThis.HTMLElement = class { closest() { return null } matches() { return false } }
  globalThis.HTMLInputElement = globalThis.HTMLTextAreaElement = class extends HTMLElement {}
  let pages = 0, sidebars = 0, patches = 0, sidebar = null, main = null, html = ""
  const showSidebar = value => {
    sidebar = value.includes('id="conversationSidebar"') ? { html: value, remove() { sidebar = null } } : null
  }
  const app = {
    addEventListener,
    get innerHTML() { return html },
    set innerHTML(value) {
      pages++
      html = value
      const at = value.indexOf('<div id="mainView">')
      showSidebar(at < 0 ? "" : value.slice(0, at))
      main = at < 0 ? null : {
        set innerHTML(next) { patches++; html = next },
        insertAdjacentHTML(where, next) {
          assert.equal(where, "beforebegin")
          assert.equal(sidebar, null, "Two sidebars would share one name")
          sidebars++
          showSidebar(next)
        },
      }
    },
  }
  const sessions = [{ id: "A", title: "Alpha", resumable: true }, { id: "B", title: "Beta", resumable: true }]
  const replies = {
    environment: () => ({ profile: "default", profiles: [{ name: "default", configured: true, omh: true }], hermes: true }),
    connect: () => ({ model: "local", provider: "local" }),
    "session.list": () => ({ sessions }),
    "session.resume": params => ({ session_id: "live-" + params.session_id, stored_id: params.session_id,
      history: [{ role: "user", text: "Question " + params.session_id }] }),
  }
  const core = {
    async invoke(name, { request } = {}) {
      if (name === "send")
        handlers["omh-message"]({ payload: { id: request.id, result: replies[request.method]?.(request.params) || {} } })
      return {}
    },
  }
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { platform: "MacIntel" } })
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: { getItem: key => key.startsWith("omh.desktop.displayName") ? "" : null, setItem() {}, removeItem() {} },
  })
  globalThis.window = { addEventListener, __TAURI__: { event: { listen: addEventListener }, core } }
  globalThis.document = {
    addEventListener, documentElement: { addEventListener }, hasFocus: () => true,
    querySelectorAll: () => [],
    querySelector: key => ({ "#app": app, "#mainView": main, "#conversationSidebar": sidebar })[key],
  }
  globalThis.matchMedia = () => ({ matches: true, addEventListener })
  globalThis.cancelAnimationFrame = () => {}

  await import("../ui/desktop.js")
  await settle()
  const click = async action => {
    handlers.click({ target: { closest: () => ({ dataset: { action } }) } })
    await settle()
    await settle()
  }
  const paints = async run => {
    pages = sidebars = patches = 0
    await run()
    return { pages, sidebars, patched: patches > 0 }
  }
  await click("session:0")
  assert.match(html, /Question A/)

  // The chat's own state in the sidebar, here its menu, must not rebuild the chat.
  assert.deepEqual(await paints(() => click("grouping")), { pages: 0, sidebars: 1, patched: true })
  assert.match(sidebar.html, /groupOptions/)
  await click("grouping")
  assert.deepEqual(await paints(() => click("collapse")), { pages: 0, sidebars: 1, patched: true })
  assert.equal(sidebar, null)
  assert.equal(html.includes("conversationSidebar"), false)

  // With the sidebar hidden nothing else tells the two conversations apart.
  const moved = await paints(() => click("session:1"))
  assert.match(html, /Question B/)
  assert.ok(moved.pages > 0, "The page of the other conversation was reused")
  assert.deepEqual(await paints(() => click("collapse")), { pages: 0, sidebars: 1, patched: true })
  assert.match(sidebar.html, /Beta/)
})
