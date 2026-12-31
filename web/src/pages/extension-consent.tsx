// What an extension asks for, and granting it before it's installed.

import { useId, useRef, useState } from 'react'
import { api } from '../api'
import { CloseX } from '../icons'
import { Modal, toast } from '../overlays'
import { Badge } from '../ui'

// Plain-English labels for the capability strings, shown on the import-consent screen
// and the detail panel so an operator knows what they're granting.
const PERM_LABELS: Record<string, string> = {
  fetch: 'Make web requests to any public URL',
  'kb.write': 'Add sources to the knowledge base',
  'glossary.write': 'Add glossary / memory facts',
  kv: 'Use its own private key-value storage',
  settings: 'Read its own settings',
  'discord.reply': 'Reply in Discord',
  'discord.modal': 'Show pop-up forms (modals)',
  'discord.components': 'Use buttons and select menus',
  'discord.send': 'Post messages to your channels (no @mentions)',
  'model.generate': 'Generate text with your AI model (uses your quota)',
}

// Risk-score band → CSS class, matching the consent screen's colour cues.
function riskClass(score: number): string {
  if (score >= 70) return 'danger'
  if (score >= 31) return 'warn'
  return 'ok'
}
export function permLabel(p: string): string {
  if (p.startsWith('secret:')) return `Use the “${p.slice(7)}” secret key`
  return PERM_LABELS[p] || p
}

// The consent gate shared by file-import and marketplace-install: shows what the
// extension adds, its signature status, and the capabilities it requests; the operator
// grants a (possibly narrower) set. The server re-verifies and enforces granted ⊆ requested.
export function ConsentModal(props: {
  preview: any
  busy: boolean
  err: string | null
  title: string
  subtitle: string
  onClose: () => void
  onInstall: (granted: string[]) => void
}) {
  const { preview } = props
  const titleId = useId()
  const reqPerms: string[] = preview?.requested_permissions ?? []
  // Host secrets (gemini/cloudflare/uex) are barred from installed (third-party) extensions
  // server-side — show them as unavailable and never grant them.
  const isHostSecret = (p: string) => p.startsWith('secret:')
  const [granted, setGranted] = useState<Set<string>>(() => new Set(reqPerms.filter((p) => !isHostSecret(p))))
  const [accepted, setAccepted] = useState(false)
  const sig = preview?.signature
  const blocked = preview.exists || preview.is_builtin_key || sig?.status === 'invalid'
  const risk = preview?.risk
  const togglePerm = (p: string) =>
    setGranted((s) => { const n = new Set(s); n.has(p) ? n.delete(p) : n.add(p); return n })

  return (
    <Modal className="import-modal" labelledBy={titleId} onClose={props.onClose} dismissable={!props.busy}>
        <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <div className="settings-head"><h2 id={titleId}>{props.title}</h2><p>{props.subtitle}</p></div>

        <div className="import-review">
          <div className="import-title">{preview.name} <span className="import-ver">v{preview.version}</span></div>
          <div className="import-sub">
            <Badge icon="hashtag-circle">{preview.category}</Badge>
            <code>{preview.id}</code>
            {preview.author?.name && <span className="settings-muted">by {preview.author.name}</span>}
          </div>

          {sig && (
            <div className={'import-sig ' + sig.status}>
              {sig.status === 'valid'
                ? <>Signed &amp; verified · <code>{sig.fingerprint}</code></>
                : sig.status === 'invalid'
                  ? <>Signature invalid — this bundle may have been tampered with.</>
                  : <>Unsigned — its author and integrity can’t be verified.</>}
            </div>
          )}

          {preview.description && <div className="ext-desc" style={{ marginTop: 10 }}>{preview.description}</div>}

          {(preview.tools?.length > 0 || preview.commands?.length > 0 || preview.behavior) && (
            <>
              <div className="settings-subhead">What it adds</div>
              <div className="ext-caps">
                {(preview.tools || []).map((t: string) => <span key={'t' + t} className="tag">{t}()</span>)}
                {(preview.commands || []).map((c: string) => <span key={'c' + c} className="tag">/{c}</span>)}
                {preview.behavior && <Badge icon="chat-round-line">Shapes replies</Badge>}
              </div>
            </>
          )}

          {risk && (
            <>
              <div className="settings-subhead">Risk assessment</div>
              {risk.ok ? (
                <div className="risk-box">
                  <div className="risk-head">
                    <span className={'risk-score ' + riskClass(risk.score)}>{risk.score}<span className="risk-max">/100</span></span>
                    {risk.summary && <span className="risk-summary">{risk.summary}</span>}
                  </div>
                  {risk.bullets?.length > 0 && (
                    <ul className="risk-bullets">
                      {risk.bullets.map((b: string, i: number) => <li key={i}>{b}</li>)}
                    </ul>
                  )}
                </div>
              ) : (
                <div className="settings-muted">No automated risk review this time. Read the capabilities below carefully before installing.</div>
              )}
            </>
          )}

          <div className="settings-subhead">Capabilities to grant</div>
          {reqPerms.length === 0 ? (
            <div className="settings-muted">This extension requests no special capabilities.</div>
          ) : (
            <>
              <div className="import-perms">
                {reqPerms.map((p) => isHostSecret(p) ? (
                  <label key={p} className="import-perm" style={{ opacity: 0.55, cursor: 'default' }}>
                    <input type="checkbox" checked={false} disabled />
                    <span className="pl">{permLabel(p)} <span className="settings-muted">— host secret, not available to installed extensions</span></span>
                    <span className="pk">{p}</span>
                  </label>
                ) : (
                  <label key={p} className="import-perm">
                    <input type="checkbox" checked={granted.has(p)} onChange={() => togglePerm(p)} />
                    <span className="pl">{permLabel(p)}</span>
                    <span className="pk">{p}</span>
                  </label>
                ))}
              </div>
              <div className="import-warn">This runs someone else's code in your bot. Grant only what you trust. Anything you leave unchecked won't work for it.</div>
            </>
          )}

          {preview.exists && <div className="settings-err" style={{ marginTop: 14 }}>An extension named “{preview.id}” is already installed. Delete it first to reinstall.</div>}
          {preview.is_builtin_key && <div className="settings-err" style={{ marginTop: 14 }}>“{preview.id}” is a reserved built-in name and can’t be installed.</div>}
        </div>

        {props.err && <div className="settings-err" style={{ marginTop: 14 }}>{props.err}</div>}

        {!blocked && (
          <label className="import-accept">
            <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
            <span>I understand this is third-party code and accept the risks of installing it.</span>
          </label>
        )}

        <div className="import-foot">
          <button className="ghost" onClick={props.onClose} disabled={props.busy}>Cancel</button>
          <button className="primary" onClick={() => props.onInstall(Array.from(granted))} disabled={props.busy || blocked || !accepted}>
            {props.busy ? 'Installing…' : granted.size ? `Install · grant ${granted.size}` : 'Install'}
          </button>
        </div>
    </Modal>
  )
}

// Import an .olx file: pick → preview → the shared consent gate → install.
export function ImportDialog(props: { onClose: () => void; onImported: (key: string) => void }) {
  const [bundle, setBundle] = useState<any>(null)
  const [preview, setPreview] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const titleId = useId()

  const onFile = async (file: File) => {
    setErr(null); setBusy(true)
    try {
      let data: any
      try { data = JSON.parse(await file.text()) } catch { throw new Error('That file isn’t a valid .olx (not JSON).') }
      const p = await api.importPreview(data)
      setBundle(data); setPreview(p)
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  const install = async (granted: string[]) => {
    setBusy(true); setErr(null)
    try { const r = await api.importAuthoring(bundle, granted); toast('Extension imported', 'success'); props.onImported(r.key) }
    catch (e: any) { setErr(e.message); setBusy(false) }
  }

  if (preview) {
    return (
      <ConsentModal
        preview={preview} busy={busy} err={err}
        title="Import extension" subtitle="Review what it adds and what it can access before granting."
        onClose={props.onClose} onInstall={install}
      />
    )
  }
  return (
    <Modal className="import-modal" labelledBy={titleId} onClose={props.onClose} dismissable={!busy}>
        <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <div className="settings-head">
          <h2 id={titleId}>Import extension</h2>
          <p>Install an <code>.olx</code> bundle exported from Olisar.</p>
        </div>
        <div className="import-drop">
          <div className="settings-muted">Choose a <code>.olx</code> file.</div>
          <button className="primary" style={{ marginTop: 14 }} onClick={() => fileRef.current?.click()} disabled={busy}>
            {busy ? 'Reading…' : 'Choose .olx file…'}
          </button>
        </div>
        {err && <div className="settings-err" style={{ marginTop: 14 }}>{err}</div>}
        <input
          ref={fileRef} type="file" accept=".olx,application/json" style={{ display: 'none' }}
          aria-label="Choose an .olx file"
          onChange={(ev) => { const f = ev.target.files?.[0]; if (f) onFile(f); ev.target.value = '' }}
        />
    </Modal>
  )
}
