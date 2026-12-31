// Behavior: the server's config and when the bot speaks up on its own.

import { useEffect, useState } from 'react'
import { api } from '../api'
import { botName } from '../botname'
import {
  Disclosure, Field, Num, SaveDock, Section, Select, Text, Toggle, useAsync, useEditable,
  useSaver,
} from '../ui'
import { PageHead, Loading } from './page-parts'

/** "23:00–07:00 UTC · 6 PM–2 AM your time" — the subtraction the operator was doing by hand. */
function localQuiet(startUtc: number, endUtc: number): string {
  const fmt = (h: number) => {
    const d = new Date(Date.UTC(2000, 0, 2, h, 0, 0))
    return d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  }
  const offset = -new Date().getTimezoneOffset() / 60
  if (offset === 0) return `${String(startUtc).padStart(2, '0')}:00–${String(endUtc).padStart(2, '0')}:00 — you're on UTC.`
  return `${String(startUtc).padStart(2, '0')}:00–${String(endUtc).padStart(2, '0')}:00 UTC is ${fmt(startUtc)}–${fmt(endUtc)} where you are.`
}

// ── Behavior (guild_config + proactivity) ──────────────────────────────────
// Mention types Olisar can be barred from pinging (multi-choice).
const MENTION_OPTS = [
  { value: 'everyone', label: '@everyone' },
  { value: 'here', label: '@here' },
  { value: 'roles', label: 'All roles' },
]
export function Behavior() {
  const [triggerText, setTriggerText] = useState<string | null>(null)
  const configEd = useEditable<any>(api.getConfig)
  // Once the page is clean again (saved, reset or undone) the box should render the committed
  // array, not the keystrokes that produced it.
  useEffect(() => { if (!configEd.dirty) setTriggerText(null) }, [configEd.dirty])
  const modelsQ = useAsync<any[]>(api.models)
  const { data: models } = modelsQ
  const proEd = useEditable<any>(api.getProactivity)
  const saver = useSaver(async () => {
    // Only what this page edits. GET /api/config also carries the Access page's settings,
    // and sending them back put this tab's copy over whatever was saved there since it
    // loaded: an admin enabling the PIN on Access had it turned off again by a Behavior save
    // open in another tab.
    const {
      pin_actions: _pin, allowed_role_ids: _allow, blocked_role_ids: _block,
      member_portal_enabled: _portal, member_portal_show_persona: _portalPersona,
      remote_access_configured: _remote, gemini_tier: _tier,
      routing: _routing, routing_head: _routingHead, ...cfg
    } = configEd.data
    await api.putConfig({
      ...cfg,
      name_triggers: typeof cfg.name_triggers === 'string'
        ? cfg.name_triggers.split(',').map((s: string) => s.trim()).filter(Boolean)
        : cfg.name_triggers,
    })
    // Mark each half saved as its own request lands. Marking both at the end meant a failing
    // second PUT left the page reporting *everything* unsaved while the first half was
    // already live on the server — so the operator either re-sent settings that had applied,
    // or believed a change had been rolled back that hadn't.
    configEd.markSaved()
    try {
      await api.putProactivity(proEd.data)
    } catch (e: any) {
      throw new Error(`Engagement settings saved, but proactivity didn’t: ${e?.message || 'request failed'}`)
    }
    proEd.markSaved()
  })
  if (configEd.loading || !configEd.data || configEd.error) return <Loading of={configEd} what="behavior settings" />
  if (proEd.loading || !proEd.data) return <Loading of={proEd} what="proactivity settings" />
  const data = configEd.data
  const pro = proEd.data
  const set = (k: string, v: any) => configEd.setData({ ...data, [k]: v })
  const setP = (k: string, v: any) => proEd.setData({ ...pro, [k]: v })
  // `data.name_triggers` must stay an array, because `dirty` is a JSON compare against the
  // loaded baseline: writing the raw string back on the first keystroke changed the *type*,
  // so the page reported unsaved changes forever — even after retyping the identical value —
  // and the leave guard then fired on work identical to what was saved. That is exactly the
  // "training the operator to click Discard" failure the guard exists to prevent.
  //
  // The input still needs to hold the literal text, or typing "oli, " would lose the comma
  // the moment it round-tripped through the array. So: text here, array in the draft.
  const triggers = triggerText ?? (Array.isArray(data.name_triggers) ? data.name_triggers.join(', ') : (data.name_triggers ?? ''))
  // Automatic is model routing's: a model per message when routing is on (API keys page),
  // and the default model's chain when it's off.
  const modelOpts = [
    { value: 'auto', label: 'Automatic' },
    ...(models ?? []).map((m) => ({ value: m.name, label: `${m.name} — ${m.label}` })),
  ]
  // A server already pinned to a model the list leaves out (a -latest alias) keeps it shown.
  if (data.default_model && !modelOpts.some((o) => o.value === data.default_model)) {
    modelOpts.push({ value: data.default_model, label: data.default_model })
  }
  const headLabel = (models ?? []).find((m) => m.name === data.routing_head)?.label ?? data.routing_head
  const qh = pro.quiet_hours || {}
  const quietOn = 'start' in qh
  const setQuiet = (next: any) => setP('quiet_hours', next)

  return (
    <>
      <PageHead icon="behavior" title="Behavior" doc="behavior" sub={`How and when ${botName()} joins in.`} />
      <Section title="Engagement" hint={`When and where ${botName()} joins the conversation.`}>
        <Field label="Name triggers" desc={`Comma-separated and not case sensitive. Including one of these in a message addresses ${botName()}.`}>
          <Text
            value={triggers}
            onChange={(v) => { setTriggerText(v); set('name_triggers', v.split(',').map((t) => t.trim()).filter(Boolean)) }}
            placeholder="olisar, oli"
          />
        </Field>
        {/* A row's label names its switch, so the switches carry no text of their own — "Reply
            in DMs" beside "Answer direct messages" was one setting captioned twice. */}
        <Field label="Only when addressed" desc={`Detects and only responds when talking directly to ${botName()}, even when a name trigger is mentioned.`}>
          <Toggle value={data.name_requires_address} onChange={(v) => set('name_requires_address', v)} />
        </Field>
        <Field label="Reply in DMs"><Toggle value={data.reply_in_dms} onChange={(v) => set('reply_in_dms', v)} /></Field>
        <Field label="See other bots" desc={`Let other bots' messages into ${botName()}'s context, so it can follow what they post. It never replies to them. Chatty bots will crowd the context window.`}>
          <Toggle value={data.see_other_bots} onChange={(v) => set('see_other_bots', v)} />
        </Field>
        {/* `plain`: the body is a row of chips, not one control, so a <label for> here would
            point at nothing — which is exactly what it was doing. `.flabel` is the same
            treatment without the false promise. */}
        <Field plain label={`Don't let ${botName()} ping`}>
          <div className="choice-row">
            {MENTION_OPTS.map((o) => {
              const on = (data.blocked_mentions || []).includes(o.value)
              return (
                <label key={o.value} className={'choice' + (on ? ' on' : '')}>
                  <input
                    type="checkbox"
                    checked={on}
                    onChange={() => {
                      const cur = new Set<string>(data.blocked_mentions || [])
                      if (on) cur.delete(o.value); else cur.add(o.value)
                      set('blocked_mentions', [...cur])
                    }}
                  />
                  {o.label}
                </label>
              )
            })}
          </div>
        </Field>
      </Section>
      <Section title="Proactivity" hint={`When and how often ${botName()} chimes in unprompted.`}>
        {/* Not "Enabled": with the switch's own text gone, the row label is its whole name,
            and two switches called "Enabled" on one page can't be told apart by ear. */}
        {/* Eagerness no longer offers "off" (the switch is the off), but a server that saved
            it still has it. Show that as switched off with the picker on the backend's default,
            and keep both halves agreeing whichever one the operator touches first. */}
        <Field label="Speak up on its own">
          <Toggle
            value={pro.enabled && pro.level !== 'off'}
            onChange={(v) => proEd.setData({ ...pro, enabled: v, ...(v && pro.level === 'off' ? { level: 'low' } : {}) })}
          />
        </Field>
        <Field label="Eagerness">
          <Select
            value={pro.level === 'off' ? 'low' : pro.level}
            onChange={(v) => proEd.setData({ ...pro, level: v, ...(pro.level === 'off' ? { enabled: false } : {}) })}
            options={[
              { value: 'low', label: 'low — rare, high-confidence' },
              { value: 'med', label: 'medium — balanced' },
              { value: 'high', label: 'high — chatty' },
            ]}
          />
        </Field>
        <Field label="Confidence threshold" desc="How sure it has to be (0–1) before it speaks up.">
          <Num value={pro.confidence_threshold} onChange={(v) => setP('confidence_threshold', v)} min={0} max={1} step={0.05} def={0.7} />
        </Field>
        <Field label="Global cooldown (s)"><Num value={pro.global_cooldown_sec} onChange={(v) => setP('global_cooldown_sec', v)} min={0} unit="seconds" def={60} /></Field>
        <Field label="Channel cooldown (s)"><Num value={pro.channel_cooldown_sec} onChange={(v) => setP('channel_cooldown_sec', v)} min={0} unit="seconds" def={300} /></Field>
        <Field label="Max per hour"><Num value={pro.max_per_hour} onChange={(v) => setP('max_per_hour', v)} min={0} unit="messages" def={6} /></Field>
        <Field label="Quiet hours (UTC)" desc="Stay silent during these hours.">
          <Toggle value={quietOn} onChange={(v) => setQuiet(v ? { start: qh.start ?? 23, end: qh.end ?? 7 } : {})} />
        </Field>
        {quietOn && (
          // The stored value is UTC because the bot is; the operator is not. Doing that
          // subtraction in your head is the whole cost of this control.
          <Field plain label="Quiet window" desc={localQuiet(qh.start ?? 23, qh.end ?? 7)}>
            <div className="row">
              <Field label="From (hour)"><Num value={qh.start ?? 23} onChange={(v) => setQuiet({ ...qh, start: v })} min={0} max={23} /></Field>
              <Field label="To (hour)"><Num value={qh.end ?? 7} onChange={(v) => setQuiet({ ...qh, end: v })} min={0} max={23} /></Field>
            </div>
          </Field>
        )}
      </Section>
      <Section title="Passive reactions" hint={`When a reply would be overkill, ${botName()} can add an emoji reaction instead.`}>
        {/* Named for reactions, not repeated from the section above. "Confidence threshold",
            "Channel cooldown (s)" and "Max per hour" appeared identically in both groups, so
            six distinct settings had three accessible names between them — and a section
            title is not part of a field's name. */}
        <Field label="React with emoji"><Toggle value={pro.reaction_enabled} onChange={(v) => setP('reaction_enabled', v)} /></Field>
        <Field label="Reaction confidence threshold" desc="How sure it has to be (0–1) before it reacts.">
          <Num value={pro.reaction_threshold ?? 0} onChange={(v) => setP('reaction_threshold', v)} min={0} max={1} step={0.05} def={0} />
        </Field>
        <Field label="Reaction cooldown (s)"><Num value={pro.reaction_cooldown_sec} onChange={(v) => setP('reaction_cooldown_sec', v)} min={0} unit="seconds" def={60} /></Field>
        <Field label="Reactions per hour"><Num value={pro.reaction_max_per_hour} onChange={(v) => setP('reaction_max_per_hour', v)} min={0} unit="reactions" def={6} /></Field>
      </Section>
      <Section title="Model & tools">
        <Field
          label="Primary model"
          desc={modelsQ.error
            // The picker used to collapse to a single option holding the raw model id, with
            // nothing saying the model list had failed to load — the operator was left to
            // recall what the alternatives were.
            ? <>Couldn’t load the model list ({modelsQ.error}) — only the current setting is shown. <button className="linklike" onClick={() => modelsQ.reload()}>Try again</button></>
            : data.default_model !== 'auto'
              ? `If this model is rate limited, ${botName()} falls back to the next best one.`
              : data.routing
                ? 'Picks a model for each message.'
                : `Model routing is off under API keys, so this starts on ${headLabel}.`}
        >
          <Select value={data.default_model} onChange={(v) => set('default_model', v)} options={models?.length ? modelOpts : [{ value: data.default_model, label: data.default_model === 'auto' ? 'Automatic' : data.default_model }]} />
        </Field>
        {/* Google's search allowance is daily on a free key, and only on its Gemini 2.5
            models, and monthly on a billed one, so the cap follows the key. */}
        <Field
          label="Web search"
          desc={data.gemini_tier === 'paid'
            ? `Let ${botName()} look things up on the web. Google includes 5,000 searches a month, then charges $14 per 1,000.`
            : `Let ${botName()} look things up on the web. On a free key, Google allows 500 searches a day across all your servers, on its older Gemini 2.5 models.`}
        >
          <Toggle value={data.grounding_enabled} onChange={(v) => set('grounding_enabled', v)} />
        </Field>
        {data.gemini_tier === 'paid' ? (
          <Field label="Web searches per month" desc={`The most lookups ${botName()} will run for this server in a month.`}>
            <Num value={data.grounding_monthly_cap} onChange={(v) => set('grounding_monthly_cap', v)} min={0} unit="searches / month" def={3000} />
          </Field>
        ) : (
          <Field label="Web searches per day" desc={`The most lookups ${botName()} will run for this server in a day.`}>
            <Num value={data.grounding_daily_cap} onChange={(v) => set('grounding_daily_cap', v)} min={0} unit="searches / day" def={100} />
          </Field>
        )}
        <Field label="Status & voice awareness" desc={`Let ${botName()} check a member's live status/activity and who's in voice. Requires the Presence Intent permission in the Discord Developer Portal.`}>
          <Toggle value={data.presence_tools_enabled} onChange={(v) => set('presence_tools_enabled', v)} />
        </Field>
        <Field label="Silent acknowledgments" desc={`Let ${botName()} react to a message instead of replying.`}>
          <Toggle value={data.silent_acks_enabled} onChange={(v) => set('silent_acks_enabled', v)} />
        </Field>
      </Section>
      <Section title="Memory & summaries">
        <Field label="Context window (messages)" desc={`How many recent messages ${botName()} keeps in view when replying. Higher follows longer conversations but costs more tokens.`}>
          <Num value={data.context_message_limit} onChange={(v) => set('context_message_limit', v)} min={3} max={100} unit="messages" def={12} />
        </Field>
        {/* Three thresholds that are quota trade-offs, not everyday settings — the sane
            default is the right answer until the free tier starts biting. Folded away so
            the page opens with the one memory control an operator actually reaches for. */}
        <Disclosure summary="Tuning thresholds">
          <Field label="Summary token threshold" desc="Roll a channel up into a summary once it gathers this many new tokens. Lower summarizes more often and costs more quota.">
            <Num value={data.summary_token_threshold} onChange={(v) => set('summary_token_threshold', v)} min={500} step={500} unit="tokens" def={4000} />
          </Field>
          <Field label="Glossary mine threshold" desc="Mine the server glossary for new facts after this many new tokens.">
            <Num value={data.glossary_mine_token_threshold} onChange={(v) => set('glossary_mine_token_threshold', v)} min={300} step={250} unit="tokens" def={1500} />
          </Field>
          <Field label="Persona rebuild (messages)" desc="Rebuild a member's persona after this many new messages from them.">
            <Num value={data.user_persona_msg_threshold} onChange={(v) => set('user_persona_msg_threshold', v)} min={5} unit="messages" def={15} />
          </Field>
        </Disclosure>
      </Section>
      <SaveDock
        dirty={configEd.dirty || proEd.dirty}
        saver={saver}
        onReset={() => { configEd.reset(); proEd.reset() }}
        onUndo={() => {
          // Two resources save together here, so both go back together.
          const c = configEd.previous(); const pr = proEd.previous()
          if (c == null && pr == null) return
          if (c != null) configEd.setData(c)
          if (pr != null) proEd.setData(pr)
          setTimeout(() => saver.run(), 0)
        }}
      />
    </>
  )
}
