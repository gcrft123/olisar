// How the console reaches the memory replay: the Knowledge page's section, and the host that
// opens it. The replay itself (replay.tsx and its scene) loads when it's first opened.
import { useEffect, useState, type ComponentType } from 'react'
import { api } from './api'
import { botName } from './botname'
import { Icon } from './icons'
import { toast } from './overlays'
import { HALTED, type Latest, type Run, plural } from './replay-data'
import { Badge, Section, usePoll } from './ui'

// ── Opening it ──
// Any page can open the replay (the Knowledge page does); it's mounted once, beside the
// console's other overlays (main.tsx).
type Opening = { fresh: boolean }
let opener: ((o: Opening) => void) | null = null
/** Open the replay. `fresh` goes to the start sheet even when a finished one exists. */
export function openReplay(o: { fresh?: boolean } = {}) { opener?.({ fresh: !!o.fresh }) }

type Overlay = ComponentType<{ fresh: boolean; onClose: () => void }>

export function ReplayHost() {
  const [open, setOpen] = useState<Opening | null>(null)
  const [Replay, setReplay] = useState<Overlay | null>(null)
  useEffect(() => {
    opener = (o) => {
      import('./replay').then(
        (m) => { setReplay(() => m.ReplayOverlay); setOpen(o) },
        () => toast('Couldn’t load the replay. Reload the page and try again.', 'danger'),
      )
    }
    return () => { opener = null }
  }, [])
  return open && Replay ? <Replay fresh={open.fresh} onClose={() => setOpen(null)} /> : null
}

// ── On the Knowledge page ──
// Where the replay opens from: it reads the search index, which is the section above it.
// A run going on (anyone's) shows here too, since it goes on with the console closed.
export function ReplaySection() {
  const [data, setData] = useState<{ run: Run | null; latest: Latest | null } | null>(null)
  const working = !!data?.run && !HALTED.has(data.run.status)
  const poll = usePoll(() => api.replayStatus().then(setData), working ? 5000 : 60000)
  const run = data?.run, latest = data?.latest
  let status: React.ReactNode
  if (!data) status = poll.stale ? <span className="rx-dim">Can’t reach the bot.</span> : <span className="rx-dim">Checking…</span>
  else if (run) {
    status = run.status === 'paused' ? <Badge tone="warning" icon="danger-circle">Paused</Badge>
      : run.status === 'failed' || run.status === 'stopped' ? <Badge tone="warning" icon="danger-circle">Stopped</Badge>
      : <Badge tone="info" busy>Remembering…</Badge>
  } else if (latest) {
    status = <>Made <b>{new Date(latest.finished_at).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' })}</b>
      <span className="rx-dim"> · {plural(latest.chapters, 'chapter')}</span></>
  } else status = <span className="rx-dim">Not made yet</span>
  return (
    <Section title="Replay" hint={`A walk through this server’s history, told by ${botName()}.`}>
      <div className="reindex-top">
        <div className="reindex-stat">{status}</div>
        <div className="reindex-actions">
          {run ? <>
                <button type="button" onClick={() => openReplay()}>{run.mine || HALTED.has(run.status) ? 'Open' : 'Watch'}</button>
                {run.status === 'failed' ? <button type="button" className="ghost" onClick={() => openReplay({ fresh: true })}>New replay</button> : null}
              </>
            : latest ? <>
                <button type="button" onClick={() => openReplay()}><Icon.play size={14} /> Play</button>
                <button type="button" className="ghost" onClick={() => openReplay({ fresh: true })}>New replay</button>
              </>
            : <button type="button" onClick={() => openReplay()}><Icon.replay size={15} /> Make a replay</button>}
        </div>
      </div>
    </Section>
  )
}
