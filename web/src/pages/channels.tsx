import { useState } from 'react'
import { api } from '../api'
import { botName } from '../botname'
import { Icon } from '../icons'
import { confirmDialog, toast } from '../overlays'
import { SaveDock, Section, Select, Text, useAsync, useEditable, useSaver } from '../ui'
import { PageHead, undoOf, Loading } from './page-parts'

const MODE_OPTS = [
  { value: 'off', label: 'off — ignore' },
  { value: 'memory', label: 'memory — read only' },
  { value: 'respond', label: 'respond — talk only' },
  { value: 'both', label: 'both — read & talk' },
  { value: 'resource', label: 'resource — reference context' },
  { value: 'feed', label: 'feed — last 3, no summary' },
]

const INDEX_OPTS = [
  { value: 'on', label: 'indexed' },
  { value: 'off', label: 'not indexed' },
]

// What a row's settings actually mean, in a sentence, derived from the two controls beside
// it. The mode legend answers this once at the top of the page and then scrolls out of
// view; this answers it per channel, where the decision is made. `proactive` is whether the
// bot speaks up on its own at all: switched on *and* at a level other than off, which is how
// the bot reads it (bot/cogs/proactive.py) and how Behavior shows it.
function channelEffect(mode: string, indexed: boolean, proactive: boolean): string {
  if (mode === 'off') return 'Ignored entirely.'
  const parts: string[] = []
  if (mode === 'memory') parts.push('Reads and remembers')
  else if (mode === 'respond') parts.push('Replies when addressed')
  else if (mode === 'both') parts.push('Reads, remembers and replies when addressed')
  else if (mode === 'resource') parts.push('Carried as reference in every reply')
  else if (mode === 'feed') parts.push('Remembers the last 3 messages')
  // Only `both` can chime in: bot/cogs/proactive.py judges the latest stored message, and
  // `respond` doesn't store any, so it never has one to answer.
  if (proactive && mode === 'both') parts.push('may chime in unprompted')
  parts.push(indexed ? 'searchable' : 'not searchable')
  return parts.join(' · ') + '.'
}

// The API returns channels already ordered by Discord `position`, and Discord keeps a
// category's channels contiguous within that order — so walking runs of equal `category`
// reproduces the real tree without needing a category id, and degrades correctly through
// the two serializer fallbacks that emit `category: ""`.
function groupByCategory(rows: any[]): { category: string; rows: any[] }[] {
  const groups: { category: string; rows: any[] }[] = []
  for (const c of rows) {
    const cat = c.category || ''
    const last = groups[groups.length - 1]
    if (last && last.category === cat) last.rows.push(c)
    else groups.push({ category: cat, rows: [c] })
  }
  return groups
}

export function Channels() {
  const ed = useEditable<any[]>(api.getChannels)
  const { data: pro } = useAsync<any>(api.getProactivity)
  const [q, setQ] = useState('')
  const saver = useSaver(async () => {
    // One patch per changed row carrying both fields, and rows in parallel. Retuning 30
    // channels used to be 60 requests awaited one after another behind a single Save.
    const origById = new Map((ed.baseline() ?? []).map((c: any) => [c.channel_id, c]))
    const changed = (ed.data ?? []).flatMap((c) => {
      const o = origById.get(c.channel_id)
      if (!o) return []
      const patch: any = { channel_id: c.channel_id }
      if (c.mode !== o.mode) patch.mode = c.mode
      if (c.indexed !== o.indexed) patch.indexed = c.indexed
      return Object.keys(patch).length > 1 ? [patch] : []
    })
    await Promise.all(changed.map((patch) => api.putChannel(patch)))
    ed.markSaved()
  })
  const patchRow = (id: number, patch: any) =>
    ed.setData((prev: any[] | null) => (prev ?? []).map((c) => (c.channel_id === id ? { ...c, ...patch } : c)))
  if (ed.loading || ed.error) return <Loading of={ed} what="the channel list" />
  const rows = ed.data ?? []
  const configured = rows.filter((c) => c.mode !== 'off').length
  const term = q.trim().toLowerCase()
  const shown = term ? rows.filter((c) => (c.name || c.channel_id).toLowerCase().includes(term)) : rows
  // Every channel starts off, so a server Olisar just joined ignores everyone who talks to it
  // until one is set to speak. Read from what's saved: that's what the bot is doing now.
  const speaks = (ed.baseline() ?? []).some((c: any) => c.mode === 'respond' || c.mode === 'both')

  return (
    <>
      <PageHead icon="channels" title="Channels" doc="channels" sub={`Customize how ${botName()} treats each of your channels.`} />
      {rows.length > 0 && !speaks && (
        <div className="callout warning">
          <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
          <div className="callout-body">
            {botName()} doesn’t reply in any channel yet. Set at least one to <b>respond</b> or <b>both</b>, then save.
          </div>
        </div>
      )}
      <Section stacked title="What the modes mean">
        <div className="mode-legend">
          <div><span className="tag">memory</span> reads &amp; remembers; doesn't speak </div>
          <div><span className="tag">respond</span> speaks; doesn't read or remember</div>
          <div><span className="tag">both</span> reads, remembers &amp; speaks</div>
          <div><span className="tag">resource</span> durable reference content {botName()} always carries (e.g. #rules, #roles-list)</div>
          <div><span className="tag">feed</span> remembers just the last 3 messages without summaries; doesn't speak (e.g. #announcements, #game-news)</div>
          <div><span className="tag">off</span> ignored entirely</div>
        </div>
        <div className="section-note">Indexing is separate from the mode: it decides whether a channel's messages can be found by search. Turning it off also wipes what's already been indexed there.</div>
      </Section>
      {/* "Channels — 9 configured" over ten rows left the reader counting: is 9 the total,
          or the subset that isn't off? Say both numbers, and say which is which. */}
      <Section stacked title={`Channels — ${configured} of ${rows.length} active`}>
        {rows.length === 0 ? (
          <div className="empty">No channels synced yet. The bot populates this list shortly after it starts; you can also run <code>/olisar watch</code> in a channel.</div>
        ) : (
          <>
            <Text value={q} onChange={setQ} placeholder="Filter channels…" ariaLabel="Filter channels" />
            <div className="chan-list">
            {groupByCategory(shown).map((g) => (
              <div className="chan-group" key={g.category || '__none'}>
                {/* Setting a mode on ten channels was ten identical decisions with no way to
                    express "this whole category behaves the same" — which is how operators
                    actually think about a Discord server. Applies to the rows currently
                    shown, so it respects the filter above. */}
                <div className="chan-cat-row">
                  <div className="chan-cat">{g.category || 'No category'}</div>
                  {/* In the rows' own .chan-ctl boxes, so each lines up with the column it sets. */}
                  <div className="chan-ctl mode">
                  <Select
                    className="chan-bulk"
                    value=""
                    options={[{ value: '', label: `Set all ${g.rows.length}…` }, ...MODE_OPTS]}
                    ariaLabel={`Set the mode for ${g.rows.length === 1 ? 'the 1 channel' : `all ${g.rows.length} channels`} in ${g.category || 'no category'}`}
                    onChange={(v) => {
                      if (!v) return
                      g.rows.forEach((c: any) => patchRow(c.channel_id, { mode: v }))
                      // A receipt. Changing four rows from one control and saying nothing
                      // leaves the operator to verify it by eye — and the label resets, so
                      // the control itself doesn't record what it did either.
                      const label = MODE_OPTS.find((o) => o.value === v)?.label ?? v
                      toast(
                        `${g.rows.length} channel${g.rows.length === 1 ? '' : 's'} in ${g.category || 'no category'} set to ${label}. Save to apply.`,
                        'neutral',
                      )
                    }}
                  />
                  </div>
                  {/* Indexing had no bulk equivalent, so turning it off across a thirty-channel
                      category was thirty dropdowns *and* thirty confirm dialogs — the erase is
                      per channel, but the decision is one decision. Asked once, for the set. */}
                  <div className="chan-ctl index">
                  <Select
                    className="chan-bulk"
                    value=""
                    options={[{ value: '', label: 'Index all…' }, ...INDEX_OPTS]}
                    ariaLabel={`Set search indexing for ${g.rows.length === 1 ? 'the 1 channel' : `all ${g.rows.length} channels`} in ${g.category || 'no category'}`}
                    onChange={async (v) => {
                      if (!v) return
                      const turningOff = v === 'off'
                      const affected = g.rows.filter((c: any) => (c.indexed === false ? 'off' : 'on') !== v)
                      if (!affected.length) return
                      if (turningOff && !(await confirmDialog({
                        title: `Stop indexing ${affected.length} channel${affected.length === 1 ? '' : 's'}?`,
                        message: <>When you save, this <strong>erases what's already indexed</strong> for {affected.length === 1 ? 'that channel' : 'those channels'} and their threads. Nothing changes until you save — Reset still undoes it.</>,
                        confirmLabel: 'Set to not indexed',
                        tone: 'danger',
                      }))) return
                      affected.forEach((c: any) => patchRow(c.channel_id, { indexed: v === 'on' }))
                      toast(
                        `${affected.length} channel${affected.length === 1 ? '' : 's'} in ${g.category || 'no category'} set to ${turningOff ? 'not indexed' : 'indexed'}. Save to apply.`,
                        'neutral',
                      )
                    }}
                  />
                  </div>
                </div>
                {g.rows.map((c) => (
                  <div className="list-row" key={c.channel_id}>
                    <div className="grow">
                      <div className="title">#{c.name} {c.kind === 'forum' && <span className="tag">forum</span>}</div>
                      <div className="meta">{channelEffect(c.mode, c.indexed !== false, !!pro?.enabled && pro.level !== 'off')}</div>
                    </div>
                    <div className="chan-ctl mode">
                      <Select value={c.mode} options={MODE_OPTS} onChange={(v) => patchRow(c.channel_id, { mode: v })}
                        ariaLabel={`Mode for #${c.name}`} />
                    </div>
                    <div className="chan-ctl index">
                      <Select
                        value={c.indexed === false ? 'off' : 'on'}
                        options={INDEX_OPTS}
                        ariaLabel={`Search indexing for #${c.name}`}
                        // Turning indexing off doesn't just stop future indexing — it wipes
                        // what this channel already has, threads included. That is a delete
                        // hidden inside a dropdown, so it asks first.
                        onChange={async (v) => {
                          if (v === 'off' && c.indexed !== false) {
                            if (!(await confirmDialog({
                              title: `Stop indexing #${c.name}?`,
                              message: <>When you save, this <strong>erases what's already indexed</strong> for this channel and its threads, so those messages stop turning up in search. Nothing changes until you save — Reset still undoes it. Turning indexing back on reads the history back in.</>,
                              confirmLabel: 'Set to off',
                              tone: 'danger',
                            }))) return
                          }
                          patchRow(c.channel_id, { indexed: v === 'on' })
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            ))}
            </div>
            {shown.length === 0 && <div className="empty">No channels match “{q}”.</div>}
          </>
        )}
      </Section>
      <SaveDock dirty={ed.dirty} saver={saver} onReset={ed.reset} onUndo={undoOf(ed, saver)} />
    </>
  )
}
