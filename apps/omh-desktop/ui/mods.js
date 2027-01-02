// The person's own mods: colors, chat width, and panels that run in a closed frame.
// The adapter reads the files. Here a mod stays off until the person allows the exact
// files they saw, and a panel gets only the data its manifest names.
import { $, btn, esc, icon, spin } from "./art.js"
import { switchRow } from "./preferences.js"

const storeKey = "omh.desktop.mods.v1", lookKey = "omh.desktop.mods.look", guardKey = "omh.desktop.mods.starts"
export const tokens = ["bg", "side", "tile", "pop", "raise", "line", "ink", "body", "dim", "faint",
  "pink", "violet", "cyan", "green", "amber", "red"]
const SETTLED = 5000, GAP = 250, TRIES = 2
const reading = {
  conversation: "Read the title, folder, model and effort of the conversation, and whether a reply is running",
  usage: "Read its context use and token counts",
  tasks: "Read its task list",
}

export function readMods(storage) {
  let saved
  try { saved = JSON.parse((storage ?? globalThis.localStorage).getItem(storeKey)) } catch { /* Start with none. */ }
  const allowed = (Array.isArray(saved?.allowed) ? saved.allowed : []).filter(entry =>
    typeof entry?.id === "string" && /^[0-9a-f]{64}$/.test(entry.digest)).map(({ id, digest }) => ({ id, digest }))
  return { allowed, paused: saved?.paused === true }
}

const light = hex => [1, 3, 5].map(at => parseInt(hex.slice(at, at + 2), 16) / 255)
  .map(n => n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4)
  .reduce((sum, n, i) => sum + n * [.2126, .7152, .0722][i], 0)
const contrast = (a, b) => {
  const [low, high] = [light(a), light(b)].sort((x, y) => x - y)
  return (high + .05) / (low + .05)
}
// A theme that hides the text would also hide the way to turn it off.
export function themeProblem(theme, base) {
  const colors = { ...base, ...theme.colors }
  for (const [names, least] of [[["ink", "body"], 4.5], [["dim", "faint", "pink", "violet", "cyan", "green", "amber", "red"], 3]])
    for (const text of names) for (const surface of ["bg", "side", "tile", "pop", "raise"])
      if (!(contrast(colors[text], colors[surface]) >= least))
        return "The color “" + text + "” is too close to “" + surface + "” to read."
  if (theme.colors.brand && !(contrast("#ffffff", theme.colors.brand) >= 3)) return "White text is hard to read on “brand”."
  return ""
}
export function themeTokens(theme) {
  const result = {}
  for (const [name, color] of Object.entries(theme.colors)) if (name !== "brand") result["--" + name] = color
  if (theme.colors.brand) result["--brand"] = theme.colors.brand
  if (theme.colors.pink || theme.colors.brand) result["--wordmark"] = theme.colors.pink || "var(--pink)"
  if (theme.layout.chatWidth) result["--chat-width"] = theme.layout.chatWidth + "px"
  return result
}
const names = new Set([...tokens, "brand", "wordmark", "chat-width"].map(name => "--" + name))
// What the last start wore, so the next one does not show another theme first.
function readLook(storage, allowed) {
  try {
    const look = JSON.parse(storage.getItem(lookKey))
    if (allowed.some(entry => entry.id === look.id && entry.digest === look.digest) && ["", "dark", "light"].includes(look.base) &&
      Object.entries(look.tokens).every(([name, value]) => names.has(name) && /^(#[\da-f]{6}|\d{3,4}px|var\(--pink\))$/i.test(value)))
      return look
  } catch { /* The first answer from the adapter brings it. */ }
  return null
}
function palette(base) {
  const probe = document.createElement("i")
  probe.dataset.palette = base
  probe.hidden = true
  document.body.append(probe)
  const style = getComputedStyle(probe)
  const colors = Object.fromEntries(tokens.map(name => [name, style.getPropertyValue("--" + name).trim()]))
  probe.remove()
  return colors
}

const halted = mods => mods.paused || mods.off || mods.stopped
const allows = (mods, mod) => !mod.error && mods.allowed.some(entry => entry.id === mod.id && entry.digest === mod.digest)
const active = mods => halted(mods) ? [] : mods.list.filter(mod => allows(mods, mod))
// The theme turned on last is the one in use.
export function modTheme(s) {
  const on = new Map(active(s.mods).filter(mod => mod.theme).map(mod => [mod.id, mod]))
  return s.mods.allowed.map(entry => on.get(entry.id)).filter(Boolean).at(-1)
}
export function modInUse(s) {
  const mod = s.mods && modTheme(s)
  return mod?.theme.base ? '<p class="modInUse">Colors from the mod “' + esc(mod.name) + "” cover the theme chosen here. " + btn("mods", "Open Mods") + "</p>" : ""
}
export const modTabs = s => s.mods && !s.mods.themesOnly
  ? active(s.mods).filter(mod => mod.panel).map(mod => ["mod-" + mod.id, "Mod · " + mod.panel.title]) : []
// The line above the frame is the app's own. A panel cannot draw over it.
export function modPanel(s) {
  const mod = s.mods.list.find(entry => "mod-" + entry.id === s.workbenchTab)
  return '<div class="modView"><div class="modHead row">' + icon("puzzle") + '<span class="clip">From the mod “' + esc(mod?.name || "") +
    "”</span></div>" + '<div id="modSlot" class="modSlot">' +
    (s.mods.panelError ? '<p class="dim wbEmpty" role="status">' + esc(s.mods.panelError) + "</p>" : "") + "</div></div>"
}

const gives = mod => [
  mod.theme?.base && (Object.keys(mod.theme.colors).length ? "Change the app’s colors, over the " + mod.theme.base + " palette"
    : "Switch the app to the " + mod.theme.base + " palette"),
  mod.theme?.layout.chatWidth && "Make the chat " + mod.theme.layout.chatWidth + " pixels wide",
  mod.panel && "Add the panel “" + mod.panel.title + "” to the workbench",
  ...(mod.reads || []).map(name => reading[name]),
].filter(Boolean)

function row(s, mod) {
  const title = esc(mod.name) + (mod.version ? ' <span class="modVersion">' + esc(mod.version) + "</span>" : "")
  const on = allows(s.mods, mod)
  const note = mod.error ? "Cannot be used. " + mod.error : mod.changed ? "Its files changed, so it was turned off. Turn it on to allow them." : ""
  return '<section class="modRow">' + icon(mod.panel ? "panel" : "palette") +
    '<div class="space"><strong>' + title + "</strong>" +
    (mod.description ? "<p>" + esc(mod.description) + "</p>" : "") +
    (mod.error ? "" : "<p>" + gives(mod).map(esc).join(" · ") + "</p>") +
    (note ? '<p class="modNote">' + esc(note) + "</p>" : "") + "</div>" +
    (on && mod.panel && !halted(s.mods) ? btn("modsOpen:" + mod.id, "Open", "soft", "Open the panel " + mod.panel.title) : "") +
    (mod.error ? "" : btn("modsToggle:" + mod.id, '<i aria-hidden="true" class="settingSwitch' + (on ? " active" : "") + '"></i>',
      "modSwitch", (on ? "Turn off " : "Turn on ") + mod.name, false, on)) + "</section>"
}

export function modsPage(s) {
  const mods = s.mods
  const halt = mods.off ? "All mods are off because the Mods folder has a file named “off”. Remove it and reload."
    : mods.stopped ? "Desktop did not finish starting with your mods twice in a row, so they are paused." : ""
  return '<div class="generalPane modsPane scroll"><h2>Mods</h2>' +
    "<p>Your own colors and panels. They live outside the app, so an update keeps them. " +
    "A mod cannot send a message, approve anything or run a command.</p>" +
    '<div class="row modFolder">' + icon("folder") + '<code class="space">' + esc(mods.folder || "…") + "</code>" +
    btn("modsReload", (mods.loading ? spin : icon("refresh")) + "Reload", "soft", "Read the Mods folder again", mods.loading) + "</div>" +
    (halt ? '<p class="modNote" role="status">' + halt + "</p>" : "") +
    (mods.error ? '<p class="modNote" role="status">' + esc(mods.error) + "</p>" : "") +
    (mods.list.length || mods.allowed.length ? switchRow("modsPause", "pause", "Pause all mods",
      "Go back to the built-in look. Your choices below are kept.", mods.paused || mods.stopped) +
      mods.list.map(mod => row(s, mod)).join("")
      : mods.ready && !mods.error ? '<p class="modEmpty">No mods yet. Put each one in its own folder there, with a mod.json file. ' +
        "The Desktop guide has an example.</p>" : "") + "</div>"
}

// Only what the manifest names and the person allowed. Never messages, files or keys.
export function panelData(s, reads, theme) {
  const c = s.c, i = c.info || {}, usage = i.usage || {}
  const text = value => typeof value === "string" ? value : ""
  const count = value => Number.isFinite(value) ? value : null
  return {
    theme,
    ...(reads.includes("conversation") && { conversation: { title: text(c.title || i.title), folder: text(i.cwd),
      model: text(i.model), provider: text(i.provider), effort: text(i.reasoning_effort), running: !!c.running } }),
    ...(reads.includes("usage") && { usage: { contextUsed: count(usage.context_used), contextMax: count(usage.context_max),
      inputTokens: count(usage.input), outputTokens: count(usage.output) } }),
    ...(reads.includes("tasks") && { tasks: (c.tasks?.todos || []).slice(0, 100)
      .map(task => ({ text: text(task.content), status: text(task.status) })) }),
  }
}

export function createMods(s, { rpc, invoke, looks, modal, close, render, notify, openPanel, themesOnly = false, first = true, storage,
  basePalette = palette, now = () => Date.now() }) {
  const store = storage ?? globalThis.localStorage
  const mods = s.mods = { list: [], folder: "", off: false, error: "", loading: false, ready: false, stopped: false,
    panelError: "", themesOnly, ...readMods(storage) }
  let frame = null, mounted = "", job = 0, ready = false, sent = "", sentAt = 0, pushTimer = null, settle = null
  let inside = false, tab = null, tabAt = 0, before = null, shownIn = null, listening = false, armed = false

  // Starts with a mod's theme that ended before the window settled. Quitting at once can look the
  // same, so one is not enough. Only the app's first window counts, and the count stays until the
  // person resumes: a window that is already open is never paused by another one's start.
  function unfinished() {
    try { return Number(store.getItem(guardKey)) || 0 } catch { return 0 }
  }
  function count(starts) {
    try { starts ? store.setItem(guardKey, String(starts)) : store.removeItem(guardKey) } catch { /* No storage, no guard. */ }
  }
  mods.stopped = unfinished() >= TRIES
  function disarm() {
    if (!settle) return
    clearTimeout(settle)
    settle = null
    count(0)
  }
  function wear(look) {
    if (look && first && !armed) {
      armed = true
      count(unfinished() + 1)
      settle = setTimeout(disarm, SETTLED)
    }
    looks.mod(look?.base || "", look?.tokens || {})
  }
  const worn = halted(mods) ? null : readLook(store, mods.allowed)
  if (worn) wear(worn)

  function save() {
    try { store.setItem(storeKey, JSON.stringify({ allowed: mods.allowed, paused: mods.paused })) }
    catch { notify("This change will last until you close Desktop. Local storage is unavailable.") }
  }
  function apply() {
    const mod = modTheme(s)
    const look = mod ? { id: mod.id, digest: mod.digest, base: mod.theme.base, tokens: themeTokens(mod.theme) } : null
    wear(look)
    try { look ? store.setItem(lookKey, JSON.stringify(look)) : store.removeItem(lookKey) } catch { /* Only the first moment differs. */ }
  }

  async function load() {
    if (mods.loading) return
    mods.loading = true
    if (s.page === "mods") render()
    try {
      const reply = await rpc("mods.list", {})
      mods.folder = reply.folder
      mods.off = reply.off === true
      mods.error = reply.error || ""
      const old = new Map(mods.list.map(mod => [mod.id, mod])), bases = {}
      mods.list = (reply.mods || []).map(mod => {
        const error = mod.error || (mod.theme && themeProblem(mod.theme, bases[mod.theme.base] ??= basePalette(mod.theme.base)))
        const known = mods.allowed.find(entry => entry.id === mod.id)
        return { ...mod, error, changed: !!(known && known.digest !== mod.digest) || !!old.get(mod.id)?.changed }
      })
      // Changed files need a new yes. The old one is gone even if the files change back.
      const changed = mods.list.filter(mod => mod.changed && mods.allowed.some(entry => entry.id === mod.id))
      if (changed.length) {
        mods.allowed = mods.allowed.filter(entry => !changed.some(mod => mod.id === entry.id))
        save()
        notify("The mod “" + changed[0].name + "” changed and was turned off. See Settings → Mods.", 8000)
      }
      apply()
      // Said once. Settings keeps saying it until the person resumes.
      if (first && mods.stopped && unfinished() === TRIES) {
        count(TRIES + 1)
        notify("Your mods are paused, because Desktop did not finish starting with them. See Settings → Mods.", 8000)
      }
    } catch (error) {
      mods.error = "The Mods folder could not be read. " + (error?.message || "")
    }
    mods.loading = false
    mods.ready = true
    if (s.page === "mods" || mounted || modTabs(s).length) render()
  }

  const wanted = () => {
    const id = s.drawer && s.connected && (s.workbenchTab || "").startsWith("mod-") ? s.workbenchTab.slice(4) : ""
    return id && !themesOnly ? active(mods).find(mod => mod.id === id && mod.panel) : null
  }
  function unmount() {
    if (!mounted) return
    mounted = ""
    job++
    ready = false
    frame = shownIn = null
    clearTimeout(pushTimer)
    pushTimer = null
    const host = $("#modHost")
    host?.replaceChildren()
    if (host) host.hidden = true
    invoke("desktop_mod_panel", { html: null }).catch(() => {})
  }
  async function mount(mod, host) {
    unmount()
    listen(host)
    mounted = mod.id + ":" + mod.digest
    mods.panelError = ""
    const mine = ++job
    try {
      const { html } = await rpc("mods.panel", { id: mod.id, digest: mod.digest })
      if (mine !== job) return
      const address = await invoke("desktop_mod_panel", { html })
      if (mine !== job) return
      frame = document.createElement("iframe")
      frame.className = "modFrame"
      frame.title = "Panel of the mod " + mod.name
      // No origin, no forms, no windows, no downloads. Never add allow-same-origin.
      frame.setAttribute("sandbox", "allow-scripts")
      frame.setAttribute("referrerpolicy", "no-referrer")
      frame.src = address
      host.replaceChildren(frame)
    } catch (error) {
      if (mine !== job) return
      mods.panelError = error?.message || "This panel could not be opened."
      render()
      void load()
    }
  }

  // The frame lives beside the page, so drawing the page again never reloads it.
  function sync(blocked = false) {
    const host = $("#modHost")
    if (!host) return
    const mod = wanted()
    if (!mod) return unmount()
    if (mounted !== mod.id + ":" + mod.digest) void mount(mod, host)
    const rect = s.page ? null : $("#modSlot")?.getBoundingClientRect?.()
    host.hidden = !rect || rect.width < 20 || rect.height < 20 || !!mods.panelError
    if (host.hidden) return
    for (const [side, at] of Object.entries({ left: rect.left, top: rect.top, width: rect.width, height: rect.height }))
      host.style[side] = Math.round(at) + "px"
    host.classList.toggle("blocked", blocked)
    const tab = $(".wbTab.sel"), tabs = tab?.parentElement
    // Show the whole name once. After that the row stays where the person scrolls it.
    if (tabs && tabs !== shownIn) tabs.scrollLeft = tab.offsetLeft + tab.offsetWidth - tabs.clientWidth + 8
    shownIn = tabs
    push()
  }

  function push() {
    if (!ready || pushTimer) return
    pushTimer = setTimeout(() => {
      pushTimer = null
      const mod = wanted()
      if (!mod || !ready || !frame) return
      const style = getComputedStyle(document.documentElement)
      const data = panelData(s, mod.reads, { dark: style.colorScheme !== "light",
        colors: Object.fromEntries(tokens.map(name => [name, style.getPropertyValue("--" + name).trim()])) })
      const text = JSON.stringify(data)
      if (text === sent) return
      sent = text
      sentAt = now()
      // The page has no origin to name. Only the frame made above receives this.
      frame.contentWindow?.[0]?.postMessage({ omh: 1, type: "data", data }, "*")
    }, Math.max(0, sentAt + GAP - now()))
  }

  // A panel can say one thing: that it is ready to be told.
  function hear(event) {
    if (!frame || !event.source || event.source !== frame.contentWindow?.[0]) return
    if (event.data?.omh !== 1 || event.data.type !== "ready") return
    ready = true
    sent = ""
    push()
  }
  // A panel may take the keyboard only when the person goes there with the pointer or Tab.
  function keepFocus() {
    setTimeout(() => {
      // Tab counts when it was not used for something else and did not move to a control of the app.
      const tabbed = tab && !tab.defaultPrevented && now() - tabAt < 500
      if (!frame || document.activeElement !== frame || inside || tabbed) return
      if (before?.isConnected) before.focus({ preventScroll: true })
      else frame.blur()
    }, 0)
  }
  // Nothing listens until a panel opens.
  function listen(host) {
    if (listening) return
    listening = true
    window.addEventListener("message", hear)
    window.addEventListener("blur", keepFocus)
    host.addEventListener("pointerenter", () => { inside = true })
    host.addEventListener("pointerleave", () => { inside = false })
    before = document.activeElement
    document.addEventListener("focusin", event => {
      if (event.target === frame) return
      before = event.target
      tab = null
    })
    document.addEventListener("keydown", event => {
      tab = event.key === "Tab" ? event : null
      tabAt = now()
    }, true)
  }
  globalThis.window?.addEventListener?.("pagehide", disarm)
  globalThis.window?.addEventListener?.("storage", event => {
    if (event.key === guardKey && mods.stopped && unfinished() < TRIES) mods.stopped = false
    else if (event.key === storeKey) Object.assign(mods, readMods(storage))
    else return
    // The other window may know a mod that was added after this one read the folder.
    if (mods.allowed.some(entry => !mods.list.some(mod => mod.id === entry.id && mod.digest === entry.digest))) return load()
    apply()
    render()
  })

  function changed() {
    save()
    apply()
    render()
  }
  function act(key, id) {
    const mod = mods.list.find(entry => entry.id === id && !entry.error)
    if (key === "modsAllow") {
      // Exactly the files described in the open dialog.
      const offer = s.modal?.mod
      if (!offer) return
      mods.allowed = [...mods.allowed.filter(entry => entry.id !== offer.id), { id: offer.id, digest: offer.digest }]
      for (const entry of mods.list) if (entry.id === offer.id && entry.digest === offer.digest) entry.changed = false
      save()
      apply()
      close()
      $('[data-action="modsToggle:' + offer.id + '"]')?.focus({ preventScroll: true })
      return
    }
    if (s.page !== "mods" || s.modal) return
    if (key === "modsReload") return load()
    if (key === "modsPause") {
      mods.paused = !(mods.paused || mods.stopped)
      if (mods.stopped) count(0)
      mods.stopped = false
      return changed()
    }
    if (!mod) return
    if (key === "modsOpen") return openPanel("mod-" + mod.id)
    if (key !== "modsToggle") return
    if (allows(mods, mod)) {
      mods.allowed = mods.allowed.filter(entry => entry.id !== mod.id)
      return changed()
    }
    modal("Turn on “" + mod.name + "”?", '<div class="modConsent"><p>This mod will:</p><ul>' +
      gives(mod).map(line => "<li>" + esc(line) + "</li>").join("") + "</ul><p>" +
      (mod.panel ? "The panel runs the mod’s own code. Desktop gives it no messages, files or commands and closes the ways out that it can, " +
        "but the code could still send out what it reads or what you type into it. Turn on only mods you trust.</p><p>" : "") +
      "If its files change, it turns off until you allow it again.</p></div>" +
      '<div class="row modButtons">' + btn("close", "Cancel", "soft end") + btn("modsAllow", "Turn on", "primary") + "</div>",
      { mod: { id: mod.id, digest: mod.digest } })
  }
  // With no mod in use, a start does no work at all. Settings → Mods reads the folder when it opens.
  const start = () => mods.allowed.length ? load() : undefined
  return { start, load, sync, act, leaving: disarm }
}
