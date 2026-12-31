import React, { useState } from 'react'
import { Icon, CopyGlyph, BadgeIcon, SEAL_TINT, SpinnerRing, type BadgeIconName } from './icons'
import { hasFeedbackHost, openFeedback, reportBody } from './feedback'
import { toast } from './overlays'
import { PageFileError } from './lazypage'

// A titled group with no box. It replaced Card: a page of cards whose fields were themselves
// bordered boxes read as boxes inside boxes; here the hairline between groups and the rows
// inside them carry the structure, so the controls are the only things drawn. The title is an
// h2 because the page's <h1> is the only heading above it.
// Every Field placed directly in a Section lays out as a settings row — label and description
// on the left, control on the right.
const RowCtx = React.createContext(false)

export function Section(props: {
  title: React.ReactNode
  hint?: React.ReactNode
  /** Controls that act on the whole group (a range picker, a refresh button). */
  actions?: React.ReactNode
  /** Title above a full-width body, for lists, tables and charts that need the width the
   *  rail would take. It is also what a railed section collapses to when narrow. */
  stacked?: boolean
  tone?: 'danger'
  className?: string
  children: React.ReactNode
}) {
  const cls = ['section', props.stacked && 'stacked', props.tone, props.className].filter(Boolean).join(' ')
  // Unnamed on purpose. A named <section> is a region landmark, and a page of five or six
  // regions is noise in the landmark list; the h2 already makes each group a heading stop.
  return (
    <section className={cls}>
      <div className="section-grid">
        <div className="section-head">
          <div className="section-titles">
            <h2>{props.title}</h2>
            {props.hint && <div className="hint">{props.hint}</div>}
          </div>
          {props.actions && <div className="section-actions">{props.actions}</div>}
        </div>
        <div className="section-body">
          <RowCtx.Provider value={true}>{props.children}</RowCtx.Provider>
        </div>
      </div>
    </section>
  )
}

/** Fields inside go back to label-above-control. For a compose form in a Section (add a
 *  source, add a fact), where inputs sit side by side and read as one entry, not as a list
 *  of settings. */
export function Stack(props: { children: React.ReactNode }) {
  return <RowCtx.Provider value={false}>{props.children}</RowCtx.Provider>
}

/** A list that stops growing after `rows` children and scrolls from there, its top and bottom
 *  edges fading out while there's more past them. The cap is a row count rather than a height
 *  because rows range from one line (a fact) to a stacked control group (a source). It stops
 *  partway into the first hidden row, so that row shows through the fade: a cut on a row
 *  boundary reads as the end of the list. */
export function ScrollFade(props: { rows: number; className?: string; children: React.ReactNode }) {
  const ref = React.useRef<HTMLDivElement>(null)
  const [cap, setCap] = useState<number | null>(null)
  const [edges, setEdges] = useState('')
  const readEdges = React.useCallback(() => {
    const el = ref.current
    if (!el) return
    const top = el.scrollTop > 1
    const bottom = el.scrollTop + el.clientHeight < el.scrollHeight - 1
    setEdges((top ? ' fade-top' : '') + (bottom ? ' fade-bottom' : ''))
  }, [])
  // Every render, because rows come and go with the data; and on resize, because a row's
  // height follows the width it wraps in.
  React.useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const next = el.children[props.rows] as HTMLElement | undefined
    setCap(next ? next.offsetTop + Math.min(next.offsetHeight / 2, 36) : null)
    readEdges()
  })
  React.useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(() => {
      const next = el.children[props.rows] as HTMLElement | undefined
      setCap(next ? next.offsetTop + Math.min(next.offsetHeight / 2, 36) : null)
      readEdges()
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [props.rows, readEdges])
  return (
    <div
      ref={ref}
      className={'scroll-fade' + (props.className ? ' ' + props.className : '') + edges}
      style={cap != null ? { maxHeight: cap } : undefined}
      onScroll={readEdges}
    >
      {props.children}
    </div>
  )
}

// A field's label, description, and control are three siblings, so the label can't wrap the
// control — it has to point at it. Field mints one id per instance and hands it down; the
// primitives below claim it. Without this every input in the console is an unnamed edit box
// to a screen reader, and clicking a label doesn't focus its input.
type FieldIds = { id: string; labelId: string; descId?: string }
const FieldCtx = React.createContext<FieldIds | null>(null)

/** The ids of the enclosing <Field>, for a hand-rolled control that isn't one of the
 *  primitives below. Returns null outside a Field. */
export function useFieldIds(): FieldIds | null {
  return React.useContext(FieldCtx)
}

// Wire a control to its Field: the label names it, the description describes it. Outside a
// Field (a bare filter box, a toolbar search) fall back to the caller's own aria-label.
function labelled(f: FieldIds | null, ariaLabel?: string) {
  return {
    id: f?.id,
    'aria-labelledby': f ? f.labelId : undefined,
    'aria-label': f ? undefined : ariaLabel,
    'aria-describedby': f?.descId,
  }
}

export function Field(
  props: {
    label: string; desc?: React.ReactNode; children: React.ReactNode; plain?: boolean
    /** In a Section: the control takes the row's full width under its label, for a textarea
     *  or an editor that a 300px column would starve. */
    wide?: boolean
    /** A status chip beside the label ("Custom"). Outside the label, so it isn't read as
     *  part of the control's name. */
    badge?: React.ReactNode
  },
) {
  const uid = React.useId()
  const row = React.useContext(RowCtx)
  const ids: FieldIds = { id: `${uid}c`, labelId: `${uid}l`, descId: props.desc ? `${uid}d` : undefined }
  const labelEl = props.plain
    ? <div className="flabel" id={ids.labelId}>{props.label}</div>
    : <label id={ids.labelId} htmlFor={ids.id}>{props.label}</label>
  const label = props.badge ? <div className="field-labelrow">{labelEl}{props.badge}</div> : labelEl
  const desc = props.desc && <div className="desc" id={ids.descId}>{props.desc}</div>
  if (row) {
    // A `plain` row holds several controls (a chip set, a pair of inputs), so the row itself
    // is the group its label names — otherwise the label sits beside them pointing at nothing.
    const group = props.plain ? { role: 'group', 'aria-labelledby': ids.labelId, 'aria-describedby': ids.descId } : {}
    return (
      <FieldCtx.Provider value={ids}>
        <div className={'field field-row' + (props.wide ? ' wide' : '')} {...group}>
          <div className="field-text">{label}{desc}</div>
          {/* A Field nested in the control column is part of this row's control, not a row
              of its own, so it goes back to the stacked layout. */}
          <div className="field-ctl"><RowCtx.Provider value={false}>{props.children}</RowCtx.Provider></div>
        </div>
      </FieldCtx.Provider>
    )
  }
  return (
    <FieldCtx.Provider value={ids}>
      <div className="field">
        {label}
        {desc}
        {props.children}
      </div>
    </FieldCtx.Provider>
  )
}

export function Text(props: {
  value: string; onChange: (v: string) => void; placeholder?: string; mono?: boolean; ariaLabel?: string
  /** A value that was turned down: the field takes the danger colour until it's edited. */
  invalid?: boolean
  /** A handle for code that needs this input by name (the setup wizard's shake). */
  field?: string
  type?: 'text' | 'password'
  inputMode?: 'numeric'
  /** The id of text about this input. Inside a `plain` Field it also means this isn't the
   *  control the Field's label names, so `ariaLabel` names it. */
  describedBy?: string
  onBlur?: () => void
  onPaste?: (e: React.ClipboardEvent<HTMLInputElement>) => void
}) {
  const f = useFieldIds()
  return (
    <input
      type={props.type ?? 'text'}
      autoComplete={props.type === 'password' ? 'off' : undefined}
      inputMode={props.inputMode}
      {...labelled(props.describedBy ? null : f, props.ariaLabel)}
      {...(props.describedBy ? { 'aria-describedby': props.describedBy } : {})}
      className={props.mono ? 'mono' : ''}
      value={props.value ?? ''}
      placeholder={props.placeholder}
      aria-invalid={props.invalid || undefined}
      data-field={props.field}
      onChange={(e) => props.onChange(e.target.value)}
      onBlur={props.onBlur}
      onPaste={props.onPaste}
    />
  )
}

export function Area(props: { value: string; onChange: (v: string) => void; rows?: number; placeholder?: string; maxLength?: number; ariaLabel?: string }) {
  const f = useFieldIds()
  const ref = React.useRef<HTMLTextAreaElement>(null)
  // Auto-grow to fit content (no manual resize handle) — reset to auto first so it
  // shrinks back when text is removed, then size to the scroll height + border. Reading
  // scrollHeight right after writing height forces a synchronous reflow, so coalesce it
  // into one frame rather than paying for it on every keystroke.
  const frame = React.useRef(0)
  const grow = React.useCallback(() => {
    cancelAnimationFrame(frame.current)
    frame.current = requestAnimationFrame(() => {
      const el = ref.current
      if (!el) return
      el.style.height = 'auto'
      el.style.height = el.scrollHeight + (el.offsetHeight - el.clientHeight) + 'px'
    })
  }, [])
  React.useEffect(() => { grow() }, [props.value, grow])
  React.useEffect(() => () => cancelAnimationFrame(frame.current), [])
  return (
    <textarea
      ref={ref}
      {...labelled(f, props.ariaLabel)}
      rows={props.rows ?? 3}
      value={props.value ?? ''}
      placeholder={props.placeholder}
      maxLength={props.maxLength}
      onChange={(e) => props.onChange(e.target.value)}
      onInput={grow}
    />
  )
}

// Progressive disclosure, for settings that have a right answer until they don't. Native
// <details> so it is keyboard-operable and announced as expandable without any ARIA of our
// own, and so Ctrl-F inside the browser can still reach the content.
export function Disclosure(props: { summary: string; hint?: string; children: React.ReactNode }) {
  return (
    <details className="disclosure">
      <summary>
        <span className="disclosure-chev" aria-hidden="true">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M9 6l6 6-6 6" /></svg>
        </span>
        <span className="disclosure-title">{props.summary}</span>
        {props.hint && <span className="disclosure-hint">{props.hint}</span>}
      </summary>
      <div className="disclosure-body">{props.children}</div>
    </details>
  )
}

// Which number fields are currently out of the range they advertise. `Num` printed
// "3–100 · default 12" and then enforced nothing: a typed 0 or 500 went to the server
// silently, and `ConfigIn` had no bounds to catch it either. A save that writes a value the
// UI already called invalid is worse than one that refuses.
const invalidNums = new Set<number>()
const invalidSubs = new Set<() => void>()
let nextNumId = 1
function emitInvalid() { for (const f of invalidSubs) f() }

/** True while any mounted Num holds a value outside its own min/max. */
export function useHasInvalidFields(): boolean {
  return React.useSyncExternalStore(
    (cb) => { invalidSubs.add(cb); return () => { invalidSubs.delete(cb) } },
    () => invalidNums.size,
  ) > 0
}

// A bare number box asks the operator to invent a value. `min`/`max` were already being
// passed and were invisible — the browser enforced a range nobody could see, and nothing
// said what a sane setting looks like. The range and the default are now on screen.
export function Num(props: {
  value: number; onChange: (v: number) => void
  min?: number; max?: number; step?: number; ariaLabel?: string
  /** What the number counts — "seconds", "messages", "tokens". */
  unit?: string
  /** The backend's default for this setting. */
  def?: number
}) {
  const f = useFieldIds()
  const hintId = React.useId()
  const unitRef = React.useRef<HTMLSpanElement>(null)
  // Reserve exactly the unit's width, not a fixed guess. A flat 96px reserve left 2px of
  // room for the value in Behavior's three-across rows — the number you were editing was
  // invisible — and still burned 96px on the fields that have no unit at all.
  const [reserve, setReserve] = React.useState(0)
  React.useLayoutEffect(() => {
    if (!props.unit) { setReserve(0); return }
    const el = unitRef.current
    if (!el) return
    const measure = () => setReserve(Math.ceil(el.offsetWidth) + 18)
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [props.unit])
  const bits: string[] = []
  if (props.min !== undefined && props.max !== undefined) bits.push(`${props.min}–${props.max}`)
  else if (props.min !== undefined) bits.push(`${props.min} or more`)
  if (props.def !== undefined) bits.push(`default ${props.def}`)

  // Hold the raw text, not just the number. `Number('')` is 0, so clearing the box to type a
  // new value wrote a real 0 into the config on the way — the field said 0 and meant it.
  const [text, setText] = useState<string | null>(null)
  const shown = text ?? String(props.value ?? 0)
  React.useEffect(() => { setText(null) }, [props.value])

  const err =
    shown.trim() === '' ? 'Enter a number.'
    : !Number.isFinite(Number(shown)) ? 'That isn’t a number.'
    : props.min !== undefined && Number(shown) < props.min ? `Must be ${props.min} or more.`
    : props.max !== undefined && Number(shown) > props.max ? `Must be ${props.max} or less.`
    : null

  const idRef = React.useRef(0)
  if (idRef.current === 0) idRef.current = nextNumId++
  React.useEffect(() => {
    const id = idRef.current
    if (err) invalidNums.add(id); else invalidNums.delete(id)
    emitInvalid()
    return () => { invalidNums.delete(id); emitInvalid() }
  }, [err])

  const errId = hintId + 'e'
  return (
    <>
      <div className="num-wrap">
        <input
          type="number"
          {...labelled(f, props.ariaLabel)}
          aria-invalid={err ? true : undefined}
          aria-describedby={[f?.descId, bits.length ? hintId : null, err ? errId : null].filter(Boolean).join(' ') || undefined}
          className={err ? 'bad' : undefined}
          value={shown}
          min={props.min}
          max={props.max}
          step={props.step}
          style={reserve ? { paddingRight: reserve } : undefined}
          // Leaving the field discards an unusable entry and shows the committed value again.
          // Without this the box kept displaying a rejected "500" after Reset: the draft had
          // correctly refused it, so `props.value` never changed and the local text had no
          // signal to clear — the field disagreed with the data it was editing.
          onBlur={() => { if (err) setText(null) }}
          onChange={(e) => {
            setText(e.target.value)
            // Only propagate a value the field would accept. The comment used to say this
            // while the code checked parseability alone, so 500 against max={100} still
            // entered the draft and was stopped only by the disabled Save — which meant a
            // Reset-then-leave could carry it, and any future save path that didn't consult
            // the registry would have written it.
            const raw = e.target.value.trim()
            if (raw === '') return
            const n = Number(raw)
            if (!Number.isFinite(n)) return
            if (props.min !== undefined && n < props.min) return
            if (props.max !== undefined && n > props.max) return
            props.onChange(n)
          }}
        />
        {props.unit && <span className="num-unit" ref={unitRef}>{props.unit}</span>}
      </div>
      {err && <div className="num-err" id={errId} role="alert">{err}</div>}
      {!!bits.length && (
        <div className="num-hint"><span id={hintId}>{bits.join(' · ')}</span></div>
      )}
    </>
  )
}

export function Select(props: { value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; ariaLabel?: string; className?: string }) {
  const f = useFieldIds()
  return (
    <select {...labelled(f, props.ariaLabel)} className={props.className} value={props.value} onChange={(e) => props.onChange(e.target.value)}>
      {props.options.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </select>
  )
}

// A switch is a div, so it can't be the target of a <label for>; it takes the Field's label
// by reference instead. Standalone toggles (no Field, no visible `label`) MUST pass
// `ariaLabel` — otherwise the control announces as "switch, on" with no subject.
// A <button>, not a <div>. `Field` renders `<label htmlFor={id}>`, and a label can only
// activate a *labelable* element — so against a div the `for` pointed at nothing: seven
// labels on Behavior alone were dead click targets. A button is labelable, so the id
// resolves, clicking the field label works, and Enter/Space come from the platform instead
// of a hand-rolled key handler.
//
// It is also named by BOTH its field label and its own text. With only the inner text, two
// rows whose field label reads "Enabled" announced as "Let Olisar speak up on its own" and
// "React with emoji" with no clue which card they belonged to.
export function Toggle(props: { value: boolean; onChange: (v: boolean) => void; label?: string; ariaLabel?: string; disabled?: boolean }) {
  const f = useFieldIds()
  const dis = !!props.disabled
  const uid = React.useId()
  const lblId = props.label ? uid + 'tl' : undefined
  const names = [f?.labelId, lblId].filter(Boolean).join(' ')
  return (
    <button
      type="button"
      id={f?.id}
      className={'toggle' + (props.value ? ' on' : '') + (dis ? ' disabled' : '')}
      role="switch"
      aria-checked={props.value}
      disabled={dis}
      aria-label={names ? undefined : (props.ariaLabel ?? undefined)}
      aria-labelledby={names || undefined}
      aria-describedby={f?.descId}
      onClick={() => { if (!dis) props.onChange(!props.value) }}
    >
      <span className="track"><span className="knob" /></span>
      {props.label && <span className="lbl" id={lblId}>{props.label}</span>}
    </button>
  )
}

// ── Segmented (an exclusive choice rendered as a button row) ─────────────────
// The console had four of these and only one carried its state: the other three were
// plain buttons with a visual-only `.on` class, so a screen reader heard "Today / 7
// days / 30 days" with no way to tell which was active — on a page whose numbers
// change meaning with the answer. One component, so that can't drift again.
//
// `contents` renders the group box away (`display: contents`) for a container that is
// already a flex row with other children, keeping the ARIA grouping without the layout.
export function Segmented<T extends string | number>(props: {
  value: T
  onChange: (v: T) => void
  options: { value: T; label: React.ReactNode }[]
  ariaLabel: string
  /** Class for the group wrapper — `useg`, `ext-seg`, … */
  className?: string
  /** Per-button class; receives whether that option is selected. */
  buttonClass?: (on: boolean) => string
  contents?: boolean
}) {
  const uid = React.useId()
  const group = React.useRef<HTMLDivElement>(null)
  const idOf = (v: T) => `${uid}-${String(v).replace(/\W/g, '_')}`
  const onKey = (e: React.KeyboardEvent) => {
    const step = /^Arrow(Right|Down)$/.test(e.key) ? 1 : /^Arrow(Left|Up)$/.test(e.key) ? -1 : 0
    if (!step) return
    e.preventDefault()
    const i = props.options.findIndex((o) => o.value === props.value)
    const next = props.options[(Math.max(0, i) + step + props.options.length) % props.options.length]
    props.onChange(next.value)
    group.current?.querySelector<HTMLElement>(`#${CSS.escape(idOf(next.value))}`)?.focus()
  }
  return (
    <div
      ref={group}
      className={props.className}
      style={props.contents ? { display: 'contents' } : undefined}
      role="radiogroup"
      aria-label={props.ariaLabel}
      onKeyDown={onKey}
    >
      {props.options.map((o) => {
        const on = o.value === props.value
        return (
          <button
            key={String(o.value)}
            id={idOf(o.value)}
            role="radio"
            aria-checked={on}
            tabIndex={on ? 0 : -1}
            className={props.buttonClass ? props.buttonClass(on) : (on ? 'on' : '')}
            onClick={() => props.onChange(o.value)}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

/** A timestamp from the backend, as a Date. Most of the API writes a stored UTC time with
 *  `.isoformat()`, which leaves off the offset, and `new Date()` reads an offset-less date and
 *  time as *local*: every one of those times was off by the viewer's UTC offset, so a change
 *  made at 11:32 PM in Chicago listed as 4:32 AM. Read those as UTC. A string that carries its
 *  own offset or Z (Usage's, the server panel's) and a bare date are read as written. */
export function serverDate(s: string | null | undefined): Date {
  if (!s) return new Date(NaN)
  const t = s.trim()
  const hasTime = /^\d{4}-\d\d-\d\d[T ]\d\d:\d\d/.test(t)
  const hasZone = /(?:[zZ]|[+-]\d\d:?\d\d)$/.test(t)
  return new Date(hasTime && !hasZone ? t.replace(' ', 'T') + 'Z' : t)
}

// A save button with status feedback, given an async save function.
export function useSaver(save: () => Promise<void>) {
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Held in a ref, because `run` outlives the render that created it. Undo does
  // `setData(previous)` then calls `run()` on the next tick — and the `saver` object the
  // caller holds is from the PRE-undo render, so `run` closed over the pre-undo `save`,
  // which closed over the pre-undo `data`. Undo restored the old value on screen and sent
  // the new one to the server. Reproduced as PUT bodies [ALPHA, BRAVO, BRAVO] with the
  // field reading ALPHA. `useEditable`'s `dirty` had the identical staleness and was fixed
  // with a version counter; this is the same bug one function down.
  const latest = React.useRef(save)
  latest.current = save
  const run = async (): Promise<boolean> => {
    setBusy(true); setError(null); setSaved(false)
    try {
      await latest.current()
      setSaved(true)
      // For whatever reads what was just saved without owning the page (the Get started list).
      window.dispatchEvent(new Event('olisar:saved'))
      // Long enough to actually use the Undo beside it — 2.5s was sized for a
      // confirmation nobody had to act on.
      setTimeout(() => setSaved(false), 7000)
      return true
    } catch (e: any) {
      setError(e?.message || 'save failed')
      return false
    } finally {
      setBusy(false)
    }
  }
  return { busy, saved, error, run }
}

export function SaveBar(props: { saver: ReturnType<typeof useSaver>; label?: string; variant?: 'primary' | 'secondary' }) {
  const s = props.saver
  // Re-render whenever any field's validity changes, then answer the narrower question:
  // is anything invalid in the form this bar saves? The page-wide answer belongs to SaveDock.
  // That form is the compose block the bar sits in (Knowledge's "add a source"), or else its
  // Section. This looked for `.card`, which stopped existing when cards became sections, so
  // the check found nothing and a crawl depth of 7 went out as the last valid value.
  const anyInvalid = useHasInvalidFields()
  const box = React.useRef<HTMLDivElement>(null)
  const invalid = anyInvalid && !!box.current?.closest('.compose, section')?.querySelector('[aria-invalid="true"]')
  return (
    <div className="savebar" ref={box}>
      {/* A page gets one primary. On Knowledge three SaveBars and a SaveDock were all
          bright at once, so the loudest control on the page was whichever you looked at
          first. */}
      <button className={props.variant === 'secondary' ? '' : 'primary'} disabled={s.busy || invalid} onClick={s.run}>
        {s.busy ? <><span className="spinner" /> Saving…</> : props.label ?? 'Save changes'}
      </button>
      {/* The outcome of a save was announced to nobody — role="status" appeared exactly
          once in the console, on the toast. A live region that is always present (rather
          than mounted with its message) is what actually gets announced. */}
      <span role="status">
        {s.saved && <span className="saved"><Icon.check size={15} weight="Bold" /> Saved</span>}
        {s.error && <span className="err">{s.error}</span>}
        {!s.error && invalid && <span className="err">Fix the highlighted field before saving.</span>}
      </span>
    </div>
  )
}

// ── Unsaved-work registry ────────────────────────────────────────────────────
// The whole console is built on "nothing applies until you press Save" — and every
// page is remounted by a `key` when the tab or the server changes, which threw the
// draft away without a word. The SaveDock lives *inside* the remounted subtree, so
// the bar that just said "You have unsaved changes." vanished along with them.
//
// Each useEditable instance registers its dirty flag here; the shell asks before it
// navigates. Keeping the registry module-level (rather than in context) means pages
// need no wiring at all — they already route their draft through useEditable.
const dirtyPages = new Map<number, () => boolean>()
let nextPageId = 1

/** True when any mounted page is holding edits that haven't been saved. */
export function hasUnsavedChanges(): boolean {
  for (const isDirty of dirtyPages.values()) if (isDirty()) return true
  return false
}

// Composed-but-unsent text — a bug report, a feedback message — is a different kind of
// unsaved work from a dirty config page, and it needs its own registry rather than the one
// above: closing Settings while a *page behind it* has unsaved edits must not prompt, but
// closing Settings over a half-written report must. A stray Escape or backdrop click was
// throwing that text away with no prompt at all.
const draftFields = new Map<number, () => boolean>()
let nextDraftId = 1

/** True when a mounted composer is holding text the operator hasn't sent. */
export function hasDraft(): boolean {
  for (const has of draftFields.values()) if (has()) return true
  return false
}

/** Register a composer's unsent text so the enclosing overlay can guard its close. */
export function useDraft(has: () => boolean): void {
  const ref = React.useRef(has)
  ref.current = has
  React.useEffect(() => {
    const id = nextDraftId++
    draftFields.set(id, () => ref.current())
    return () => { draftFields.delete(id) }
  }, [])
}

// The same registry idea for page actions. The command palette could only do what the
// always-visible rail already did — jump between pages — which makes it a slower way to
// click something you can already see. A page's own actions are the reason to open it, and
// Save is the action the whole console is organised around.
type PageAction = { id: string; label: string; run: () => void | Promise<boolean> }
const pageActions = new Map<number, () => PageAction[]>()
let nextActionId = 1

/** Every action the mounted pages currently offer, for the palette and ⌘S. */
export function currentPageActions(): PageAction[] {
  const out: PageAction[] = []
  for (const get of pageActions.values()) out.push(...get())
  return out
}

/** Publish actions from a page (or a component inside one) to the palette. */
export function usePageActions(get: () => PageAction[]): void {
  const latest = React.useRef(get)
  latest.current = get
  React.useEffect(() => {
    const id = nextActionId++
    pageActions.set(id, () => latest.current())
    return () => { pageActions.delete(id) }
  }, [])
}

/**
 * The console's one loading treatment. It lived privately in the pages, so Settings grew a
 * bare grey "Loading…" and the Developer page an `.empty` div — reintroducing the exact
 * "no spinner reads as empty, not working" failure this component exists to prevent.
 */
export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="page-loading" role="status">
      <span className="spinner" />
      <span>{label}</span>
    </div>
  )
}

/**
 * The status chip. Five tones, and each means one thing: `success` done or healthy, `info`
 * working on it or something new, `warning` needs a look, `danger` failed or blocked,
 * `neutral` a plain fact. Every badge carries a glyph, or the ring spinner while `busy`, so
 * the tone is never the only signal.
 */
export type BadgeTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger'
export type BadgeGlyph = { icon: BadgeIconName; busy?: never } | { busy: true; icon?: never }

export function Badge(props: BadgeGlyph & { tone?: BadgeTone; children: React.ReactNode }) {
  const Glyph = props.busy ? SpinnerRing : BadgeIcon[props.icon]
  // The glyph's SVG covers the pill's whole round end, and the 24-unit icon sits in the middle
  // of a 44-unit view of it. So the ring is centered by the SVG's own geometry, not by layout
  // offsets Chrome would round separately from the pill. The disc and the spinner's track are
  // drawn inside the same SVG (Solar renders children under its glyph), so they can't drift
  // off the ring either.
  const seal = !props.busy && SEAL_TINT.has(props.icon)
  return (
    <span className={'badge ' + (props.tone ?? 'neutral')}>
      <Glyph className={'badge-ic' + (props.busy ? ' ring-arc' : '')} viewBox="-10 -10 44 44" aria-hidden>
        {seal
          ? <Glyph className="badge-disc badge-seal" size={24} aria-hidden />
          : <circle className="badge-disc" cx="12" cy="12" r="10" />}
        {props.busy && <circle className="ring-track" cx="12" cy="12" r="10" />}
      </Glyph>
      {props.children}
    </span>
  )
}

/** Register a dirty-flag source for a page that doesn't use `useEditable`. */
export function useDirtyGuard(isDirty: () => boolean): void {
  const latest = React.useRef(isDirty)
  latest.current = isDirty
  React.useEffect(() => {
    const id = nextPageId++
    dirtyPages.set(id, () => latest.current())
    return () => { dirtyPages.delete(id) }
  }, [])
}

// Like useAsync, but tracks whether the editable `data` has diverged from what was
// last loaded/saved. Pages edit `data` freely (nothing hits the server) and render a
// <SaveDock> driven by `dirty`; saving calls `markSaved()`, reset reverts.
export function useEditable<T>(loader: () => Promise<T>, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(true)
  const base = React.useRef<string>('')
  const prev = React.useRef<string | null>(null)
  // `base` is a ref, and a ref mutation does not re-run a memo. `markSaved()` moved the
  // baseline forward and `dirty` kept its stale `true`, so a page that had just saved
  // successfully went on reporting "You have unsaved changes." and the leave guard fired on
  // work that was already committed — training the operator to click Discard on the dialog
  // that exists to protect real edits. This counter is what the memo can actually depend on.
  const [baseVersion, setBaseVersion] = useState(0)
  // A swallowed rejection left every page that loads through this hook spinning on
  // "Loading…" forever, and left the two list pages asserting something false — "No channels
  // synced yet" when the truth was that the request failed. Keep the reason and let the page
  // offer a retry.
  const [error, setError] = useState<string | null>(null)
  const reload = React.useCallback(() => {
    setLoading(true)
    setError(null)
    loader()
      .then((d) => { base.current = JSON.stringify(d); setBaseVersion((n) => n + 1); setData(d); setLoading(false) })
      .catch((e: any) => { setError(e?.message || 'Could not reach the backend.'); setLoading(false) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  React.useEffect(() => { reload() }, [reload])
  // Memoized on `data` (and the baseline): this used to re-serialize the whole page state on
  // every render, so typing one character into a filter box re-stringified every channel,
  // role or extension row.
  const dirty = React.useMemo(
    () => data != null && JSON.stringify(data) !== base.current,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [data, baseVersion],
  )
  useDirtyGuard(() => dirty)
  return {
    data, setData, loading, error, reload, dirty,
    reset: () => { if (base.current) setData(JSON.parse(base.current)) },
    // Keep the state we just replaced. A save was the one irreversible thing in a console
    // whose entire promise is that nothing is irreversible until you commit it — the
    // ActivityLedger recorded what happened but nothing could put it back.
    markSaved: () => {
      if (data == null) return
      prev.current = base.current || null
      base.current = JSON.stringify(data)
      setBaseVersion((n) => n + 1)
    },
    /** The state as it was before the last save, or null if there isn't one. */
    previous: (): T | null => (prev.current ? JSON.parse(prev.current) : null),
    baseline: (): T | null => (base.current ? JSON.parse(base.current) : null),
  }
}

// A hovering "unsaved changes" dock (Discord-style): slides up from the bottom when
// there are pending edits, with Reset + Save. Nothing is applied until Save.
export function SaveDock(props: {
  dirty: boolean
  saver: ReturnType<typeof useSaver>
  onReset?: () => void
  label?: string
  /** Restore the state as it was before the last save. Renders an Undo while "Saved" shows. */
  onUndo?: () => void
}) {
  const s = props.saver
  const show = props.dirty || s.busy || s.saved || !!s.error
  // A field the UI has already marked out of range must not reach the server, and the dock
  // is the one place every config page funnels through. It also has to withdraw the palette
  // and Cmd-S action, or the keyboard route would still commit what the button refuses.
  const invalid = useHasInvalidFields()
  usePageActions(() => (props.dirty && !s.busy && !invalid
    ? [{ id: 'save', label: props.label ?? 'Save changes', run: () => s.run() }]
    : []))
  return (
    <div className={'savedock' + (show ? ' show' : '')} aria-hidden={!show}>
      <div className="savedock-inner">
        {/* "unsaved changes" -> "Saved" -> an error is the product's core state machine,
            and none of it reached a screen reader. */}
        <span className="savedock-msg" role="status">
          {/* `dirty` outranks `saved`. The confirmation lasts 7s so the Undo beside it can
              actually be used — but typing during those 7s used to leave the dock still
              reading "Saved" with Undo still offered, over a form that now held unsaved
              work. Taking that Undo discarded the new edit and there is only one history
              slot, so it was unrecoverable. A fresh edit invalidates both the claim and the
              offer. `dirty` also guards the fall-through, so the message doesn't revert to
              the unsaved string while the dock is sliding out. */}
          {s.error ? <span className="err">{s.error}</span>
            : invalid && props.dirty ? <span className="err">Fix the highlighted field before saving.</span>
            : props.dirty ? <>You have unsaved changes.</>
            : s.saved ? <span className="saved"><Icon.check size={15} weight="Bold" /> Saved</span>
            : null}
        </span>
        <div className="savedock-actions">
          {/* Offered only while the save is still the newest thing that happened. */}
          {s.saved && !props.dirty && props.onUndo && (
            <button className="ghost" onClick={props.onUndo}>Undo</button>
          )}
          {props.onReset && (!s.saved || props.dirty) && (
            <button className="ghost" disabled={s.busy || !props.dirty} onClick={props.onReset}>Reset</button>
          )}
          <button className="primary" disabled={s.busy || !props.dirty || invalid} onClick={s.run}>
            {s.busy ? <><span className="spinner" /> Saving…</> : props.label ?? 'Save changes'}
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Minimal Markdown renderer (no dependency) ───────────────────────────────
// Supports: ## / ### headings, - bullet lists, blank-line paragraphs, and inline
// **bold**, `code`, and [text](url). Rendered as React nodes (no dangerouslySetInnerHTML).
// Not all of it is ours: the test chat renders the model's replies through here, and a reply
// can say anything a member got it to say.

// The schemes a link out may use. Anything else, `javascript:` and `file:` included, keeps its
// text and loses the link: an href is the one place React renders a string as code.
const LINK_OUT = /^(https?:|mailto:)/i

function inline(text: string, key: string, onLink?: (id: string) => void): React.ReactNode[] {
  const nodes: React.ReactNode[] = []
  // `<kbd>…</kbd>` is the one HTML tag the docs use (keyboard shortcuts); it renders as the
  // console's key chip instead of printing its tags.
  const re = /(<kbd>[^<]+<\/kbd>|\*\*[^*]+\*\*|\*(?=\S)[^*]+?(?<=\S)\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g
  let last = 0
  let m: RegExpExecArray | null
  let i = 0
  while ((m = re.exec(text))) {
    if (m.index > last) nodes.push(text.slice(last, m.index))
    const t = m[0]
    if (t.startsWith('<kbd>')) nodes.push(<kbd key={key + i}>{t.slice(5, -6)}</kbd>)
    // Bold and italic text can hold a link or code, so their contents are inline Markdown too.
    else if (t.startsWith('**')) nodes.push(<strong key={key + i}>{inline(t.slice(2, -2), key + i + 'b', onLink)}</strong>)
    else if (t.startsWith('*')) nodes.push(<em key={key + i}>{inline(t.slice(1, -1), key + i + 'e', onLink)}</em>)
    else if (t.startsWith('`')) nodes.push(<code key={key + i}>{t.slice(1, -1)}</code>)
    else {
      const mm = /\[([^\]]+)\]\(([^)]+)\)/.exec(t)!
      const url = mm[2].trim()
      if (url.startsWith('#') || url.startsWith('tab:')) {
        // In-app link: between doc pages (#id / #heading) or to a dashboard tab (tab:id).
        nodes.push(
          <a key={key + i} href={url.startsWith('#') ? url : '#'} onClick={(e) => { e.preventDefault(); onLink?.(url) }}>{mm[1]}</a>,
        )
      } else if (LINK_OUT.test(url)) {
        nodes.push(<a key={key + i} href={url} target="_blank" rel="noreferrer">{mm[1]}</a>)
      } else {
        nodes.push(<React.Fragment key={key + i}>{mm[1]}</React.Fragment>)
      }
    }
    last = m.index + t.length
    i++
  }
  if (last < text.length) nodes.push(text.slice(last))
  return nodes
}

export function slugify(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '')
}

// Friendly labels for the code-preview box header, keyed by the fence's info string.
const LANG_LABEL: Record<string, string> = {
  ts: 'typescript', tsx: 'typescript', js: 'javascript', jsx: 'javascript',
  json: 'json', bash: 'shell', sh: 'shell', py: 'python', md: 'markdown',
}

const KEYWORDS = new Set([
  'const', 'let', 'var', 'function', 'return', 'async', 'await', 'if', 'else', 'for', 'while',
  'do', 'of', 'in', 'new', 'class', 'extends', 'implements', 'import', 'from', 'export', 'default',
  'true', 'false', 'null', 'undefined', 'void', 'typeof', 'instanceof', 'interface', 'type', 'enum',
  'public', 'private', 'protected', 'readonly', 'static', 'this', 'super', 'try', 'catch', 'finally',
  'throw', 'switch', 'case', 'break', 'continue', 'yield', 'as', 'satisfies',
])

// Minimal TS/JS/JSON syntax highlighter for the code-preview box, using the exact
// DESIGN.md token colours: comment var(--text-3) · string #7fd1a0 · keyword #b69cff ·
// fn/number #e0a458. Other languages render uncoloured.
function highlight(code: string, lang: string): React.ReactNode {
  const l = lang.toLowerCase()
  if (l && !['ts', 'tsx', 'js', 'jsx', 'javascript', 'typescript', 'json'].includes(l)) return code
  const re = /(\/\/[^\n]*|\/\*[\s\S]*?\*\/)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)|(\b\d[\w.]*)|([A-Za-z_$][\w$]*)(?=\s*\()|([A-Za-z_$][\w$]*)|([\s\S])/g
  const out: React.ReactNode[] = []
  let m: RegExpExecArray | null
  let key = 0
  while ((m = re.exec(code))) {
    if (m[1]) out.push(<span key={key++} className="tok-com">{m[1]}</span>)
    else if (m[2]) out.push(<span key={key++} className="tok-str">{m[2]}</span>)
    else if (m[3]) out.push(<span key={key++} className="tok-num">{m[3]}</span>)
    else if (m[4]) out.push(KEYWORDS.has(m[4])
      ? <span key={key++} className="tok-kw">{m[4]}</span>
      : <span key={key++} className="tok-fn">{m[4]}</span>)
    else if (m[5]) out.push(KEYWORDS.has(m[5]) ? <span key={key++} className="tok-kw">{m[5]}</span> : m[5])
    else out.push(m[6])
  }
  return out
}

/** Put text on the clipboard, and answer whether it got there. `navigator.clipboard` is
 *  missing on a plain-http address that isn't localhost, and a write can be refused, so the
 *  older execCommand route is tried before giving up. Copy buttons used to fire the write
 *  and report success whatever happened; a caller now says so when it didn't work. */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch { /* refused: try the older route */ }
  const back = document.activeElement as HTMLElement | null
  const box = document.createElement('textarea')
  box.value = text
  box.setAttribute('readonly', '')
  box.style.position = 'fixed'
  box.style.opacity = '0'
  document.body.appendChild(box)
  try {
    box.select()
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    box.remove()
    back?.focus?.()
  }
}

// A docs code-preview box (DESIGN.md): filename head + a trailing copy button whose
// glyph cross-fades to a green check-circle on click (icons.tsx CopyGlyph).
function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    if (!(await copyText(code))) { toast('Couldn’t copy. Select the code to copy it yourself.', 'danger'); return }
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  return (
    <div className="codeblock">
      <div className="head">
        <span className="file">{LANG_LABEL[lang.toLowerCase()] || lang || 'typescript'}</span>
        <button className="cb-copy" onClick={copy} data-tip={copied ? 'Copied' : 'Copy'} aria-label="Copy code">
          <CopyGlyph copied={copied} size={15} />
        </button>
      </div>
      <pre><code>{highlight(code, lang)}</code></pre>
    </div>
  )
}

// Leading icon per callout tone (the Resend-style callout has no uppercase eyebrow).
const CALLOUT_ICON: Record<string, React.ReactNode> = {
  tip: <Icon.check size={17} weight="Bold" />,
  note: <Icon.info size={17} weight="Bold" />,
  info: <Icon.info size={17} weight="Bold" />,
  warning: <Icon.warn size={17} weight="Bold" />,
}

function splitRow(line: string): string[] {
  return line.replace(/^\s*\|/, '').replace(/\|\s*$/, '').split('|').map((c) => c.trim())
}
function isTableSep(line: string): boolean {
  const l = line.trim()
  return /^\|?[\s:|-]+\|?$/.test(l) && l.includes('-') && l.includes('|')
}

// Block-level Markdown: paragraphs, bullet lists, ## / ### headings, GitHub pipe
// tables, and :::tip / :::note / :::warning / :::info callouts (nestable). Recursive
// so callout bodies are full Markdown. Content is trusted (docs.tsx); rendered as
// React nodes (no dangerouslySetInnerHTML).
function renderBlocks(lines: string[], kb: string, onLink?: (id: string) => void): React.ReactNode[] {
  const out: React.ReactNode[] = []
  let list: string[] = []
  // Whether the list being gathered is numbered ("1. …"), as the docs site renders it. The
  // console used to join a numbered list into one paragraph.
  let ordered = false
  // The number a numbered list starts at. A list the text interrupts (a paragraph or a code
  // block between steps) goes on from where it was, not from 1 again.
  let start = 1
  let para: string[] = []
  const flushList = (k: string) => {
    if (list.length) {
      const items = list.map((li, j) => <li key={j}>{inline(li, 'li' + k + j, onLink)}</li>)
      out.push(ordered
        ? <ol key={'ol' + k} start={start !== 1 ? start : undefined}>{items}</ol>
        : <ul key={'ul' + k}>{items}</ul>)
      list = []
    }
  }
  const flushPara = (k: string) => {
    if (para.length) { out.push(<p key={'p' + k}>{inline(para.join(' '), 'pp' + k, onLink)}</p>); para = [] }
  }

  let i = 0
  while (i < lines.length) {
    const k = kb + i
    const line = lines[i].trim()

    // Fenced code block: ``` … ``` rendered verbatim in a framed code-preview box.
    if (line.startsWith('```')) {
      flushList(k); flushPara(k)
      const lang = line.slice(3).trim()
      const code: string[] = []
      i++
      while (i < lines.length && lines[i].trim() !== '```') { code.push(lines[i]); i++ }
      i++ // skip closing ```
      out.push(<CodeBlock key={'pre' + k} lang={lang} code={code.join('\n')} />)
      continue
    }

    const cm = line.match(/^:::(tip|note|warning|info)\s*(.*)$/)
    if (cm) {
      flushList(k); flushPara(k)
      const inner: string[] = []
      i++
      while (i < lines.length && lines[i].trim() !== ':::') { inner.push(lines[i]); i++ }
      i++ // skip closing :::
      out.push(
        <div key={'c' + k} className={'callout ' + cm[1]}>
          <span className="ic">{CALLOUT_ICON[cm[1]] ?? CALLOUT_ICON.note}</span>
          <div className="callout-body">
            {cm[2].trim() && <div className="callout-title">{cm[2].trim()}</div>}
            {renderBlocks(inner, 'in' + k, onLink)}
          </div>
        </div>,
      )
      continue
    }

    if (line.startsWith('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      flushList(k); flushPara(k)
      const header = splitRow(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].trim().startsWith('|')) { rows.push(splitRow(lines[i].trim())); i++ }
      out.push(
        <div key={'tw' + k} className="doc-table-wrap">
          <table className="doc-table">
            <thead><tr>{header.map((h, j) => <th key={j}>{inline(h, 'th' + k + j, onLink)}</th>)}</tr></thead>
            <tbody>{rows.map((r, ri) => <tr key={ri}>{r.map((c, ci) => <td key={ci}>{inline(c, 'td' + k + ri + ci, onLink)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      )
      continue
    }

    if (!line) {
      // A loose list, its items a blank line apart the way a model tends to write them, is
      // still one list. Closing it at every blank line made each step its own list, all of
      // them numbered 1.
      if (list.length) {
        let j = i + 1
        while (j < lines.length && !lines[j].trim()) j++
        const after = lines[j]?.trim() ?? ''
        if (ordered ? /^\d+\.\s+/.test(after) : after.startsWith('- ')) { i = j; continue }
      }
      flushList(k); flushPara(k); i++; continue
    }
    // ## / ### map to h2 / h3: the doc page's own title is the h1, so ## must be the next
    // level down. Rendering it as h3 skipped a level on every documentation page.
    if (line.startsWith('### ')) {
      flushList(k); flushPara(k)
      const t = line.slice(4)
      out.push(<h3 key={i} id={slugify(t)}>{inline(t, 'h' + k, onLink)}</h3>)
      i++; continue
    }
    if (line.startsWith('## ')) {
      flushList(k); flushPara(k)
      const t = line.slice(3)
      out.push(<h2 key={i} id={slugify(t)}>{inline(t, 'h' + k, onLink)}</h2>)
      i++; continue
    }
    const num = /^(\d+)\.\s+(.*)$/.exec(line)
    if (num || line.startsWith('- ')) {
      flushPara(k)
      if (list.length && ordered !== !!num) flushList(k)
      if (!list.length) start = num ? Number(num[1]) : 1
      ordered = !!num
      list.push(num ? num[2] : line.slice(2)); i++; continue
    }
    if (list.length) { list[list.length - 1] += ' ' + line; i++; continue } // wrapped bullet
    para.push(line); i++ // paragraph line (joined across wraps)
  }
  flushList('e' + kb); flushPara('e' + kb)
  return out
}

export function Markdown(props: { md: string; onDocLink?: (id: string) => void }) {
  return <div className="doc">{renderBlocks(props.md.trim().split('\n'), '', props.onDocLink)}</div>
}

// One page throwing used to unmount the whole console — sidebar, navigation and the toast
// host with it — leaving a blank window and no way back but a reload. The backend and this
// frontend update independently, so a payload that drifted shape is a real case, not a
// hypothetical. Keep the shell up and let the operator retry or move to another tab.
export class PageBoundary extends React.Component<
  { children: React.ReactNode; onReset?: () => void; /** The page's name, for the report. */ page?: string; /** For a page that fills the window: what to show the error in. */ frame?: (error: React.ReactNode) => React.ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null }
  static getDerivedStateFromError(error: Error) { return { error } }
  componentDidCatch(error: Error) { console.error('[olisar] page render failed', error) }
  render() {
    if (!this.state.error) return this.props.children
    const { frame } = this.props
    const shown = (
      <>
        <div className="page-head">
          <div className="title-row">
            <div className="title-ic"><Icon.warn size={19} weight="Linear" /></div>
            <h1>This page didn't load</h1>
          </div>
          {!frame && <p>The rest of the console still works — pick another tab, or try this one again.</p>}
        </div>
        <div className="boundary-body">
          <div className="callout danger">
            <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
            <div className="callout-body">
              <div className="callout-title">{this.state.error.name}</div>
              {this.state.error.message || 'No further detail.'}
            </div>
          </div>
          <div className="savebar">
            <button className="primary" onClick={() => {
              if (this.state.error instanceof PageFileError) { window.location.reload(); return }
              this.setState({ error: null })
              this.props.onReset?.()
            }}>
              <Icon.refresh size={14} /> Try again
            </button>
            {/* A crash is a bug by definition, and the error is already on screen: this is
                the one failure worth a report every time, and it arrives written. */}
            {hasFeedbackHost() && (
              <button className="ghost" onClick={() => {
                const e = this.state.error
                openFeedback({
                  category: 'Bug report',
                  logs: true,
                  message: reportBody(
                    `The ${this.props.page ?? 'current'} page didn't load.`,
                    e ? `${e.name}: ${e.message || 'no further detail'}` : undefined,
                  ),
                })
              }}>Report this</button>
            )}
          </div>
        </div>
      </>
    )
    return frame ? frame(shown) : shown
  }
}

/**
 * Poll `load` every `everyMs`, but only while the tab is actually being looked at.
 *
 * The console used to run five independent `setInterval`s — bot status every 5s, tunnel and
 * moderation standing every 20s, live usage every 4s, re-index every 3.5s — none of which
 * stopped when the window went to the background. A console left open in a tab kept the
 * backend busy indefinitely, and in server-hosting mode each poll is an SSH round-trip.
 *
 * Hidden tab: nothing runs, and the first poll fires immediately on return. `active: false`
 * (e.g. the re-index finished) stops it entirely without unmounting the caller.
 */
export function usePoll(load: () => void | Promise<unknown>, everyMs: number, active = true) {
  const latest = React.useRef(load)
  latest.current = load
  // Every caller wrapped its own poll in `.catch(() => {})`, so a backend that had gone
  // away rendered as one that simply had nothing to say: live meters froze at their last
  // value with the green "live" dot still pulsing. Count consecutive failures instead and
  // let the caller show it. Two in a row, so one dropped request isn't an outage.
  const [failures, setFailures] = React.useState(0)
  React.useEffect(() => {
    if (!active) return
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = () => {
      let settled = false
      try {
        const r = latest.current()
        if (r && typeof (r as Promise<unknown>).then === 'function') {
          settled = true
          ;(r as Promise<unknown>).then(
            () => setFailures(0),
            () => setFailures((n) => n + 1),
          )
        }
      } catch {
        setFailures((n) => n + 1)
      }
      if (!settled) setFailures(0)
      timer = setTimeout(tick, everyMs)
    }
    const start = () => { if (timer === undefined) tick() }
    const stop = () => { clearTimeout(timer); timer = undefined }
    const onVisible = () => (document.hidden ? stop() : start())
    if (!document.hidden) start()
    document.addEventListener('visibilitychange', onVisible)
    return () => { stop(); document.removeEventListener('visibilitychange', onVisible) }
  }, [everyMs, active])
  return { failures, stale: failures >= 2 }
}

export function useAsync<T>(loader: () => Promise<T>, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const reload = React.useCallback(() => {
    setLoading(true)
    setError(null)
    loader()
      .then((d) => { setData(d); setLoading(false) })
      .catch((e: any) => { setError(e?.message || 'Could not reach the backend.'); setLoading(false) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  // A quiet re-fetch: same request, but it leaves `loading` and `error` alone so a page
  // gated on those isn't torn down and rebuilt (losing focus and caret) every few seconds.
  // The rejection is deliberately not caught — usePoll needs it to count staleness.
  const refresh = React.useCallback(
    () => loader().then((d) => { setData(d) }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    deps,
  )
  React.useEffect(() => { reload() }, [reload])
  return { data, loading, error, reload, refresh, setData }
}


// ── DonutChart (composition) ─────────────────────────────────────────────────
// Lives here rather than with the pages because two surfaces draw one: the Usage tab's
// by-process share, and the member portal's per-figure breakdowns. Series hues come from
// the .us0–.us5 classes via `currentColor`, so no chart hex is ever written inline (the
// design linter rejects it).
export const U_SERIES = ['us0', 'us1', 'us2', 'us3', 'us4', 'us5']
export const uReq = (n: number) => (n >= 1000 ? n.toLocaleString() : String(n))

export type DonutItem = { label: string; value: number; tip?: string }

export function DonutChart(
  { items, total, unit, size = 190, caption, centerLabel }:
  { items: DonutItem[]; total: number; unit: string; size?: number; caption?: string; centerLabel?: string },
) {
  const c = size / 2, r = size * 0.389, sw = size * 0.084, gapPx = size * 0.042
  const C = 2 * Math.PI * r
  const priced = items.filter((it) => it.value > 0).map((it) => ({ ...it, frac: it.value / (total || 1) }))
  // Fold negligible (<5%) slices into one "Other" so tiny arcs don't overlap. The
  // Other legend row lists what's inside (name + share) on hover via data-tip.
  const small = priced.filter((it) => it.frac < 0.05)
  let base: (DonutItem & { frac: number })[]
  if (small.length >= 2) {
    const val = small.reduce((s, x) => s + x.value, 0)
    base = [
      ...priced.filter((it) => it.frac >= 0.05),
      { label: 'Other', value: val, frac: val / (total || 1), tip: small.map((x) => `${x.label} ${Math.round(x.frac * 100)}%`).join(' · ') },
    ]
  } else {
    base = priced
  }
  // Give every slice a minimum rendered arc so tiny ones don't collapse under the round
  // caps and overlap; pay for that surplus by shrinking the largest slice, so the ring
  // stays 360° and roughly in proportion (the legend keeps the true percentages).
  const drawable = C - base.length * gapPx
  const minArc = sw + 3
  const arcs = base.map((s) => ({ ...s, arc: s.frac * drawable }))
  let deficit = 0
  for (const a of arcs) if (a.arc < minArc) { deficit += minArc - a.arc; a.arc = minArc }
  if (deficit > 0) {
    const big = arcs.reduce((x, y) => (y.arc > x.arc ? y : x))
    big.arc = Math.max(minArc, big.arc - deficit)
  }
  let cursor = 0
  const segs = arcs.map((s, i) => {
    const startPx = cursor
    cursor += s.arc + gapPx
    return { ...s, startPx, cls: s.label === 'Other' ? 'us-mut' : U_SERIES[i % U_SERIES.length] }
  })
  const summary = `${caption || unit}. ` + segs.map((s) => `${s.label} ${Math.round(s.frac * 100)}%`).join(', ')
  return (
    <div className="u-donut-wrap">
      <svg className="u-donut" viewBox={`0 0 ${size} ${size}`} width={size} height={size} role="img" aria-label={summary}>
        <circle cx={c} cy={c} r={r} fill="none" className="u-donut-track" strokeWidth={sw} />
        {segs.map((s) => {
          const dash = Math.max(0.5, s.arc - sw)
          const rot = ((s.startPx + sw / 2) / C) * 360 - 90
          return (
            <circle key={s.label} cx={c} cy={c} r={r} fill="none" className={'u-donut-seg ' + s.cls}
              strokeWidth={sw} strokeLinecap="round" strokeDasharray={`${dash} ${C - dash}`}
              transform={`rotate(${rot} ${c} ${c})`} />
          )
        })}
        <text x={c} y={c - 2} textAnchor="middle" className="u-donut-total">{centerLabel ?? uReq(total)}</text>
        <text x={c} y={c + 15} textAnchor="middle" className="u-donut-sub">{unit}</text>
      </svg>
      <div className="u-donut-legend">
        {segs.map((s) => (
          <div className={'u-dl ' + s.cls} key={s.label} data-tip={s.tip} aria-label={s.tip ? `${s.label}: ${s.tip}` : undefined}>
            <span className="d" /><span className="nm">{s.label}</span>
            <span className="v">{uReq(s.value)}</span>
            <span className="pc">{Math.round(s.frac * 100)}%</span>
          </div>
        ))}
      </div>
      {/* Every chart ships its numbers twice. The class goes on a WRAPPING div, never on
          the table — a display:table box treats width:1px as a minimum and expands. */}
      <div className="visually-hidden">
        <table>
          <caption>{caption || unit}</caption>
          <thead><tr><th scope="col">Category</th><th scope="col">Count</th><th scope="col">Share</th></tr></thead>
          <tbody>
            {segs.map((s) => (
              <tr key={s.label}><th scope="row">{s.label}</th><td>{uReq(s.value)}</td><td>{Math.round(s.frac * 100)}%</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
