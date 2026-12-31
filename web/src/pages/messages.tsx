// The Command replies page.

import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { botName } from '../botname'
import { Area, Badge, Field, SaveDock, Section, useAsync, useDirtyGuard, useSaver } from '../ui'
import { PageHead, Loading } from './page-parts'

const MSG_LABELS: Record<string, string> = {
  ping: '/ping', watch: '/olisar watch', unwatch: '/olisar unwatch',
  channel_status: '/olisar status', learn_url: '/olisar learn-url',
  learn_site: '/olisar learn-site', learn_doc: '/olisar learn-doc',
  forget_me: '/forget-me', forget_me_optout: '/forget-me (opt-out line)',
  dm_indexing: '/dm-indexing',
  proactive: '/olisar proactive', privacy: '/privacy',
  privacy_portal: '/privacy (member portal line)',
  rate_limit: 'When rate-limited', budget_spent: 'When the budget is spent',
  blank_fallback: 'When it draws a blank',
  access_denied: 'When access is denied',
  tool_pin_prompt: 'When a tool needs the PIN',
}

// What a reply actually looks like where the reader will see it. The console's job on
// this page is to answer "does this sound like Olisar" — which was previously an act of
// imagination performed against grey `default: …` text under a bare textarea.
function DiscordPreview({ name, avatar, text }: { name: string; avatar?: string; text: string }) {
  const initial = (name || 'O').trim().slice(0, 1).toUpperCase()
  // Split on {placeholder} so the slots read as slots — they're substituted at send time,
  // and showing them as literal prose is the one thing this preview must not do.
  //
  // Discord's own markdown gets rendered too. The shipped defaults use it — `/olisar status`
  // is "This channel's mode is **{mode}**." — and printing the asterisks made the preview
  // wrong on five of fourteen replies. A preview that is 95% faithful is worse than none,
  // because the 5% is the part nobody thinks to check.
  //
  // `__x__` is underline in Discord, not bold, and a slot can sit inside it: `[^_]` alone
  // stopped at the first underscore of `{user_name}` and the pair never matched.
  const parts = text.split(/(\{[a-z_]+\}|\*\*[^*]+\*\*|\*[^*\n]+\*|__(?:\{[a-z_]+\}|[^_])+?__|`[^`\n]+`|~~[^~]+~~)/g)
  // A slot inside bold or italics is still a slot: "**{mode}**" rendered as bold text alone.
  const slots = (s: string) => s.split(/(\{[a-z_]+\})/gi).map((seg, i) =>
    /^\{[a-z_]+\}$/i.test(seg) ? <span className="dcp-slot" key={i}>{seg}</span> : seg)
  return (
    <div className="dcp">
      <div className="dcp-msg">
        <div className="dcp-av">
          {avatar ? <img src={avatar} alt="" /> : initial}
        </div>
        <div className="dcp-body">
          <div className="dcp-row">
            <span className="dcp-name">{name || botName()}</span>
            <span className="dcp-tag">APP</span>
            <span className="dcp-time">Today at 9:14 PM</span>
          </div>
          <div className="dcp-text">
            {text.trim()
              ? parts.map((seg, i) => {
                  if (/^\{[a-z_]+\}$/i.test(seg)) return <span className="dcp-slot" key={i}>{seg}</span>
                  if (/^\*\*[^*]+\*\*$/.test(seg)) return <b key={i}>{slots(seg.slice(2, -2))}</b>
                  if (/^__(?:\{[a-z_]+\}|[^_])+__$/i.test(seg)) return <u key={i}>{slots(seg.slice(2, -2))}</u>
                  if (/^\*[^*\n]+\*$/.test(seg)) return <i key={i}>{slots(seg.slice(1, -1))}</i>
                  if (/^~~[^~]+~~$/.test(seg)) return <s key={i}>{slots(seg.slice(2, -2))}</s>
                  if (/^`[^`\n]+`$/.test(seg)) return <code className="dcp-code" key={i}>{seg.slice(1, -1)}</code>
                  return <span key={i}>{seg}</span>
                })
              : <span className="dcp-empty">{botName()} stays quiet.</span>}
          </div>
        </div>
      </div>
    </div>
  )
}

export function Messages() {
  const msgs = useAsync<any>(api.getMessages)
  const { data, loading } = msgs
  const { data: persona } = useAsync<any>(api.getPersona)
  const [edits, setEdits] = useState<Record<string, string>>({})
  const base = useRef('')
  const prevEdits = useRef<string | null>(null)
  useEffect(() => {
    if (data) {
      const init: Record<string, string> = {}
      for (const k of Object.keys(data)) init[k] = data[k].custom ?? ''
      base.current = JSON.stringify(init)
      setEdits(init)
    }
  }, [data])
  const dirty = base.current !== '' && JSON.stringify(edits) !== base.current
  useDirtyGuard(() => dirty)   // not useEditable-backed, so register by hand
  const saver = useSaver(async () => { await api.putMessages(edits); prevEdits.current = base.current; base.current = JSON.stringify(edits) })
  if (loading || !data) return <Loading of={msgs} what="the command replies" />

  const keys = Object.keys(data).filter((key) => key !== 'privacy')
  // Anything the backend adds without a label here lands with the automatic replies, under
  // its raw key, rather than being dropped.
  const isCommand = (key: string) => (MSG_LABELS[key] ?? key).startsWith('/')
  const replyRow = (key: string) => {
    // Read defensively: this page renders whatever `/api/messages` returns, and a key
    // that arrives without `placeholders` used to take the whole page to the error
    // boundary. The backend and this frontend ship independently.
    const m = data[key] || {}
    const placeholders: string[] = Array.isArray(m.placeholders) ? m.placeholders : []
    const fallback = typeof m.default === 'string' ? m.default : ''
    const overridden = (edits[key] ?? '').trim().length > 0
    return (
      <Field
        wide
        key={key}
        label={MSG_LABELS[key] ?? key}
        // Which replies you have actually rewritten was carried only by whether the box
        // held grey placeholder text or real text — a distinction you have to read
        // fourteen boxes to make.
        badge={overridden ? <Badge icon="text-circle">Custom</Badge> : undefined}
        desc={placeholders.length > 0
          ? <>Placeholders: {placeholders.map((p) => <code key={p} className="ph">{`{${p}}`}</code>)}</>
          : undefined}
      >
        <div className="reply-edit">
          {/* Named by the row's label. A placeholder is not a name — it's the default text. */}
          <Area
            value={edits[key] ?? ''}
            onChange={(v) => setEdits({ ...edits, [key]: v })}
            rows={2}
            placeholder={fallback}
          />
          {/* The effective message — your override if you've written one, otherwise the
              default that would actually be sent. Updates as you type. */}
          <DiscordPreview
            name={botName()}
            avatar={persona?.bot_avatar}
            text={(edits[key] ?? '').trim() || fallback}
          />
        </div>
      </Field>
    )
  }

  return (
    <>
      <PageHead icon="messages" title="Command replies" doc="replies" sub={`Rewrite what ${botName()} says for each command. Leave blank to use the default message.`} />
      <Section title="Slash commands">{keys.filter(isCommand).map(replyRow)}</Section>
      <Section title="Automatic replies">{keys.filter((k) => !isCommand(k)).map(replyRow)}</Section>
      <SaveDock
        dirty={dirty}
        saver={saver}
        onReset={() => base.current && setEdits(JSON.parse(base.current))}
        onUndo={prevEdits.current ? () => { setEdits(JSON.parse(prevEdits.current as string)); setTimeout(() => saver.run(), 0) } : undefined}
      />
    </>
  )
}
