// Zero-dependency keyed incremental DOM patcher + transcript windowing helper.
// Reconciles live elements in place so text selections, focused inputs,
// open <details>, <canvas> animations, and localhost preview <iframe> elements
// survive frequent streaming renders without tearing down the subtree.

export const WINDOW_MESSAGE_LIMIT = 80

export function windowedSlice(messages, limit = WINDOW_MESSAGE_LIMIT, expanded = false) {
  const list = Array.isArray(messages) ? messages : []
  const cap = Math.max(10, Number(limit) || WINDOW_MESSAGE_LIMIT)
  if (expanded || list.length <= cap) {
    return { start: 0, hidden: 0, total: list.length }
  }
  const start = list.length - cap
  return { start, hidden: start, total: list.length }
}

function nodeKey(node) {
  if (!node || node.nodeType !== 1) return ""
  return node.getAttribute?.("data-patch-key") ||
    node.getAttribute?.("data-row") ||
    (node.id ? "#" + node.id : "")
}

function syncAttributes(target, source, preserveOpen) {
  const srcAttrs = source.attributes || []
  const tgtAttrs = target.attributes || []
  for (let i = tgtAttrs.length - 1; i >= 0; i--) {
    const name = tgtAttrs[i].name
    if (preserveOpen && name === "open") continue
    if (!source.hasAttribute(name)) target.removeAttribute(name)
  }
  for (let i = 0; i < srcAttrs.length; i++) {
    const { name, value } = srcAttrs[i]
    if (preserveOpen && name === "open") continue
    if (target.getAttribute(name) !== value) target.setAttribute(name, value)
  }
}

function isFocusedField(node) {
  const doc = node?.ownerDocument
  return !!(doc && doc.activeElement === node &&
    (node.tagName === "INPUT" || node.tagName === "TEXTAREA" || node.tagName === "SELECT"))
}

function preserveOpaqueNode(target, source) {
  if (target.tagName === "IFRAME") {
    // Keep live localhost Preview iframe mounted when its src is unchanged.
    return target.getAttribute("src") === source.getAttribute("src")
  }
  if (target.tagName === "CANVAS") {
    return target.className === source.className
  }
  return false
}

export function patchNode(target, source) {
  if (!target || !source) return
  if (target.nodeType !== source.nodeType) {
    target.replaceWith(source.cloneNode(true))
    return
  }
  if (target.nodeType === 3 || target.nodeType === 8) {
    const before = target.nodeValue, next = source.nodeValue
    // Replacing the text would drop a selection inside it, so growing text is only added to.
    if (before && next.length > before.length && next.startsWith(before) && target.appendData)
      target.appendData(next.slice(before.length))
    else if (before !== next) target.nodeValue = next
    return
  }
  if (target.nodeType !== 1) return
  if (target.tagName !== source.tagName) {
    target.replaceWith(source.cloneNode(true))
    return
  }
  if (preserveOpaqueNode(target, source)) {
    syncAttributes(target, source, false)
    return
  }
  const preserveOpen = target.tagName === "DETAILS" && target.hasAttribute("data-row")
  syncAttributes(target, source, preserveOpen)
  if (target.tagName === "INPUT") {
    if (!isFocusedField(target)) {
      if (target.type === "checkbox" || target.type === "radio") {
        target.checked = source.hasAttribute("checked")
      } else {
        const nextVal = source.getAttribute("value") ?? ""
        if (target.value !== nextVal) target.value = nextVal
      }
    }
    return
  }
  if (target.tagName === "TEXTAREA") {
    if (!isFocusedField(target) && target.value !== source.textContent) {
      target.value = source.textContent
    }
    return
  }
  patchChildren(target, source)
}

export function patchChildren(targetParent, sourceParent) {
  const nextNodes = Array.from(sourceParent.childNodes)
  const wanted = new Set(nextNodes.map(nodeKey).filter(Boolean))
  const keyed = new Map()
  for (const child of Array.from(targetParent.childNodes)) {
    const key = nodeKey(child)
    if (key && wanted.has(key)) keyed.set(key, child)
  }

  let cursor = targetParent.firstChild
  for (const next of nextNodes) {
    const key = nodeKey(next)
    if (key && keyed.has(key)) {
      const existing = keyed.get(key)
      keyed.delete(key)
      // Moving a node drops the selection, focus and scroll position inside it. When only nodes
      // that no longer have a place stand in front of it, take those away instead.
      let ahead = cursor
      while (ahead && ahead !== existing && !keyed.has(nodeKey(ahead))) ahead = ahead.nextSibling
      if (ahead === existing)
        while (cursor !== existing) {
          const stale = cursor
          cursor = cursor.nextSibling
          stale.remove()
        }
      if (existing !== cursor) targetParent.insertBefore(existing, cursor)
      else cursor = existing.nextSibling
      patchNode(existing, next)
      continue
    }
    if (cursor && !nodeKey(cursor) && cursor.nodeType === next.nodeType &&
        (cursor.nodeType !== 1 || cursor.tagName === next.tagName)) {
      const current = cursor
      cursor = cursor.nextSibling
      patchNode(current, next)
    } else {
      targetParent.insertBefore(next.cloneNode(true), cursor)
    }
  }
  while (cursor) {
    const stale = cursor
    cursor = cursor.nextSibling
    stale.remove()
  }
}

export function patchHtml(container, html) {
  if (!container) return false
  const doc = container.ownerDocument || globalThis.document
  // Fall back cleanly to innerHTML in lightweight test DOM stubs lacking <template>.
  if (!doc || typeof doc.createElement !== "function" || typeof container.insertBefore !== "function") {
    container.innerHTML = html
    return false
  }
  const tpl = doc.createElement("template")
  if (!tpl || !tpl.content || !tpl.content.childNodes) {
    container.innerHTML = html
    return false
  }
  tpl.innerHTML = html
  patchChildren(container, tpl.content)
  return true
}
