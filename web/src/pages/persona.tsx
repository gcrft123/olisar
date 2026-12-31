// Persona: who the bot is, and the Test chat drawer.

import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api'
import { botName } from '../botname'
import { Icon, CloseX } from '../icons'
import { modelName } from '../models'
import { fromToasts, restoreFocus } from '../overlays'
import { openFeedback, reportBody } from '../feedback'
import {
  Area, Field, Markdown, SaveDock, Section, Segmented, Select, Text, useEditable, useSaver,
} from '../ui'
import { PageHead, undoOf, Loading } from './page-parts'

// Labels for the server types the API offers (keys come from the backend, so a type
// added there still appears here — just under its raw key until it's named).
const SERVER_TYPE_LABELS: Record<string, string> = {
  anime: 'Anime & fandom',
  art: 'Art & creative',
  finance: 'Crypto & finance',
  gaming: 'Gaming',
  music: 'Music',
  social: 'General community',
  study: 'Study & focus',
  tech: 'Programming & tech',
}
const SLANG_OPTS = [
  { value: 0, label: 'None' },
  { value: 1, label: 'Light' },
  { value: 2, label: 'Normal' },
  { value: 3, label: 'Heavy' },
]

// ── Persona (identity + an enclosed test-chat panel) ───────────────────────
export function Persona() {
  const ed = useEditable<any>(api.getPersona)
  const { data, loading, setData } = ed
  const saver = useSaver(async () => { await api.putPersona(ed.data); ed.markSaved() })
  if (loading || !data) return <Loading of={ed} what="the persona" />
  const set = (k: string, v: any) => setData({ ...data, [k]: v })
  return (
    <>
      <PageHead icon="persona" title="Persona" doc="persona" sub={`Who ${botName()} is and how it behaves in your server.`} />
      <Section title="Identity">
        <Field label="Name"><Text value={data.name} onChange={(v) => set('name', v)} /></Field>
        <Field wide label="System prompt" desc={`${botName()}'s core character, lore, and rules. Safety guardrails are appended automatically.`}>
          <Area value={data.system_prompt} onChange={(v) => set('system_prompt', v)} rows={9} />
        </Field>
      </Section>
      <Section title="The room" hint={`What kind of community this is, which sets how casual or formal ${botName()} sounds.`}>
        <Field label="Server type" desc={`Sets the register ${botName()} writes in.`}>
          <Select
            value={data.server_type || ''}
            onChange={(v) => set('server_type', v)}
            ariaLabel="Server type"
            options={[
              { value: '', label: 'Automatic' },
              // The API sorts by key; a reader scans the labels, so re-sort by those.
              ...(data.server_types || [])
                .map((t: string) => ({ value: t, label: SERVER_TYPE_LABELS[t] || t }))
                .sort((a: { label: string }, b: { label: string }) => a.label.localeCompare(b.label)),
            ]}
          />
        </Field>
        <Field plain label="Slang" desc={`How thickly ${botName()} lays on the community's own dialect.`}>
          <Segmented
            className="useg"
            ariaLabel="Slang density"
            value={typeof data.slang_density === 'number' ? data.slang_density : 2}
            onChange={(v) => set('slang_density', v)}
            options={SLANG_OPTS}
          />
        </Field>
      </Section>
      <Section title="Style & bio">
        <Field wide label="Style notes" desc={`${botName()}'s voice, tone, and formatting.`}>
          <Area value={data.tone_notes} onChange={(v) => set('tone_notes', v)} rows={6} />
        </Field>
        <Field
          wide
          label="About me"
          desc={<>{botName()}'s public Discord bio. It's the same across every server, and a short attribution line is added below whatever you write. {(data.desired_bio || '').length}/300.</>}
        >
          <Area value={data.desired_bio} onChange={(v) => set('desired_bio', v)} rows={6} maxLength={300} />
        </Field>
      </Section>
      <SaveDock dirty={ed.dirty} saver={saver} onReset={ed.reset} onUndo={undoOf(ed, saver)} />
      <TestChatDrawer />
    </>
  )
}

// ── Test chat (enclosed sandbox: persona + KB + tools, but no memory) ──
// A slide-over drawer launched from the Persona page so persona edits can be tried
// live. Save the persona first — the sandbox reads the saved persona, not the draft.
// Where model routing sent a reply (POST /api/sandbox/chat's `route`), null when the server
// isn't routed.
type ChatRoute = { tier: 'light' | 'standard' | 'deep'; model: string; escalated: string; capped: string }
type ChatMsg = { role: 'user' | 'assistant'; content: string; route?: ChatRoute | null }

const TIER_LABEL = { light: 'Light', standard: 'Standard', deep: 'Deep' } as const

/** "Light · Gemini 3.5 Flash-Lite", or "Light, handed up · Gemini 3.8 Flash" for a light
 *  reply the standard tier finished. */
function routeLine(r: ChatRoute) {
  const tier = r.escalated ? 'Light, handed up' : TIER_LABEL[r.tier] ?? r.tier
  return r.model ? `${tier} · ${modelName(r.model)}` : tier
}

// The chat itself (transcript + composer); the drawer below provides the shell. `onReport`
// closes the drawer before Feedback opens over the page, so the two overlays don't stack.
function SandboxChat({ onReport }: { onReport: (message: string) => void }) {
  const [messages, setMessages] = useState<ChatMsg[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const logRef = useRef<HTMLDivElement>(null)

  // Keep the transcript pinned to the latest message as it grows / while thinking.
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages, busy])

  const send = async () => {
    const text = input.trim()
    if (!text || busy) return
    const next: ChatMsg[] = [...messages, { role: 'user', content: text }]
    setMessages(next)
    setInput('')
    setBusy(true)
    setErr(null)
    try {
      const res = await api.sandboxChat(next.map((m) => ({ role: m.role, content: m.content })))
      setMessages([...next, { role: 'assistant', content: res?.reply || '…', route: res?.route ?? null }])
    } catch (e: any) {
      setErr(e?.message || 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="sandbox">
      <div className="sandbox-log" ref={logRef}>
        {messages.length === 0 && !busy && (
          <div className="sandbox-empty">
            Try out {botName()}'s persona. Nothing here is saved.
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={'sb-msg ' + m.role}>
            <div className="sb-who">
              {m.role === 'user' ? 'You' : botName()}
              {/* The console's version of the "Report this" button Olisar puts on a blank
                  reply in Discord: this is where an operator first sees a reply go wrong. */}
              {m.role === 'assistant' && (
                <button className="ghost sb-report" onClick={() => onReport(reportBody(
                  'A test chat reply wasn\'t right.',
                  undefined,
                  [
                    'I said:', messages[i - 1]?.role === 'user' ? messages[i - 1].content : '(nothing)',
                    '', `${botName()} replied:`, m.content, '', 'What I expected instead:',
                  ].join('\n'),
                ))}>Report</button>
              )}
            </div>
            <div className="sb-bubble">
              {m.role === 'assistant' ? <Markdown md={m.content} /> : m.content}
            </div>
            {m.route && <div className="sb-route">{routeLine(m.route)}</div>}
          </div>
        ))}
        {busy && (
          <div className="sb-msg assistant">
            <div className="sb-who">{botName()}</div>
            <div className="sb-bubble sb-typing"><span /><span /><span /></div>
          </div>
        )}
      </div>
      {err && (
        <div className="sandbox-err">
          {err}{' '}
          <button className="linklike" onClick={() => {
            const said = [...messages].reverse().find((m) => m.role === 'user')?.content
            onReport(reportBody('Test chat failed to answer.', err, said ? `I said:\n${said}\n\nWhat I was doing:` : undefined))
          }}>Report</button>
        </div>
      )}
      <div className="sandbox-input">
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void send() } }}
          placeholder={`Message ${botName()}…`}
          aria-label={`Message ${botName()}`}
          rows={1}
          disabled={busy}
        />
        <div className="sandbox-actions">
          <button className="ghost icon-btn" onClick={() => { setMessages([]); setErr(null) }} disabled={busy || messages.length === 0} data-tip="Clear chat" aria-label="Clear chat"><Icon.eraser size={16} /></button>
          <button className="primary icon-btn" onClick={() => void send()} disabled={busy || !input.trim()} data-tip="Send" aria-label="Send"><Icon.send size={16} /></button>
        </div>
      </div>
    </div>
  )
}

// Slide-over Test chat: a corner launcher opens a right-docked drawer with a dimmed
// backdrop (closes on the backdrop, the close button, or Escape). Always mounted so it
// slides rather than pops and the transcript survives close/reopen.
function TestChatDrawer() {
  const [open, setOpen] = useState(false)
  const drawer = useRef<HTMLElement>(null)
  // Mirrors the CSS rule that hides the FAB behind the save dock below 720px. Kept in sync
  // by observing the same two conditions rather than by guessing.
  const [dockHidesFab, setDockHidesFab] = useState(false)
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 720px)')
    const check = () => setDockHidesFab(mq.matches && !!document.querySelector('.savedock.show'))
    check()
    const obs = new MutationObserver(check)
    obs.observe(document.body, { subtree: true, attributes: true, attributeFilter: ['class'] })
    mq.addEventListener('change', check)
    return () => { obs.disconnect(); mq.removeEventListener('change', check) }
  }, [])
  useEffect(() => {
    // Escape on a focused toast closes the toast, not the drawer under it.
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !fromToasts(e)) setOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  // The drawer stays mounted so it slides rather than pops, which means while closed it sat
  // off-screen with `aria-hidden` over a live textarea and three buttons — tabbable, but
  // hidden from the screen reader describing them. `inert` takes them out of both.
  useEffect(() => { if (drawer.current) drawer.current.inert = !open }, [open])

  // It calls itself a dialog and lays a blocking backdrop over the page, but it was the one
  // overlay in the console that never behaved like one: focus stayed on the page behind, Tab
  // walked straight out of it, and the shell underneath stayed in the a11y tree. Everything
  // else goes through Modal; this can't (it slides, and it must stay mounted), so it does the
  // same three things itself.
  const returnTo = useRef<HTMLElement | null>(null)
  useEffect(() => {
    const shell = document.getElementById('console-main')
    const top = document.querySelector<HTMLElement>('.topbar')
    if (!open) {
      if (shell) shell.inert = false
      if (top) top.inert = false
      const back = returnTo.current
      returnTo.current = null
      restoreFocus(back)
      return
    }
    returnTo.current = document.activeElement as HTMLElement | null
    if (shell) shell.inert = true
    if (top) top.inert = true
    const el = drawer.current
    const first = el?.querySelector<HTMLElement>('textarea, input, button')
    ;(first ?? el)?.focus()
    const onTab = (e: KeyboardEvent) => {
      // Tab in the toast stack walks the toasts, as it does over a Modal.
      if (e.key !== 'Tab' || !el || fromToasts(e)) return
      const items = [...el.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), textarea, input, select, [tabindex]:not([tabindex="-1"])')]
        .filter((n) => n.offsetParent !== null || n === document.activeElement)
      if (!items.length) return
      const [f, l] = [items[0], items[items.length - 1]]
      if (!el.contains(document.activeElement)) { e.preventDefault(); f.focus() }
      else if (e.shiftKey && document.activeElement === f) { e.preventDefault(); l.focus() }
      else if (!e.shiftKey && document.activeElement === l) { e.preventDefault(); f.focus() }
    }
    document.addEventListener('keydown', onTab, true)
    return () => document.removeEventListener('keydown', onTab, true)
  }, [open])
  return (
    <>
      {/* CSS hides this below 720px while the save dock is up, and an `opacity: 0` control
          is still focusable and still announced — a phone user with unsaved edits could Tab
          onto an invisible button and open a drawer with Enter. The CSS handles the paint;
          this handles the tab order. */}
      <button className="testchat-fab" onClick={() => setOpen(true)} aria-label="Open test chat"
        ref={(el) => { if (el) el.inert = dockHidesFab }}>
        <Icon.sandbox size={17} weight="Bold" /> Test chat
      </button>
      {/* Portalled to <body> for the reason Modal is: the drawer used to render inside
          #console-main, so marking the shell inert while it was open took the drawer with it
          and focus could not enter its own dialog. */}
      {createPortal(
        <>
          <div className={'chatdrawer-backdrop' + (open ? ' open' : '')} onClick={() => setOpen(false)} aria-hidden="true" />
          <aside ref={drawer} className={'chatdrawer' + (open ? ' open' : '')} role="dialog" aria-modal={open || undefined} aria-label="Test chat">
            <div className="chatdrawer-head">
              <div>
                <div className="chatdrawer-title">Test chat</div>
                <div className="chatdrawer-sub">Uses the saved persona, knowledge base, and tools, but keeps no memory.</div>
              </div>
              <button className="ghost icon-btn sm" onClick={() => setOpen(false)} data-tip="Close" aria-label="Close test chat"><CloseX size={16} /></button>
            </div>
            {/* Next tick: the drawer's close hands focus back to its launcher, and Feedback
                has to open after that or the launcher takes focus from the dialog. */}
            <SandboxChat onReport={(message) => {
              setOpen(false)
              setTimeout(() => openFeedback({ category: 'Bug report', logs: true, message }), 0)
            }} />
          </aside>
        </>,
        document.body,
      )}
    </>
  )
}
