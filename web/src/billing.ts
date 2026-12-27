// What the Usage page and the rail's billing notice both show. Kept out of usage.tsx, which
// loads only when the page opens.

/** What today and the month cost, or would have on a free key. `budget` is null unless
 *  the key has billing on and the operator set one. */
export type Billing = {
  today: number
  month: number
  projected: number
  budget: number | null
  action: 'stop' | 'cheapest'
  state: 'none' | 'ok' | 'warn' | 'over'
}

export function usd(v: number) {
  if (v <= 0) return '$0'
  if (v < 0.005) return '<$0.01'
  return '$' + (v >= 100 || Number.isInteger(v) ? Math.round(v).toLocaleString() : v.toFixed(2))
}

// Where a key's project turns billing on: "Set up billing" beside it.
export const AI_STUDIO_KEYS = 'https://aistudio.google.com/apikey'
