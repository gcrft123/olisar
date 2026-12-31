// Knowledge: the search index, the knowledge base and the glossary.

import React, { useState } from 'react'
import { api } from '../api'
import { botName } from '../botname'
import { Icon } from '../icons'
import { confirmDialog, toast } from '../overlays'
import { ReplaySection } from '../replay-entry'
import {
  Badge, Field, Num, SaveBar, ScrollFade, Section, Select, Spinner, Stack, Text, serverDate,
  useAsync, usePoll, useSaver, type BadgeGlyph, type BadgeTone,
} from '../ui'
import { ActivityCard } from './activity-card'
import { PageHead, Loading } from './page-parts'

// The server-wide message search index: a re-index action and per-channel backfill
// progress. Polls while any channel is still queued/indexing.
function SearchIndexCard() {
  const [data, setData] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  // Poll fast while a backfill is in flight, then once a minute — a settled index doesn't
  // change on its own, and this used to hit the backend every 3.5s for the life of the page.
  const working = !data || !!data.running || (data.channels || []).some((c: any) => c.status !== 'done')
  const poll = usePoll(() => api.reindexStatus().then(setData), working ? 3500 : 60000)
  const start = async () => {
    setBusy(true)
    try { await api.reindex(); setData(await api.reindexStatus()) }
    catch (e: any) { toast(e?.message || 'Couldn’t start re-indexing', 'danger') }
    finally { setBusy(false) }
  }
  const clear = async () => {
    if (!(await confirmDialog({
      title: 'Clear search index?',
      message: 'New messages will still be indexed as they arrive, and "Re-index all" rebuilds the history.',
      confirmLabel: 'Clear index',
      tone: 'danger',
      requirePhrase: { phrase: 'clear index' },
    }))) return
    setBusy(true)
    try { await api.clearIndex(); setData(await api.reindexStatus()); toast('Search index cleared', 'neutral') }
    catch (e: any) { toast(e?.message || 'Couldn’t clear the index', 'danger') }
    finally { setBusy(false) }
  }
  const pct = data && data.total ? Math.round((data.done / data.total) * 100) : 0
  // Active (queued/indexing) first, then done — channels stay listed with their count.
  const rank: Record<string, number> = { indexing: 0, queued: 1, done: 2 }
  const channels = [...(data?.channels || [])].sort(
    (a: any, b: any) => (rank[a.status] - rank[b.status]) || (b.indexed - a.indexed)
  )
  return (
    <Section title="Message search index" hint={`Lets ${botName()} search back through your server's history.`}>
      {!data ? (poll.stale
        ? <div className="callout warning"><span className="ic"><Icon.warn size={17} weight="Bold" /></span>
            <div className="callout-body">Can’t reach the bot, so the index status is unknown. Nothing has been lost — this card resumes when the connection does.</div>
          </div>
        : <Spinner label="Reading the index…" />) : (
        <>
          {/* Staleness was only surfaced *before* the first payload, so once numbers had
              arrived a dead backend froze a running backfill at its last reading with no
              marker — a dead poll rendering as an idle one, which DESIGN.md names outright.
              After first load the card keeps its figures (they were true once) and says so. */}
          {poll.stale && (
            <div className="callout warning" role="status">
              <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
              <div className="callout-body">Can’t reach the bot. These are the last figures it reported, not the current ones.</div>
            </div>
          )}
          <div className="reindex-top">
            <div className="reindex-stat">
              {/* `done / total` is BACKFILL progress, not what the index holds — so with no
                  backfill running it read "0 / 0 channels indexed · 128,431 messages",
                  which says both nothing and everything is indexed. Two different facts;
                  only show the progress one while there is progress to report.
                  Coerced rather than read straight: a drifted payload used to throw here
                  and take the whole page to the error boundary. */}
              {Number(data.total ?? 0) > 0 ? (
                <>
                  <b>{data.done ?? 0}</b> / {data.total} channels backfilled
                  <span className="rx-dim"> · {Number(data.indexed_messages ?? 0).toLocaleString()} messages searchable</span>
                </>
              ) : (
                <>
                  <b>{Number(data.indexed_messages ?? 0).toLocaleString()}</b> messages searchable
                  <span className="rx-dim"> · new posts are indexed as they arrive</span>
                </>
              )}
            </div>
            <div className="reindex-actions">
              {/* Not primary: a heavy background job shouldn't be the brightest thing on a
                  page, least of all sitting beside a destructive action. */}
              <button onClick={start} disabled={busy}>
                <Icon.refresh size={14} /> {busy ? 'Working…' : 'Re-index all'}
              </button>
              {/* Labelled, not an icon: this clears every indexed message in the server.
                  It had the widest blast radius on the page and the smallest affordance,
                  two pixels from a benign "Re-index all". */}
              <button className="danger" onClick={clear} disabled={busy || !data.indexed_messages}>
                <Icon.trash size={15} /> Clear index
              </button>
            </div>
          </div>
          {/* The overall bar only while there's work in flight; hidden once complete. */}
          {data.running && (
            <div className="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}
              aria-label="Channels indexed">
              <div className="progress-fill" style={{ '--fill': `${pct}%` } as React.CSSProperties} />
            </div>
          )}
          {channels.length > 0 && (
            <div className="reindex-list">
              {channels.map((c: any) => (
                <div className="reindex-row" key={c.channel_id}>
                  <span className="rx-name">{c.kind === 'dm' ? c.name : '#' + c.name}</span>
                  <span className="rx-count">{c.indexed.toLocaleString()}<span className="rx-dim"> msgs</span></span>
                  {c.status === 'done'
                    ? <Badge tone="success" icon="check-circle">Indexed</Badge>
                    : c.status === 'indexing'
                      ? <Badge tone="info" busy>Indexing…</Badge>
                      : <Badge icon="menu-dots-circle">Queued</Badge>}
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </Section>
  )
}

// Erasing everything Olisar has learned is per-*server* destruction, and it used to sit in
// the per-install Settings modal with no server named anywhere on screen. It now lives under
// the glossary and the search index it wipes — and names the server in the dialog, which the
// modal structurally could not do.
function ClearMemoryCard({ serverName }: { serverName?: string }) {
  const [busy, setBusy] = useState(false)
  const clearMemory = async () => {
    const ok = await confirmDialog({
      tone: 'danger',
      title: serverName ? `Clear ${botName()}'s memory of ${serverName}?` : 'Clear memory',
      message: (
        <>
          This erases everything {botName()} has learned about this server: conversation memory, summaries, the
          search index, remembered facts, the glossary, its read on each member, memory replays, and the knowledge base. Its persona, behavior, channel modes, and command replies are kept.{' '}
          <strong style={{ color: 'var(--danger)' }}>This can't be undone.</strong>
        </>
      ),
      // The server's own name, not a generic phrase. DESIGN.md says it outright: a typed
      // phrase "cannot prove the operator has the right server selected — that is the
      // mistake the modal structurally cannot catch." `clear olisar memory` is the same
      // five words for every server on the install, so it proves intent but not aim. On a
      // phone the switcher is inside a closed drawer, so the name may be the only thing on
      // screen identifying the target.
      requirePhrase: serverName
        ? { phrase: serverName, placeholder: `Type ${serverName} to confirm` }
        : { phrase: 'clear olisar memory' },
      confirmLabel: 'Clear memory',
    })
    if (!ok) return
    setBusy(true)
    try {
      const r = await api.clearMemory()
      const c = (r && r.counts) || {}
      toast(`Memory cleared. Forgot ${c.messages ?? 0} messages, ${c.facts ?? 0} facts, ${c.profiles ?? 0} member profiles, and ${c.knowledge ?? 0} knowledge sources.`, 'success')
    } catch (e: any) {
      toast(e?.message || 'Couldn’t clear memory', 'danger')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Section tone="danger" title="Danger zone">
      <Field
        plain
        label="Clear memory"
        desc={`Erases everything on this page and everything ${botName()} remembers about this server — the glossary, the search index, memory replays, and its read on each member. Persona, behavior, channel modes and command replies are kept. This can't be undone.`}
      >
        <button className="danger" onClick={clearMemory} disabled={busy}>
          {busy ? <><span className="spinner" /> Clearing…</> : 'Clear memory'}
        </button>
      </Field>
    </Section>
  )
}

// `operator` gates the Activity log: it covers every server on the install, so the API
// only answers the operator (api/routers/audit.py), the same reason Settings leaves it out
// for anyone else.
export function Knowledge({ serverName, operator }: { serverName?: string; operator?: boolean } = {}) {
  const kb = useAsync<any[]>(api.getKnowledge)
  const { data, loading, reload } = kb
  // A crawl walks pending -> crawling -> chunking -> ready, and this list fetched once. A
  // multi-minute ingest sat frozen on its first badge, looking stalled. Watch only while
  // something is actually moving, then stop.
  const ingesting = (data ?? []).some((r: any) => SOURCE_BUSY.has(r.status))
  usePoll(kb.refresh, 4000, ingesting)
  const [type, setType] = useState('url')
  const [uri, setUri] = useState('')
  const [depth, setDepth] = useState(1)
  const [maxPages, setMaxPages] = useState(25)
  const [refresh, setRefresh] = useState(0)
  const adder = useSaver(async () => {
    await api.addSource({ type, uri, crawl_depth: depth, max_pages: maxPages, refresh_hours: refresh })
    setUri('')
    reload()
  })

  // The sources list applies immediately — Add and Remove already do, and there is no save
  // bar on this card to hold a draft in. Each action leaves a receipt instead.
  const setSchedule = async (s: any, hours: number) => {
    try {
      await api.setSourceSchedule(s.id, hours)
      toast(
        hours ? `Set to re-read ${cadenceLabel(hours).toLowerCase()}.` : 'Automatic re-reading turned off.',
        'success',
      )
      reload()
    } catch (e: any) {
      toast(e?.message || 'Couldn’t change the schedule', 'danger')
    }
  }
  const readNow = async (s: any) => {
    try {
      await api.refreshSource(s.id)
      toast(`Queued — ${botName()} is reading it again.`, 'success')
      reload()
    } catch (e: any) {
      toast(e?.message || 'Couldn’t queue the read', 'danger')
    }
  }

  const factsQ = useAsync<any[]>(api.getFacts)
  const { data: facts, loading: lf, reload: reloadFacts } = factsQ
  const [subject, setSubject] = useState('')
  const [fact, setFact] = useState('')
  const factAdder = useSaver(async () => {
    await api.addFact({ subject: subject.trim() || null, fact })
    setSubject(''); setFact('')
    reloadFacts()
  })
  const [mining, setMining] = useState('')
  const mine = async (mode: 'memory' | 'index') => {
    setMining(mode)
    try {
      const r: any = mode === 'memory' ? await api.mineFacts() : await api.deepMineFacts()
      const where = mode === 'memory' ? 'memory' : 'the search index'
      const n = r.added || 0
      let msg = n ? `Learned ${n} new fact${n === 1 ? '' : 's'} from ${where}.` : `No new facts found in ${where}.`
      if (mode === 'memory' && r.remaining) msg += ` ${r.remaining} message${r.remaining === 1 ? '' : 's'} left. Mine again to continue.`
      toast(msg, n ? 'success' : 'neutral')
      reloadFacts()
    } catch (e: any) {
      toast(e?.message || 'Mining failed', 'danger')
    } finally {
      setMining('')
    }
  }

  if ((loading && !data) || (kb.error && !data)) return <Loading of={kb} what="the knowledge base" />
  if (lf) return <Spinner />
  const rows = data ?? []
  const factRows = facts ?? []
  return (
    <>
      <PageHead icon="knowledge" title="Knowledge" doc="knowledge" sub={`What you've taught ${botName()}. The knowledge base holds pages and documents it can look things up in and the glossary holds short facts about your server.`} />
      {/* Full width, above the split: this is a fact about the whole server, not a sibling
          of the two editors below it, and as a lone card in a column it left ~900px of
          empty track beside them. */}
      <SearchIndexCard />
      <ReplaySection />
      <Section title="Knowledge base" hint={`A webpage or a crawled site ${botName()} can reference. Upload documents via /olisar learn-doc in Discord.`}>
        {/* A compose form, not a list of settings: type and URL are one entry, so they keep
            their labels above and sit side by side. */}
        <Stack>
        <div className="compose">
        <div className="row">
          <Field label="Type"><Select value={type} onChange={setType} options={[{ value: 'url', label: 'single page' }, { value: 'website', label: 'crawl a website' }]} /></Field>
          <Field label="URL"><Text value={uri} onChange={setUri} placeholder="https://…" /></Field>
        </div>
        {type === 'website' && (
          <div className="row">
            <Field label="Crawl depth (0–3)"><Num value={depth} onChange={setDepth} min={0} max={3} /></Field>
            <Field label="Max pages"><Num value={maxPages} onChange={setMaxPages} min={1} max={100} unit="pages" def={25} /></Field>
          </div>
        )}
        <Field label="Re-read">
          <Select value={String(refresh)} options={refreshOptions(refresh)} onChange={(v) => setRefresh(Number(v))} />
        </Field>
        <SaveBar saver={adder} label="Add & ingest" variant="secondary" />
        </div>
        </Stack>
        <div className="settings-subhead">Sources ({rows.length})</div>
        {rows.length === 0 && <div className="empty">Nothing yet.</div>}
        {rows.length > 0 && <ScrollFade rows={4} className="source-list">{rows.map((s) => (
          // Stacked for every source now, not just failed ones. A failed row already carried
          // the most text and the least room — badge + Retry + Remove squeezed the identifier
          // to 165px — and the schedule control takes another 168px from the same line. In a
          // two-column layout the row's fixed children add up to more than the 331px track,
          // which drove `.grow` to *zero* and pushed the buttons outside the card. Identifier
          // on its own line, controls underneath, at every width.
          <div className="list-row stacked" key={s.id}>
            <div className="grow">
              {/* Status beside the name, and only when there's something to say: a Ready chip on
                  every settled source was a column of identical green pills. */}
              <div className="source-head">
                <div className="title" title={s.title || s.uri}>{s.title || s.uri}</div>
                {s.status !== 'ready' && <span className="source-chip"><SourceBadge status={s.status} /></span>}
              </div>
              <div className="meta">{sourceMeta(s)}</div>
              {s.error && <div className="meta-warn"><Icon.warn size={13} weight="Bold" /> {s.error}</div>}
            </div>
            {/* A document is a file in your own data dir — it can't change upstream, so it
                gets no schedule rather than a control that would never be right to use. */}
            {s.can_refresh !== false && (
              <div className="kb-ctl">
                <Select
                  value={String(s.refresh_hours ?? 0)}
                  options={refreshOptions(s.refresh_hours ?? 0)}
                  ariaLabel={`How often to re-read ${s.title || s.uri}`}
                  onChange={(v) => setSchedule(s, Number(v))}
                />
              </div>
            )}
            {/* One button for both jobs. This used to be Retry-on-error only, and it called
                addSource — which inserts a *new* row, so a retry left the failed source
                sitting there and added a duplicate beside it. Re-queuing the row in place is
                what it always meant, and it is equally the right action for a Ready source
                the operator wants read again now. */}
            <button
              disabled={SOURCE_BUSY.has(s.status)}
              aria-label={`Read ${s.title || s.uri} again now`}
              onClick={() => readNow(s)}
            >
              <Icon.refresh size={15} /> {s.status === 'error' ? 'Retry' : 'Refresh'}
            </button>
            <button className="danger" aria-label={`Remove ${s.title || s.uri}`} onClick={async () => {
              // Removing a source drops every passage Olisar read out of it. Re-adding means
              // re-crawling and re-reading against the free quota, so this is not a cheap undo.
              if (!(await confirmDialog({
                title: `Remove ${s.title || s.uri}?`,
                message: <>{botName()} forgets {s.chunks ? <><strong>{s.chunks}</strong> passages</> : 'everything'} it read from this source. Re-adding it means reading the whole thing again.</>,
                confirmLabel: 'Remove source',
                tone: 'danger',
              }))) return
              await api.deleteSource(s.id); reload()
            }}>
              <Icon.trash size={15} /> Remove
            </button>
          </div>
        ))}</ScrollFade>}
      </Section>
      <Section title="Glossary" hint={`Short facts ${botName()} carries into every reply: your abbreviations, in-jokes, and who's who. It also picks these up on its own as channels stay active.`}>
        <Stack>
        <div className="compose">
        <div className="row">
          <Field label="Subject"><Text value={subject} onChange={setSubject} placeholder="MN" /></Field>
          <div style={{ flex: 3 }}>
            <Field label="Fact"><Text value={fact} onChange={setFact} placeholder="MN is Movie Night, our Friday watch-party in #cinema" /></Field>
          </div>
        </div>
        <SaveBar saver={factAdder} label="Add fact" variant="secondary" />
        </div>
        </Stack>
        <div className="settings-subhead">Mine for facts</div>
        <div className="btn-row">
          <button onClick={() => mine('memory')} disabled={!!mining}>
            <Icon.bolt size={15} /> {mining === 'memory' ? 'Mining…' : 'Mine from memory'}
          </button>
          <button onClick={() => mine('index')} disabled={!!mining}>
            <Icon.search size={15} /> {mining === 'index' ? 'Mining…' : 'Deep mine from index'}
          </button>
        </div>
        <div className="settings-subhead">Glossary ({factRows.length})</div>
        {factsQ.error ? (
          <Loading of={factsQ} what="the glossary" />
        ) : factRows.length === 0 ? (
          <div className="empty">Nothing learned yet. {botName()} fills this in as it summarizes active channels, or add the first fact above.</div>
        ) : null}
        {factRows.length > 0 && <ScrollFade rows={8} className="fact-list">{factRows.map((f) => (
          <div className="list-row" key={f.id}>
            <div className="grow">
              <div className="title" data-tip={f.fact}>{f.fact}</div>
              <div className="meta">
                {f.subject && <span className="tag">{f.subject}</span>}
                {f.mentions > 1 ? `seen ${f.mentions}×` : 'seen once'}
              </div>
            </div>
            <button className="danger" aria-label={`Delete the fact “${(f.subject || f.fact).slice(0, 40)}”`} onClick={async () => {
              if (!(await confirmDialog({
                title: `Delete “${(f.subject || f.fact).slice(0, 48)}”?`,
                message: <>“{f.fact}” — {botName()} stops carrying this into replies. It may mine it again later if it comes up in conversation.</>,
                confirmLabel: 'Delete fact',
                tone: 'danger',
              }))) return
              await api.deleteFact(f.id); reloadFacts()
            }}>
              <Icon.trash size={15} /> Delete
            </button>
          </div>
        ))}</ScrollFade>}
      </Section>
      {operator && <ActivityCard />}
      <ClearMemoryCard serverName={serverName} />
    </>
  )
}

// Badge text is written in the case it renders (the stylesheet no longer capitalizes),
// and these two come off the API as lowercase enum values.
const SOURCE_STATUS: Record<string, BadgeGlyph & { label: string; tone: BadgeTone }> = {
  pending: { label: 'Queued', tone: 'neutral', icon: 'menu-dots-circle' },
  crawling: { label: 'Reading', tone: 'info', busy: true },
  chunking: { label: 'Indexing', tone: 'info', busy: true },
  error: { label: 'Error', tone: 'danger', icon: 'close-circle' },
}
function SourceBadge({ status }: { status: string }) {
  const c = SOURCE_STATUS[status]
  if (!c) return <Badge icon="minus-circle">{status}</Badge>
  const { label, ...chip } = c
  return <Badge {...chip}>{label}</Badge>
}
/** Statuses the backend will still move on its own — worth watching. */
const SOURCE_BUSY = new Set(['pending', 'crawling', 'chunking'])

// How often a source re-reads itself, in hours. A ladder rather than a free number box: the
// real cadences an operator wants span hourly to monthly, and one glanceable control per row
// beats a number and a unit picker on a list you mostly read rather than edit.
const REFRESH_CHOICES: { value: number; label: string }[] = [
  { value: 0, label: 'Never' },
  { value: 1, label: 'Every hour' },
  { value: 6, label: 'Every 6 hours' },
  { value: 12, label: 'Every 12 hours' },
  { value: 24, label: 'Daily' },
  { value: 72, label: 'Every 3 days' },
  { value: 168, label: 'Weekly' },
  { value: 336, label: 'Every 2 weeks' },
  { value: 720, label: 'Monthly' },
]

function cadenceLabel(hours: number): string {
  const known = REFRESH_CHOICES.find((c) => c.value === hours)
  if (known) return known.label
  if (hours % 168 === 0) return `Every ${hours / 168} weeks`
  if (hours % 24 === 0) return `Every ${hours / 24} days`
  return `Every ${hours} hours`
}

// The API takes any interval from 1 to 8760 hours, so a schedule set by an extension or a
// direct call can land off this ladder. Show it as what it is instead of snapping to the
// nearest option — a select that silently rewrites a value the operator never touched is
// worse than one with an odd entry in it.
function refreshOptions(current: number): { value: string; label: string }[] {
  const values = REFRESH_CHOICES.map((c) => c.value)
  // Slotted in by length, not appended: an odd 5-hour schedule listed after "Monthly" reads
  // as a separate kind of thing rather than as one more point on the same scale.
  if (!values.includes(current)) values.push(current)
  return values.sort((a, b) => a - b).map((v) => ({ value: String(v), label: cadenceLabel(v) }))
}

/** A duration in the coarsest unit that still reads precisely. */
function span(ms: number): string {
  const mins = Math.round(ms / 60000)
  if (mins < 1) return 'less than a minute'
  if (mins < 60) return `${mins} minute${mins === 1 ? '' : 's'}`
  const hours = Math.round(mins / 60)
  if (hours < 48) return `${hours} hour${hours === 1 ? '' : 's'}`
  return `${Math.round(hours / 24)} days`
}

// The identifier line under a source: what it is, how much of it Olisar holds, and — the
// question a schedule creates — whether the thing is actually running.
function sourceMeta(s: any): string {
  const bits = [String(s.type), `${s.chunks} chunks`]
  const checked = s.last_checked_at ? serverDate(s.last_checked_at).getTime() : NaN
  if (Number.isFinite(checked)) bits.push(`checked ${span(Date.now() - checked)} ago`)
  const next = s.refresh_hours > 0 && s.next_refresh_at ? serverDate(s.next_refresh_at).getTime() : NaN
  if (Number.isFinite(next)) {
    const due = next - Date.now()
    bits.push(due <= 0 ? 'next read due' : `next read in ${span(due)}`)
  }
  return bits.join(' · ')
}
