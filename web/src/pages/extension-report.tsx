import { useId, useRef, useState } from 'react'
import { api } from '../api'
import { Icon, CloseX } from '../icons'
import { Modal, confirmDialog } from '../overlays'
import { Area, useDraft } from '../ui'

function fileToB64(f: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result).split(',')[1] || '')
    r.onerror = () => reject(new Error('read failed'))
    r.readAsDataURL(f)
  })
}

// Report a marketplace extension: describe the problem, optionally attach files + bot logs.
// The report is emailed to the platform owner and shows up in the developer console.
export function ReportModal(props: {
  target: { namespace: string; name: string; version?: string; id?: string }
  onClose: () => void
}) {
  const [desc, setDesc] = useState('')
  const [files, setFiles] = useState<{ name: string; type: string; content_b64: string }[]>([])
  const [logsAttached, setLogsAttached] = useState(false)
  const [logs, setLogs] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const titleId = useId()
  // A described-but-unsent report is work; Escape used to bin it silently.
  useDraft(() => !done && desc.trim() !== '')
  const guardedClose = async () => {
    if (!done && desc.trim()) {
      const ok = await confirmDialog({
        title: 'Discard this report?',
        message: 'You’ve described the problem but haven’t sent it yet.',
        confirmLabel: 'Discard', cancelLabel: 'Keep writing', tone: 'warning',
      })
      if (ok !== true) return
    }
    props.onClose()
  }

  const addFiles = async (list: FileList) => {
    setErr(null)
    const out = [...files]
    for (const f of Array.from(list)) {
      if (out.length >= 8) break
      if (f.size > 3_000_000) { setErr(`${f.name} is too large (max 3 MB each).`); continue }
      out.push({ name: f.name, type: f.type || 'application/octet-stream', content_b64: await fileToB64(f) })
    }
    setFiles(out)
  }
  const attachLogs = async () => {
    try { const d = await api.getLogs(800); setLogs((d.lines || []).join('\n')); setLogsAttached(true) }
    catch { setErr('Couldn’t read the bot logs.') }
  }
  const submit = async () => {
    if (!desc.trim()) { setErr('Please describe what happened.'); return }
    setBusy(true); setErr(null)
    try {
      await api.marketplaceReport({
        namespace: props.target.namespace, name: props.target.name, version: props.target.version,
        description: desc, logs: logsAttached ? logs : '', attachments: files,
      })
      setDone(true)
    } catch (e: any) { setErr(e.message); setBusy(false) }
  }

  return (
    <Modal className="import-modal" labelledBy={titleId} onClose={guardedClose} dismissable={!busy}>
        <button className="settings-close" onClick={guardedClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <div className="settings-head">
          <h2 id={titleId}>Report extension</h2>
          <p>{props.target.id || `${props.target.namespace}/${props.target.name}`}</p>
        </div>
        {done ? (
          <>
            <div className="import-review"><div className="settings-muted">Thanks — your report was sent to the Olisar team.</div></div>
            <div className="import-foot"><button className="primary" onClick={props.onClose}>Done</button></div>
          </>
        ) : (
          <>
            <div className="import-review">
              <div className="settings-subhead">What went wrong?</div>
              <Area
                value={desc} onChange={setDesc} rows={5}
                placeholder="What the extension did, when, and why it concerned you."
              />
              <div className="settings-subhead">Evidence (optional)</div>
              <div className="report-attach">
                <button className="ghost" onClick={() => fileRef.current?.click()}>
                  <Icon.add size={14} /> Add attachments
                </button>
                <button className={'ghost' + (logsAttached ? ' on' : '')} onClick={attachLogs}>
                  <Icon.docs size={14} /> {logsAttached ? 'Bot logs attached' : 'Add bot logs'}
                </button>
              </div>
              {files.length > 0 && (
                <div className="report-files">
                  {files.map((f, i) => (
                    <span key={i} className="tag">
                      {f.name}
                      <button className="tag-x" onClick={() => setFiles(files.filter((_, j) => j !== i))} aria-label="Remove" title="Remove"><CloseX size={11} /></button>
                    </span>
                  ))}
                </div>
              )}
              <input
                ref={fileRef} type="file" multiple style={{ display: 'none' }}
                onChange={(ev) => { if (ev.target.files) addFiles(ev.target.files); ev.target.value = '' }}
              />
            </div>
            {err && <div className="settings-err" style={{ marginTop: 14 }}>{err}</div>}
            <div className="import-foot">
              <button className="ghost" onClick={props.onClose} disabled={busy}>Cancel</button>
              <button className="primary" onClick={submit} disabled={busy || !desc.trim()}>
                {busy ? 'Sending…' : 'Send report'}
              </button>
            </div>
          </>
        )}
    </Modal>
  )
}
