import assert from "node:assert/strict"
import test from "node:test"
import { patchChildren, patchHtml, windowedSlice, WINDOW_MESSAGE_LIMIT } from "../ui/domPatch.js"
import { transcript } from "../ui/render.js"
import { conversation, observe } from "../ui/state.js"

// Minimal DOM implementation to exercise real in-place node identity, attribute sync,
// <details> open preservation, and <iframe> stability under Node without external deps.
class MiniNode {
  constructor(nodeType, tagName = "") {
    this.nodeType = nodeType
    this.tagName = tagName.toUpperCase()
    this.attrs = new Map()
    this.childNodes = []
    this.parentNode = null
    this.nodeValue = ""
    this.ownerDocument = null
  }
  get firstChild() { return this.childNodes[0] || null }
  get nextSibling() {
    if (!this.parentNode) return null
    const i = this.parentNode.childNodes.indexOf(this)
    return i >= 0 ? this.parentNode.childNodes[i + 1] || null : null
  }
  get id() { return this.attrs.get("id") || "" }
  get className() { return this.attrs.get("class") || "" }
  get attributes() {
    return [...this.attrs.entries()].map(([name, value]) => ({ name, value }))
  }
  getAttribute(name) { return this.attrs.has(name) ? this.attrs.get(name) : null }
  hasAttribute(name) { return this.attrs.has(name) }
  setAttribute(name, value) { this.attrs.set(name, String(value)) }
  removeAttribute(name) { this.attrs.delete(name) }
  appendChild(child) { return this.insertBefore(child, null) }
  insertBefore(child, ref) {
    if (child.parentNode) child.remove()
    child.parentNode = this
    if (!ref) this.childNodes.push(child)
    else {
      const idx = this.childNodes.indexOf(ref)
      if (idx < 0) this.childNodes.push(child)
      else this.childNodes.splice(idx, 0, child)
    }
    return child
  }
  remove() {
    if (!this.parentNode) return
    const idx = this.parentNode.childNodes.indexOf(this)
    if (idx >= 0) this.parentNode.childNodes.splice(idx, 1)
    this.parentNode = null
  }
  replaceWith(next) {
    if (!this.parentNode) return
    this.parentNode.insertBefore(next, this)
    this.remove()
  }
  cloneNode(deep = false) {
    const copy = new MiniNode(this.nodeType, this.tagName)
    copy.nodeValue = this.nodeValue
    copy.ownerDocument = this.ownerDocument
    for (const [k, v] of this.attrs) copy.attrs.set(k, v)
    if (deep) for (const c of this.childNodes) copy.appendChild(c.cloneNode(true))
    return copy
  }
}

function el(tag, attrs = {}, children = []) {
  const n = new MiniNode(1, tag)
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v)
  for (const c of children) n.appendChild(typeof c === "string" ? Object.assign(new MiniNode(3), { nodeValue: c }) : c)
  return n
}

test("patchChildren preserves keyed element identity, open <details>, and mounted preview <iframe>", () => {
  const iframe = el("iframe", { id: "wbPreviewFrame", src: "http://127.0.0.1:41234/" })
  const details = el("details", { "data-row": "step-1", open: "" }, [el("summary", {}, ["Tool"])])
  const msg = el("div", { "data-row": "m-1", class: "prose" }, ["Old text"])
  const root = el("div", {}, [msg, details, iframe])

  // Incoming render omits `open` on details and updates message text, while iframe src stays identical.
  const next = el("div", {}, [
    el("div", { "data-row": "m-1", class: "prose" }, ["Updated text"]),
    el("details", { "data-row": "step-1" }, [el("summary", {}, ["Tool"])]),
    el("iframe", { id: "wbPreviewFrame", src: "http://127.0.0.1:41234/" }),
    el("div", { "data-row": "m-2", class: "prose" }, ["New reply"]),
  ])

  patchChildren(root, next)
  assert.equal(root.childNodes.length, 4)
  // Exact same object references kept alive (zero teardown).
  assert.strictEqual(root.childNodes[0], msg)
  assert.equal(msg.childNodes[0].nodeValue, "Updated text")
  assert.strictEqual(root.childNodes[1], details)
  assert.equal(details.hasAttribute("open"), true)
  assert.strictEqual(root.childNodes[2], iframe)
  assert.equal(root.childNodes[3].getAttribute("data-row"), "m-2")
})

test("patchHtml falls back cleanly to innerHTML on lightweight stub containers", () => {
  const stub = { innerHTML: "" }
  assert.equal(patchHtml(stub, "<p>Hello</p>"), false)
  assert.equal(stub.innerHTML, "<p>Hello</p>")
})

test("windowedSlice and transcript window long single-turn conversations beyond 80 messages until expanded", () => {
  const msgs = [
    { role: "user", text: "Message #0" },
    ...Array.from({ length: WINDOW_MESSAGE_LIMIT + 14 }, (_, i) => ({
      role: "assistant",
      text: "Message #" + (i + 1),
    })),
  ]
  const win = windowedSlice(msgs)
  assert.equal(win.hidden, 15)
  assert.equal(win.start, 15)

  const expanded = windowedSlice(msgs, WINDOW_MESSAGE_LIMIT, true)
  assert.equal(expanded.hidden, 0)
  assert.equal(expanded.start, 0)

  const c = conversation({ session_id: "long-thread" })
  c.messages = msgs
  const html = transcript(c)
  assert.match(html, /data-action="showEarlierMessages"/)
  assert.match(html, /Show 15 earlier messages/)
  assert.doesNotMatch(html, /Message #0</)
  assert.match(html, /Message #94/)

  c.showAllMessages = true
  const fullHtml = transcript(c)
  assert.doesNotMatch(fullHtml, /data-action="showEarlierMessages"/)
  assert.match(fullHtml, /Message #0/)
})

test("growing text is added to, so a selection inside it stays, and changed text is replaced", () => {
  const text = Object.assign(new MiniNode(3), { nodeValue: "Look at the file" })
  const added = []
  text.appendData = value => { added.push(value); text.nodeValue += value }
  const root = el("pre", {})
  root.appendChild(text)
  patchChildren(root, el("pre", {}, ["Look at the file, then run it"]))
  assert.deepEqual(added, [", then run it"])
  assert.equal(text.nodeValue, "Look at the file, then run it")
  patchChildren(root, el("pre", {}, ["Look at the file, then run it"]))
  patchChildren(root, el("pre", {}, ["Something else that is longer than before"]))
  assert.equal(added.length, 1)
  assert.equal(text.nodeValue, "Something else that is longer than before")
  assert.strictEqual(root.childNodes[0], text)
})

// Enough of a parser for the transcript, which closes every tag it opens.
function parse(html) {
  const root = el("div"), open = [root]
  for (const [, close, tag, attrs, self, text] of html.matchAll(/<(\/?)([a-z][a-z0-9]*)((?:\s+[a-z-]+(?:="[^"]*")?)*)\s*(\/?)>|([^<]+)/gi)) {
    if (text) open.at(-1).appendChild(Object.assign(new MiniNode(3), { nodeValue: text }))
    else if (close) assert.equal(open.pop().tagName, tag.toUpperCase())
    else {
      const node = el(tag, Object.fromEntries([...attrs.matchAll(/([a-z-]+)(?:="([^"]*)")?/gi)].map(m => [m[1], m[2] ?? ""])))
      open.at(-1).appendChild(node)
      if (!self && !/^(img|br|hr|input)$/i.test(tag)) open.push(node)
    }
  }
  assert.equal(open.length, 1)
  return root
}

// Counts every time a node already on the page is taken out and put back.
function watchMoves(root) {
  const moved = []
  const insert = root.insertBefore
  root.insertBefore = (child, ref) => {
    if (child.parentNode === root) moved.push(child.getAttribute("data-row"))
    return insert.call(root, child, ref)
  }
  return moved
}

test("a wanted node stays where it is when the nodes in front of it are replaced", () => {
  const thought = () => el("details", { "data-row": "thought" })
  const root = el("div", {}, [el("p"), el("section"), el("details", { "data-row": "old" }), thought(), el("p", {}, ["after"])])
  const kept = root.childNodes[3], after = root.childNodes[4], moved = watchMoves(root)
  patchChildren(root, el("div", {}, [el("p"), el("details", { "data-row": "work" }), thought(), el("p", {}, ["after"])]))
  assert.deepEqual(root.childNodes.map(node => node.getAttribute("data-row") || node.tagName), ["P", "work", "thought", "P"])
  assert.strictEqual(root.childNodes[2], kept)
  assert.strictEqual(root.childNodes[3], after)
  assert.deepEqual(moved, [])
  // Two wanted nodes that trade places still trade places.
  const pair = el("div", {}, [el("p"), el("i", { id: "a" }), el("i", { id: "b" })])
  const [, a, b] = pair.childNodes
  patchChildren(pair, el("div", {}, [el("i", { id: "b" }), el("i", { id: "a" })]))
  assert.deepEqual(pair.childNodes, [b, a])
})

for (const note of [false, true])
  test("live thinking is never taken off the page across tool calls" + (note ? " and a note" : ""), () => {
    const c = conversation({ session_id: "live" })
    c.messages.push({ role: "user", text: "Fix it" })
    const root = el("div"), moved = watchMoves(root)
    let thought = null
    const step = (event, params) => {
      observe(c, event, params, true)
      patchChildren(root, parse(transcript(c)))
      const now = root.childNodes.find(node => node.getAttribute?.("data-row")?.startsWith("thought-"))
      thought ||= now
      assert.strictEqual(now, thought, event)
    }
    step("message.start", { turn_id: "t" })
    step("reasoning.delta", { text: "Look at both files" })
    if (note) {
      step("message.delta", { text: "I will read both files." })
      step("message.interim", { text: "I will read both files." })
    }
    for (const id of ["1", "2", "3"]) {
      step("tool.start", { tool_id: id, name: "read_file", args: { path: id } })
      step("tool.complete", { tool_id: id, name: "read_file", result: "x" })
      step("reasoning.delta", { text: " and then" })
    }
    step("message.delta", { text: "Both are fixed." })
    step("message.complete", { text: "Both are fixed." })
    assert.deepEqual(moved.filter(key => key?.startsWith("thought-")), [])
  })
