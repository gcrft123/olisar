import { useEffect, useId, useState } from 'react'
import { Icon, CloseX } from '../icons'
import { Modal } from '../overlays'

// A circular risk gauge. While `scanning`, an indeterminate sweep rotates the ring; once a
// score lands, an arc sweeps to it (synced with the counting number), colour-graded by band,
// (no threshold tick — the band colour + score carry the verdict).
function RiskMeter({ score, band, scanning }: { score: number; band: string; scanning?: boolean }) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    if (scanning) return
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduce) { setShown(score); return }
    let raf = 0
    const start = performance.now()
    const tick = (t: number) => {
      const p = Math.min(1, (t - start) / 1100)
      setShown(Math.round(score * (1 - Math.pow(1 - p, 3)))) // easeOutCubic
      if (p < 1) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [score, scanning])
  const R = 80
  return (
    <div className={'riskmeter ' + (scanning ? 'scanning' : band)}>
      <svg viewBox="0 0 200 200" className="riskmeter-svg">
        <circle className="rm-track" cx={100} cy={100} r={R} pathLength={100} />
        {scanning ? (
          <circle className="rm-sweep" cx={100} cy={100} r={R} pathLength={100} />
        ) : (
          <circle className="rm-arc" cx={100} cy={100} r={R} pathLength={100} style={{ strokeDasharray: `${shown} 100` }} />
        )}
      </svg>
      <div className="riskmeter-center">
        {scanning ? (
          <div className="rm-scanning">SCANNING…</div>
        ) : (
          <>
            <div className="rm-score">{shown}</div>
            <div className="rm-of">/ 100</div>
            <div className="rm-label">RISK</div>
          </>
        )}
      </div>
    </div>
  )
}

// Render a plain string with inline `code` spans turned into <code> (used by the security
// review callouts and the docs TOC).
function inlineCode(text: string) {
  return text.split('`').map((seg, i) => (i % 2 === 1 ? <code key={i}>{seg}</code> : seg))
}

// The publish flow's modal: first a security-scan screen, then it becomes the verdict —
// either a BLOCKED readout (with reasons) or a PASSED card with a Publish button. Same size
// throughout, so the scan animation morphs into the result in place. Confirming Publish closes
// this modal at once; the publish itself runs behind a sticky toast carrying Stop, so the modal
// never has to sit there un-dismissable while the server re-reviews.
export function PublishReviewModal(props: {
  subject: string; result: any;
  onPublish: () => void; onClose: () => void;
}) {
  const r = props.result
  const titleId = useId()
  if (!r) {
    return (
      <Modal className="deny-modal scan" labelledBy={titleId} onClose={props.onClose}>
          <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
          <h2 className="deny-title" id={titleId}>Security review</h2>
          <div className="deny-sub">{props.subject}</div>
          <RiskMeter score={0} band="ok" scanning />
          <div className="deny-verdict" style={{ textAlign: 'center' }}>Checking the source for risky behavior…</div>
      </Modal>
    )
  }
  const score = Number(r.risk_score ?? 0)
  const threshold = Number(r.threshold ?? 70)
  const bullets: string[] = r.bullets || []
  const blocked = !!r.blocked
  // No score came back (e.g. the AI review quota is exhausted). Publishing fails closed
  // server-side, so the modal must not offer a Publish button here either.
  const unavailable = !blocked && r.review_available === false
  const band = score >= 70 ? 'danger' : score >= 31 ? 'warn' : 'ok'
  // Callout tone tracks the risk band (a block is never shown green); the matching
  // leading icon: a check when clean, otherwise the warning glyph.
  const passTone = band === 'ok' ? 'tip' : band === 'warn' ? 'warning' : 'danger'
  const tone = blocked ? band : unavailable ? 'warn' : 'pass ' + band
  const title = blocked ? 'Publish blocked' : unavailable ? 'Review unavailable' : 'Review passed'
  // The verdict laid out two-up — meter + description on the left, callout cards on the
  // right — except the unavailable state, which has no score so stays single-column.
  const blockCallout = (text: string, key?: number) => (
    <div key={key} className={'callout ' + (band === 'danger' ? 'danger' : 'warning')}>
      <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
      <div className="callout-body">{inlineCode(text)}</div>
    </div>
  )
  return (
    <Modal className={'deny-modal ' + (unavailable ? '' : 'split ') + tone} labelledBy={titleId}
      onClose={props.onClose}>
        <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <h2 className="deny-title" id={titleId}>{title}</h2>
        <div className="deny-sub">{props.subject}</div>

        {unavailable ? (
          <div className="callout warning">
            <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
            <div className="callout-body">
              {inlineCode(r.message || 'The security review couldn’t run, so publishing is blocked. Try again later.')}
            </div>
          </div>
        ) : (
          <div className="deny-body">
            <div className="deny-side">
              <RiskMeter score={score} band={band} />
              <div className="deny-verdict">
                {blocked
                  ? <>Scored <b>{score}</b> — over your block threshold of <b>{threshold}</b>.</>
                  : <>Scored <b>{score}</b> — under your threshold of <b>{threshold}</b>.</>}
              </div>
            </div>
            <div className="deny-callouts">
              {blocked
                ? (bullets.length > 0
                  ? bullets.map((b, i) => blockCallout(b, i))
                  : blockCallout(r.summary || 'The security review flagged concerns in the source.'))
                : (
                  <div className={'callout ' + passTone}>
                    <span className="ic">{band === 'ok' ? <Icon.check size={17} weight="Bold" /> : <Icon.warn size={17} weight="Bold" />}</span>
                    <div className="callout-body">{inlineCode(r.summary || 'No major concerns found.')}</div>
                  </div>
                )}
            </div>
          </div>
        )}

        <div className="deny-foot">
          {blocked || unavailable ? (
            <button className="primary" onClick={props.onClose}>{unavailable ? 'Close' : 'Got it'}</button>
          ) : (
            <>
              <button className="ghost" onClick={props.onClose}>Cancel</button>
              <button className="primary" onClick={props.onPublish}>Publish</button>
            </>
          )}
        </div>
    </Modal>
  )
}
