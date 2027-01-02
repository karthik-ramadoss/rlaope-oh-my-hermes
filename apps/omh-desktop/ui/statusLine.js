// A line the person writes: their own command, run by the adapter, shown under the composer.
// The adapter keeps the command and changes it only for the dialog in Settings. A run names
// the digest of that command, never the command itself.
import { $, btn, esc, icon } from "./art.js"
import { patchHtml } from "./domPatch.js"
import { switchRow } from "./preferences.js"

const storeKey = "omh.desktop.statusLine.v1"
export const MAX_COMMAND = 2000
const SETTLE = 300, GAP = 1000, MAX_GAP = 60000

export function readStatusLine(storage) {
  let saved
  try { saved = JSON.parse((storage ?? globalThis.localStorage).getItem(storeKey)) } catch { /* Start with it off. */ }
  const command = typeof saved?.command === "string" && saved.command.length <= MAX_COMMAND ? saved.command.trim() : ""
  const digest = typeof saved?.digest === "string" ? saved.digest : ""
  return { command, digest, on: saved?.on === true && !!command && !!digest }
}

// Text and the theme's own colors, nothing else. Links, cursor moves, control and
// direction characters from the command are dropped.
// eslint-disable-next-line no-control-regex
const SEQUENCE = /\x1b\[([\d;:]*)m|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b.?|[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b\u200e\u200f\u2028-\u202e\u2066-\u2069\ufeff]/g
const names = ["faint", "red", "green", "amber", "violet", "pink", "cyan", "ink"]
const samples = [[0, 0, 0], [205, 50, 50], [30, 170, 90], [210, 160, 30], [60, 110, 230], [200, 70, 190], [40, 180, 200], [230, 230, 230]]
const nearest = rgb => {
  if (rgb.length !== 3 || rgb.some(n => !(n >= 0 && n <= 255))) return ""
  const distance = sample => sample.reduce((sum, n, i) => sum + (n - rgb[i]) ** 2, 0)
  return names[samples.reduce((best, sample, i) => distance(sample) < distance(samples[best]) ? i : best, 0)]
}
function indexed(n) {
  if (n < 16) return names[n % 8] || ""
  if (n > 231) return nearest(Array(3).fill(8 + (n - 232) * 10))
  const level = step => step ? 55 + step * 40 : 0
  n -= 16
  return nearest([level(Math.floor(n / 36)), level(Math.floor(n / 6) % 6), level(n % 6)])
}

function restyle(style, codes) {
  const list = codes.replaceAll(":", ";").split(";").map(Number)
  for (let i = 0; i < list.length; i++) {
    const code = list[i]
    if (code === 0) style.color = style.bold = style.dim = ""
    else if (code === 1) style.bold = "slBold"
    else if (code === 2) style.dim = "slDim"
    else if (code === 22) style.bold = style.dim = ""
    else if (code === 39) style.color = ""
    else if ((code >= 30 && code <= 37) || (code >= 90 && code <= 97)) style.color = "sl-" + names[code % 10]
    else if (code === 38 || code === 48) {
      const wide = list[i + 1] === 2
      const name = wide ? nearest(list.slice(i + 2, i + 5)) : indexed(list[i + 2])
      if (code === 38 && name) style.color = "sl-" + name
      i += wide ? 4 : 2
    }
  }
}

export function statusText(line) {
  const text = String(line).replaceAll("\t", "  ")
  const style = { color: "", bold: "", dim: "" }
  let html = "", at = 0
  const add = part => {
    if (!part) return
    const look = [style.color, style.bold, style.dim].filter(Boolean).join(" ")
    html += look ? '<span class="' + look + '">' + esc(part) + "</span>" : esc(part)
  }
  for (const match of text.matchAll(SEQUENCE)) {
    add(text.slice(at, match.index))
    at = match.index + match[0].length
    if (match[1] !== undefined) restyle(style, match[1])
  }
  add(text.slice(at))
  return html
}

const shown = new WeakMap()
function contents(s) {
  const result = shown.get(s.c)
  // Until the first result, keep the height of the last one so the draft stays in place.
  if (result?.command !== s.statusLine.command) return '<div class="slRow"></div>'.repeat(s.statusLine.rows || 1)
  if (result.error) return '<div class="slRow slError">Status line: ' + esc(result.error) + "</div>"
  return (result.lines.length ? result.lines : [""]).map(line => '<div class="slRow">' + statusText(line) + "</div>").join("")
}

// Drawn with the page so a full render keeps it, and patched alone when only the line changes.
export function statusRow(s) {
  return s.statusLine?.on
    ? '<div id="statusLine" class="statusLine" role="note" aria-label="Status line">' + contents(s) + "</div>" : ""
}

export function statusSettings(s) {
  const line = s.statusLine
  if (!line || s.offline) return ""
  return "<h3>Status line</h3>" +
    switchRow("statusLine", "term", "Show a status line",
      "Run your own command when the conversation changes and show what it prints below the composer.", line.on) +
    (line.command ? btn("statusLineEdit", icon("pencil") + 'Command<span class="end clip mono slCommand">' +
      esc(line.command) + "</span>", "wide preferenceAction", "Edit the status line command") : "") +
    (line.on ? '<div class="slPreview">' + statusRow(s) + "</div>" : "")
}

export function createStatusLine(s, { rpc, modal, close, render, notify, enabled = () => true, storage, now = () => Date.now() }) {
  s.statusLine = readStatusLine(storage)
  let timer = null, busy = false, saving = false, done = "", next = 0, failures = 0

  // Everything the command is told about. A change here is the only reason to run it again.
  function wanted() {
    const c = s.c, line = s.statusLine
    if (!line.on || !enabled() || document.hidden || !s.connected || s.offline || s.restoring) return null
    if (s.page ? s.page !== "general" : !c.id || c.readOnly || c.gap) return null
    const i = c.info
    return { c, key: JSON.stringify([line.command, s.epoch, c.id, i.model, i.provider, i.reasoning_effort, i.cwd,
      c.title || i.title, !!c.running, i.usage]) }
  }

  function sync() {
    const want = wanted()
    if (!want || want.key === done) {
      clearTimeout(timer)
      timer = null
    } else if (!busy && !timer) timer = setTimeout(run, Math.max(SETTLE, next - now()))
  }

  async function run() {
    timer = null
    const want = wanted()
    if (!want || want.key === done) return
    const { c } = want, { command, digest } = s.statusLine
    done = want.key
    busy = true
    let result
    try {
      const reply = await rpc("statusline.run", { digest, ...(c.id && !c.readOnly && { session_id: c.id }) }, 60000)
      result = { lines: Array.isArray(reply.lines) ? reply.lines.slice(0, 3) : [], error: String(reply.error || "") }
    } catch (error) {
      result = { lines: [], error: String(error?.message || error) }
    }
    busy = false
    failures = result.error ? failures + 1 : 0
    // A command that keeps failing is tried less and less often.
    next = now() + Math.min(MAX_GAP, GAP * 2 ** Math.max(0, failures - 1))
    shown.set(c, { ...result, command })
    if (command === s.statusLine.command) s.statusLine.rows = Math.max(1, result.lines.length)
    paint()
    sync()
  }

  // Only this row changes. The composer, its focus, an open composition and the transcript stay untouched.
  function paint() {
    const row = $("#statusLine")
    if (!row || !s.statusLine.on) return
    const selection = globalThis.getSelection?.()
    if (selection && !selection.isCollapsed && row.contains?.(selection.anchorNode)) return
    const scroll = $(".content")
    const end = scroll && scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 2
    patchHtml(row, contents(s))
    if (end) scroll.scrollTop = scroll.scrollHeight
  }

  // A new command does not wait out the pauses the old one earned.
  function afresh(line) {
    s.statusLine = line
    clearTimeout(timer)
    timer = null
    done = ""
    failures = next = 0
  }

  function save(line) {
    afresh(line)
    try { (storage ?? globalThis.localStorage).setItem(storeKey, JSON.stringify({ ...line, rows: undefined })) }
    catch { notify("This change will last until you close Desktop. Local storage is unavailable.") }
  }

  function edit() {
    modal("Status line command",
      '<p id="statusHint">Desktop runs this command on your computer, with your account, each time this conversation ' +
      "changes. It reads the model, folder, context use, cost and conversation name as JSON. " +
      "Use a command or script you trust.</p>" +
      '<input type="text" id="statusCommand" class="mono" value="' + esc(s.statusLine.command) + '" aria-label="Status line command" ' +
      'aria-describedby="statusHint" placeholder="~/bin/status-line.sh" autocomplete="off" autocorrect="off" ' +
      'autocapitalize="off" spellcheck="false" maxlength="' + MAX_COMMAND + '"><div class="row slButtons">' +
      (s.statusLine.command ? btn("statusLineRemove", "Remove", "soft") : "") +
      btn("close", "Cancel", "soft end") + btn("statusLineSave", "Save and turn on", "primary") + "</div>",
      { statusLine: true })
  }

  async function act(key) {
    const open = s.modal?.statusLine && s.modal
    if (open && (key === "statusLineSave" || key === "statusLineRemove")) {
      const command = key === "statusLineRemove" ? "" : ($("#statusCommand")?.value || "").trim()
      if (!command && key === "statusLineSave") return $("#statusCommand")?.focus()
      if (saving) return
      saving = true
      try {
        const { digest } = await rpc("statusline.save", { command })
        save({ command, digest, on: !!command })
      } catch (error) {
        return notify(error?.message || "The command could not be saved.")
      } finally {
        saving = false
      }
      if (s.modal !== open) return render()
      close()
    } else if (s.page === "general" && !open) {
      if (key === "statusLineEdit" || !s.statusLine.command) return edit()
      save({ ...s.statusLine, on: !s.statusLine.on })
      render()
    }
    $('[data-action="statusLine' + (key === "statusLineEdit" ? "Edit" : "") + '"]')?.focus({ preventScroll: true })
  }

  // Another window of this app changed the setting.
  globalThis.window?.addEventListener?.("storage", event => {
    if (event.key !== storeKey) return
    afresh(readStatusLine(storage))
    render()
  })

  return { sync, act }
}
