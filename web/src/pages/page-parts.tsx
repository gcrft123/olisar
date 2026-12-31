// What every page is built with: its heading, its loading and failed states, and undoing a save.

import { Icon, type IconName } from '../icons'
import { hasFeedbackHost, openFeedback, reportBody } from '../feedback'
import { Spinner } from '../ui'

export function PageHead(props: { icon: IconName; title: string; sub?: string; doc?: string }) {
  const Glyph = Icon[props.icon]
  return (
    <div className="page-head">
      <div className="title-row">
        <div className="title-ic"><Glyph size={19} weight="Linear" /></div>
        <h1>{props.title}</h1>
        {/* Help ran one way: 46 links took a reader from a doc into the page it describes,
            and nothing went the other way. An operator stuck on Behavior had to know the
            Docs tab existed, open it, and find the section themselves. */}
        {props.doc && (
          <button className="ghost page-doclink" onClick={() => window.dispatchEvent(new CustomEvent('olisar:open-doc', { detail: props.doc }))}>
            <Icon.docs size={14} /> Docs
          </button>
        )}
      </div>
      {props.sub && <p>{props.sub}</p>}
    </div>
  )
}

// Undo a save: put the pre-save state back into the draft and commit it. The console never
// had a way back from a save — the only irreversible step in a product whose entire promise
// is that nothing is irreversible until you press Save.
export function undoOf(ed: { previous: () => any; setData: (d: any) => void }, saver: { run: () => void }) {
  return () => {
    const before = ed.previous()
    if (before == null) return
    ed.setData(before)
    // Next tick, so setData has flushed before the save reads it. `useSaver` keeps the
    // callback in a ref, so this reaches the post-undo closure rather than the stale one.
    setTimeout(() => saver.run(), 0)
  }
}

// The component called Spinner had no spinner in it — every tab switch blanked the page to
// bare left-aligned grey text, which reads as "empty" rather than "working". A moving
// indicator is the difference, and `role="status"` means the state reaches a screen reader
// too, since the visual cue can't.
/**
 * The gate every page puts in front of its content: a spinner while the first load is in
 * flight, and — when it failed — the reason plus a retry, rather than a spinner that never
 * stops or an empty state that blames the bot for a request the console never completed.
 */
export function Loading(props: { of: { loading: boolean; error?: string | null; reload: () => void }; what?: string }) {
  if (props.of.loading) return <Spinner />
  if (!props.of.error) return <Spinner />
  const what = props.what ?? 'this page'
  // Report only once Try again has already failed. A first failure is usually the backend
  // restarting or a dropped connection; asking for a report there collects noise.
  const retried = RETRIED.has(what)
  return (
    <div className="loadfail" role="alert">
      <Icon.warn size={22} />
      <div className="lf-body">
        <strong>Couldn’t load {what}.</strong>
        <p>{props.of.error}</p>
      </div>
      <div className="lf-actions">
        {retried && hasFeedbackHost() && (
          <button className="ghost" onClick={() => openFeedback({
            category: 'Bug report',
            logs: true,
            message: reportBody(`The console couldn't load ${what}, even after trying again.`, props.of.error ?? undefined),
          })}>Report</button>
        )}
        <button onClick={() => { RETRIED.add(what); props.of.reload() }}>Try again</button>
      </div>
    </div>
  )
}
// What the operator has already retried, by name. Module-level because a page swaps in a
// spinner while it retries, so the Loading that showed the first failure is gone by the
// second.
const RETRIED = new Set<string>()
