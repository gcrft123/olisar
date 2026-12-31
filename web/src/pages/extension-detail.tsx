// The panel for the extension selected on the Extensions page.

import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api } from '../api'
import { Icon } from '../icons'
import { promptDialog, toast } from '../overlays'
import {
  Area, Badge, Field, Num, SaveBar, Section, Select, Text, Toggle, useAsync, useDirtyGuard,
  useSaver,
} from '../ui'
import { permLabel } from './extension-consent'
import { PublishReviewModal } from './extension-publish'
import { ReportModal } from './extension-report'
import { KeyField, removeKey, type KeyStatus } from './key-fields'
import { Loading } from './page-parts'

// A schema-driven settings form: renders whatever fields an extension declares in
// its manifest's settingsSchema and saves them. (Replaces the bespoke welcome panel;
// enable/disable now lives on the extension's toggle, settings save on their own.)
function SettingsForm(props: { extKey: string; schema: any }) {
  const fields: any[] = props.schema?.fields ?? []
  const needsChannels = fields.some((f) => f.type === 'channel')
  const { data: chans } = useAsync<any[]>(needsChannels ? api.getChannels : (() => Promise.resolve([])), [props.extKey])
  const q = useAsync<any>(() => api.getExtensionSettings(props.extKey), [props.extKey])
  const loaded = q.data
  const [vals, setVals] = useState<Record<string, any>>({})
  const [init, setInit] = useState(false)
  // This form is not useEditable-backed, so it has to join the dirty registry by hand.
  // Without it, the enable toggle one card up was guarded and the values typed into this
  // one were not — the same page losing work through one control and protecting it through
  // the other.
  const base = useRef('')
  useEffect(() => {
    if (loaded && !init) { const v = { ...(loaded.settings || {}) }; base.current = JSON.stringify(v); setVals(v); setInit(true) }
  }, [loaded, init])
  useDirtyGuard(() => init && JSON.stringify(vals) !== base.current)
  const saver = useSaver(async () => {
    await api.putExtensionSettings(props.extKey, vals)
    base.current = JSON.stringify(vals)
  })
  const set = (k: string, v: any) => setVals((p) => ({ ...p, [k]: v }))
  const chanOpts = [{ value: '', label: '— pick a channel —' }, ...((chans ?? []).map((c: any) => ({ value: String(c.channel_id), label: '#' + (c.name || c.channel_id) })))]
  if (!fields.length) return null
  // Never render an editable form over state that was never read. The error was destructured
  // away and the bar was live from the first render, so a failed GET showed a form full of
  // blanks and "Save settings" PUT `{}` over the stored row — replacing the extension's
  // configured channel and values with nothing, having told the operator nothing. This file
  // states the rule twelve hundred lines up: an empty list and a failed request are different
  // facts.
  if (q.loading || q.error || !init) {
    return <Section title="Settings"><Loading of={q} what="these settings" /></Section>
  }
  return (
    <Section title="Settings">
      {fields.map((f) => (
        <Field key={f.key} label={f.label || f.key} desc={f.desc} wide={f.type === 'textarea'}>
          {f.type === 'channel' ? <Select value={String(vals[f.key] ?? '')} onChange={(v) => set(f.key, v)} options={chanOpts} />
            : f.type === 'textarea' ? <Area value={String(vals[f.key] ?? '')} onChange={(v) => set(f.key, v)} rows={3} />
            : f.type === 'number' ? <Num value={Number(vals[f.key] ?? 0)} onChange={(v) => set(f.key, v)} />
            : f.type === 'toggle' ? <Toggle value={!!vals[f.key]} onChange={(v) => set(f.key, v)} />
            : <Text value={String(vals[f.key] ?? '')} onChange={(v) => set(f.key, v)} />}
        </Field>
      ))}
      <SaveBar saver={saver} label="Save settings" variant="secondary" />
    </Section>
  )
}

async function downloadOlx(key: string) {
  const doc = await api.exportAuthoring(key)
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${doc.id}-${doc.version}.olx`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

// The detail panel for one selected extension: what it is, what it adds, its
// capabilities, its enable toggle, and (for operators) a way into the code.
export function ExtensionDetail(props: { e: any; isOperator?: boolean; onToggle: (k: string, v: boolean) => void; onEdit: (k: string) => void; onUpdate?: (k: string) => void; mkt?: any; pub?: any; onPublished?: () => void }) {
  const { e, mkt, pub } = props
  const tools: string[] = e.tools ?? []
  const commands: string[] = e.commands ?? []
  const perms: string[] = e.permissions ?? []
  const requested: string[] = e.requested_permissions ?? []
  const ungranted = requested.filter((p) => !perms.includes(p))
  const secretKeys = perms.filter((p) => p.startsWith('secret:')).map((p) => p.slice(7)).filter((k) => k in EXTENSION_KEYS)
  const marketplace = e.origin === 'marketplace'
  const imported = e.origin === 'imported'
  const fromElsewhere = marketplace || imported
  // Publishable = locally-authored (not a built-in, not something installed from elsewhere).
  const publishable = e.editable && (!e.origin || e.origin === 'local')
  // Already live on the marketplace under this bot's handle (from /marketplace/published).
  const isPublished = publishable && !!pub
  const [reporting, setReporting] = useState(false)
  // Publish flow: open the scan modal, run the review-only endpoint, then show pass/blocked.
  const [reviewing, setReviewing] = useState(false)
  const [reviewResult, setReviewResult] = useState<any>(null)
  const [publishing, setPublishing] = useState(false)
  const ref = e.marketplace_ref

  const startReview = async () => {
    setReviewResult(null); setReviewing(true)
    try {
      setReviewResult(await api.marketplaceReview(e.key))
    } catch (err: any) {
      setReviewing(false)
      toast('Scan failed: ' + err.message, 'danger')
    }
  }

  const publishToMarketplace = async () => {
    if (publishing) return
    try {
      const info = await api.marketplacePublisher()
      if (!info.registered) {
        const handle = (await promptDialog({
          title: 'Choose a publisher handle',
          message: 'Your marketplace namespace: 2 to 64 characters, a-z 0-9 _ -.',
          prompt: { placeholder: 'handle' },
          confirmLabel: 'Register',
        }))?.trim()
        if (!handle) return
        await api.marketplaceRegister(handle)
      }
    } catch (err: any) { toast('Publish failed: ' + err.message, 'danger'); return }
    await startReview()
  }

  // Push the current local source to an already-published extension. The registry never
  // changes a published version, so edited source has to ship under a new version number;
  // say so up front instead of running the minute-long review only to be refused.
  const pushUpdate = async () => {
    if (publishing) return
    if (pub && !pub.version_is_new && pub.has_changes) {
      toast(`v${pub.local_version} is already published. Bump the version in your code to push this update.`, 'warning')
      return
    }
    await startReview()
  }

  // Clicked from the "pass" screen — ship it (the server re-reviews as the gate). The modal
  // closes immediately and the publish runs behind a sticky toast carrying Stop: the server
  // re-runs the review before shipping, which takes about a minute, and a modal that can't be
  // dismissed for a minute reads as a hang. Stop aborts the request, and the server drops the
  // review rather than pushing to the registry.
  const confirmPublish = async () => {
    if (publishing) return
    setReviewing(false)
    setReviewResult(null)
    setPublishing(true)
    const ctrl = new AbortController()
    let stopped = false
    const status = toast(
      `Publishing ${e.key} v${e.version} — running the security review. This can take a minute.`,
      'info',
      {
        sticky: true,
        busy: true,
        action: {
          label: 'Stop',
          onClick: () => {
            stopped = true
            ctrl.abort()
            toast('Publish cancelled — nothing was pushed to the marketplace.', 'neutral')
          },
        },
      },
    )
    try {
      const r = await api.marketplacePublish(e.key, { signal: ctrl.signal })
      status.dismiss()
      // Stop lost the race — the registry already has it. Say so rather than leaving the
      // cancellation notice standing: this is a public publish, and believing it was stopped
      // when it wasn't is the one wrong answer here.
      if (stopped) toast(`Too late to stop — ${r.id} v${r.version} was already published.`, 'warning')
      else toast(`Published ${r.id} v${r.version} to the marketplace.`, 'success')
      props.onPublished?.()
    } catch (err: any) {
      status.dismiss()
      // Stop already said its piece; the AbortError that follows is not a second failure.
      if (stopped || err?.name === 'AbortError') return
      const d = err?.detail
      if (d && typeof d === 'object' && d.code === 'cancelled') {
        toast(d.message || 'Publish cancelled — nothing was pushed to the marketplace.', 'neutral')
      } else if (d && typeof d === 'object' && d.code === 'risk_blocked') {
        // Re-open the scan modal on the verdict — it was closed when the publish started, and
        // the readout is the whole reason the operator gets to see why it was refused.
        setReviewResult({ ...d, blocked: true, review_available: true })  // server caught it after all
        setReviewing(true)
      } else if (d && typeof d === 'object' && d.code === 'review_unavailable') {
        setReviewResult({ review_available: false, blocked: false, message: d.message })  // quota died mid-flow
        setReviewing(true)
      } else {
        toast('Publish failed: ' + err.message, 'danger')
      }
    } finally { setPublishing(false) }
  }
  return (
    <>
      <div className="ext-detail-body">
        <div className="ext-dhead">
          <div className="grow">
            <div className="ext-dtitle">{e.name}</div>
            <div className="ext-chips">
              <Badge icon="hashtag-circle">{e.category}</Badge>
              {marketplace
                ? <Badge icon="global">Marketplace</Badge>
                : imported
                  ? <Badge icon="round-arrow-down">Imported</Badge>
                  : e.editable
                    ? <Badge icon="user-circle">Custom</Badge>
                    : <Badge icon="star-circle">Built-in</Badge>}
              {e.user_modified && <Badge icon="code-circle">Edited</Badge>}
              {isPublished && <Badge tone="info" icon="round-arrow-right-up">Published</Badge>}
              {isPublished && pub.has_changes && <Badge tone="warning" icon="danger-circle">Unpublished changes</Badge>}
              {mkt?.update_available && <Badge tone="info" icon="round-arrow-up">Update available</Badge>}
              {mkt?.yanked && <Badge tone="warning" icon="slash-circle">Removed from marketplace</Badge>}
              {e.enabled
                ? <Badge tone="success" icon="check-circle">Enabled</Badge>
                : <Badge icon="minus-circle">Disabled</Badge>}
            </div>
          </div>
          <div className="ext-dactions">
            {props.isOperator && marketplace && mkt?.update_available && (
              <button onClick={() => props.onUpdate?.(e.key)}>Update to v{mkt.latest_version}</button>
            )}
            {props.isOperator && publishable && !isPublished && (
              <button className="ghost" onClick={publishToMarketplace} disabled={publishing}>
                {publishing ? <><span className="spinner" /> Publishing…</> : 'Publish'}
              </button>
            )}
            {props.isOperator && isPublished && pub.has_changes && (
              <button onClick={pushUpdate} disabled={publishing}>
                {publishing ? <><span className="spinner" /> Publishing…</> : 'Push update'}
              </button>
            )}
            {props.isOperator && isPublished && !pub.has_changes && (
              <button className="ghost" onClick={pushUpdate} disabled={publishing}>
                {publishing ? <><span className="spinner" /> Publishing…</> : 'Re-publish'}
              </button>
            )}
            {props.isOperator && e.has_code && (
              <button className="ghost icon-btn" onClick={() => downloadOlx(e.key).catch((err) => toast('Export failed: ' + err.message, 'danger'))} data-tip="Export .olx" aria-label="Export extension"><Icon.upload size={16} /></button>
            )}
            {props.isOperator && e.has_code && (
              <button className="ghost icon-btn" onClick={() => props.onEdit(e.key)} data-tip="Edit code" aria-label="Edit extension code"><Icon.edit size={16} /></button>
            )}
            {props.isOperator && marketplace && ref && (
              <button className="danger icon-btn sm" data-tip="Report this extension" onClick={() => setReporting(true)} aria-label="Report"><Icon.flag size={15} /></button>
            )}
            <Toggle value={e.enabled} onChange={(v) => props.onToggle(e.key, v)} ariaLabel={`Enable ${e.name}`} />
          </div>
        </div>
        {reporting && ref && (
          <ReportModal target={{ namespace: ref.namespace, name: ref.name, version: ref.version, id: e.key }} onClose={() => setReporting(false)} />
        )}
        {reviewing && (
          <PublishReviewModal
            subject={`${e.key} · v${e.version}`}
            result={reviewResult}
            onPublish={confirmPublish} onClose={() => { setReviewing(false); setReviewResult(null) }}
          />
        )}

        <div className="ext-desc">{e.description || 'No description provided.'}</div>
        {fromElsewhere && (
          <div className="ext-prov">
            {marketplace ? 'From the marketplace' : 'Imported'}{e.publisher ? ` · published by ${e.publisher}` : ''}
            {e.signature_verified && e.signed_by
              ? ` · signed & verified (${e.signed_by})`
              : ' · unsigned'}
          </div>
        )}
        {isPublished && (
          <div className="ext-prov">
            Published to the marketplace as <code>{pub.namespace}/{e.key}</code> · v{pub.published_version}
            {pub.verified && <> · <span className="ok-text"><Icon.check size={13} weight="Bold" /> verified publisher</span></>}
            {pub.has_changes && (
              <> · <span style={{ color: 'var(--warn)' }}>
                {pub.version_is_new
                  ? `local v${pub.local_version} not pushed yet`
                  : 'local edits not pushed yet'}
              </span></>
            )}
          </div>
        )}
        {mkt?.yanked && (
          <div className="ext-prov" style={{ color: 'var(--warn)', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Icon.warn size={14} weight="Bold" /> Removed from the marketplace{mkt.gone ? '' : ' by the publisher'}. It keeps working, but won't get updates.
          </div>
        )}

        {(tools.length > 0 || commands.length > 0 || e.behavior) && (
          <div className="ext-block">
            <div className="ext-block-l">What it adds</div>
            <div className="ext-caps">
              {tools.map((t) => <span key={'t' + t} className="tag">{t}()</span>)}
              {commands.map((c) => <span key={'c' + c} className="tag">/{c}</span>)}
              {e.behavior && <Badge icon="chat-round-line">Shapes replies</Badge>}
            </div>
          </div>
        )}

        {perms.length > 0 && (
          <div className="ext-block">
            <div className="ext-block-l">Capabilities it uses</div>
            {/* The consent screen translates these same strings; the panel showed the raw
                keys — `model.generate`, `discord.send` — and made the operator recall what
                the install flow had just spelled out. */}
            <div className="ext-caps">{perms.map((p) => <span key={p} className="tag" title={p}>{permLabel(p)}</span>)}</div>
          </div>
        )}

        {fromElsewhere && ungranted.length > 0 && (
          <div className="ext-block">
            <div className="ext-block-l">Requested but not granted</div>
            <div className="ext-caps">{ungranted.map((p) => <span key={p} className="tag" style={{ opacity: 0.55 }}>{p}</span>)}</div>
          </div>
        )}
      </div>

      {e.settings_schema?.fields?.length > 0 && <SettingsForm key={e.key} extKey={e.key} schema={e.settings_schema} />}
      {/* The keys are the operator's, like the API keys page they'd otherwise be on. */}
      {props.isOperator && secretKeys.length > 0 && <ExtensionKeys key={e.key} fields={secretKeys} />}
    </>
  )
}

// Install-wide keys an extension reads through `host.secret`, shown on that extension's page
// rather than the API keys page, since nobody without the extension needs them. Stored with
// the other keys (one per install, never shown again), not in the extension's own settings:
// those are per server, returned as typed, and written to the audit log.
const EXTENSION_KEYS: Record<string, { label: string; desc: ReactNode; example: string }> = {
  uex_api_key: {
    label: 'UEX API token',
    desc: <>Optional. Raises UEX’s rate limits. Register an app at <a href="https://uexcorp.uk/api" target="_blank" rel="noreferrer">uexcorp.uk → API</a> to get one.</>,
    example: 'uex token',
  },
}

function ExtensionKeys(props: { fields: string[] }) {
  const keys = useAsync<Record<string, KeyStatus>>(api.getKeys)
  const [edits, setEdits] = useState<Record<string, string>>({})
  const saver = useSaver(async () => {
    const body: Record<string, string> = {}
    for (const [k, v] of Object.entries(edits)) if (v.trim()) body[k] = v.trim()
    await api.putKeys(body)
    setEdits({})
    keys.reload()
  })
  useDirtyGuard(() => Object.values(edits).some((v) => v.trim() !== ''))
  if (keys.loading || keys.error || !keys.data) return <Section title="Keys"><Loading of={keys} what="the key status" /></Section>
  const data = keys.data
  return (
    <Section title="Keys">
      {props.fields.map((f) => (
        <KeyField
          key={f}
          fieldKey={f}
          label={EXTENSION_KEYS[f].label}
          desc={EXTENSION_KEYS[f].desc}
          status={data[f] ?? { dashboard: false, env: false }}
          value={edits[f] ?? (data[f]?.value ?? '')}
          example={EXTENSION_KEYS[f].example}
          onChange={(v) => setEdits((e) => ({ ...e, [f]: v }))}
          onClear={async () => { if (await removeKey(f, EXTENSION_KEYS[f].label)) keys.reload() }}
        />
      ))}
      <SaveBar saver={saver} label="Save key" variant="secondary" />
    </Section>
  )
}
