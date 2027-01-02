// Clamp negative durations if the wall clock steps back between events.
// Only count intervals of gateway display deltas. Spinner and tool time do not
// identify model reasoning, and a replay has no trustworthy arrival clock.
export function reasoningDelta(c, p, show) {
  if (!c.timingLive || !c.turnStartedAt || p.replay || p.replayed || !p.text || typeof p.text !== "string") return false
  if (!c.reasoningSince) {
    c.reasoningSince = Date.now()
    if (c.reasoningText) c.reasoningText += "\n\n"
  }
  if (!show || c.reasoningText?.length >= 131072) return false
  // An answer already being written comes after the thinking.
  if (!c.reasoningText) c.reasoningAt = c.messages.length - (c.messages.at(-1)?.streaming ? 1 : 0)
  c.reasoningText = ((c.reasoningText || "") + p.text).slice(0, 131072)
  return true
}

// Positions past the end of a shortened conversation would draw the live turn below its own answer.
export function followCut(c) {
  for (const key of ["turnStart", "reasoningAt"]) if (c[key] > c.messages.length) c[key] = c.messages.length
}

// One name for a turn's thinking from the first word to the finished answer, whatever rows arrive
// in between. An opened block is found again by this name.
export const reasoningKey = c => "turn-" + (c.turnStart ?? 0)

export function stopReasoning(c) {
  if (!c.reasoningSince) return
  c.reasoningMs = (c.reasoningMs || 0) + Math.max(0, Date.now() - c.reasoningSince)
  c.reasoningSince = 0
}

export function finishTiming(c, answer, usage) {
  const elapsedMs = Math.max(1, Date.now() - c.turnStartedAt)
  const ttftMs = c.firstDeltaAt ? Math.max(0, Math.min(elapsedMs, c.firstDeltaAt - c.turnStartedAt)) : null
  const measured = Number.isSafeInteger(usage?.output_tokens) && usage.output_tokens > 0
  const characters = c.streamedCharacters || answer.text?.length || 0
  const outputTokens = measured ? usage.output_tokens : Math.ceil(characters / 4)
  const generatedMs = ttftMs !== null && ttftMs < elapsedMs ? elapsedMs - ttftMs : elapsedMs
  answer.telemetry = {
    elapsedMs, ttftMs, outputTokens, estimated: !measured || generatedMs === elapsedMs && ttftMs !== 0,
    tokensPerSecond: outputTokens * 1000 / generatedMs,
    reasoningMs: Math.min(elapsedMs, c.reasoningMs || 0),
  }
  if (c.reasoningText) {
    answer.reasoningText = c.reasoningText
    answer.reasoningKey = reasoningKey(c)
    answer.reasoningAt = c.reasoningAt
  }
}

export function duration(ms) {
  const tenths = Math.round(ms / 100)
  const hours = Math.floor(tenths / 36000)
  const minutes = Math.floor(tenths / 600) % 60
  const seconds = ((tenths % 600) / 10).toFixed(1)
  return (hours ? hours + "h " : "") +
    (hours || minutes ? String(minutes).padStart(hours ? 2 : 1, "0") + "m " : "") +
    seconds.padStart(hours || minutes ? 4 : 3, "0") + "s"
}
