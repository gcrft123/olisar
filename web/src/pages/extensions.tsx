import React, { Suspense, useEffect, useState, type ReactNode } from 'react'
import { api } from '../api'
import { Icon } from '../icons'
import { lazyPage } from '../lazypage'
import { confirmDialog, toast } from '../overlays'
import { SaveDock, Segmented, Spinner, Text, Toggle, hasUnsavedChanges, useEditable, useSaver } from '../ui'
import { ConsentModal, ImportDialog } from './extension-consent'
import { ExtensionDetail } from './extension-detail'
import { Marketplace } from './marketplace'
import { PageHead, undoOf, Loading } from './page-parts'

// An extension's manifest is whatever its code declared. One the panel can't render (a
// settings label that's an object, say) used to throw past it and take the whole Extensions
// page down, and since the rail opens on its first extension, every visit hit it again with
// no way left to turn the extension off. This keeps the rail up and, in the panel, the two
// controls that get rid of it: the enable toggle and, for the operator, Delete.
class ExtensionBoundary extends React.Component<
  { e: any; isOperator?: boolean; onToggle: (k: string, v: boolean) => void; onDeleted: () => void; children: ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null }
  static getDerivedStateFromError(error: Error) { return { error } }
  componentDidCatch(error: Error) { console.error('[olisar] extension panel failed', error) }
  remove = async () => {
    const key = String(this.props.e.key)
    if (!(await confirmDialog({
      title: `Delete extension "${key}"?`,
      message: "This can't be undone.",
      confirmLabel: 'Delete',
      tone: 'danger',
      requirePhrase: { phrase: `delete ${key}` },
    }))) return
    try { await api.deleteAuthoring(key); this.props.onDeleted() }
    catch (err: any) { toast('Delete failed: ' + err.message, 'danger') }
  }
  render() {
    if (!this.state.error) return this.props.children
    const { e } = this.props
    const name = String(e.name || e.key)
    return (
      <div className="ext-detail-body">
        <div className="ext-dhead">
          <div className="grow"><div className="ext-dtitle">{name}</div></div>
          <div className="ext-dactions">
            {this.props.isOperator && e.editable && <button className="danger" onClick={this.remove}>Delete</button>}
            <Toggle value={!!e.enabled} onChange={(v) => this.props.onToggle(e.key, v)} ariaLabel={`Enable ${name}`} />
          </div>
        </div>
        <div className="ext-block">
          <div className="callout danger">
            <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
            <div className="callout-body">This extension's details didn't load.</div>
          </div>
        </div>
      </div>
    )
  }
}

// The code editor ("Build" mode) is heavy (Monaco) and operator-only, so it loads only
// when an operator drills in to create or edit an extension.
const ExtensionEditor = lazyPage(() => import('../authoring'))

export function Extensions(props: { isOperator?: boolean } = {}) {
  const ed = useEditable<any[]>(api.getExtensions)
  const [view, setView] = useState<'catalog' | 'editor' | 'marketplace'>('catalog')
  const [editKey, setEditKey] = useState<string | null>(null)
  const [selKey, setSelKey] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState<'all' | 'on' | 'custom'>('all')
  const [importing, setImporting] = useState(false)
  const [mktStatus, setMktStatus] = useState<Record<string, any>>({})
  const [pubStatus, setPubStatus] = useState<Record<string, any>>({})
  const [updKey, setUpdKey] = useState<string | null>(null)
  const [updPreview, setUpdPreview] = useState<any>(null)
  const [updBusy, setUpdBusy] = useState(false)
  const [updErr, setUpdErr] = useState<string | null>(null)
  // Per-marketplace-extension update/yank status, and per-authored-extension publish
  // status (is it live, are there unpushed local changes). Fetched once; few extensions.
  const reloadPubStatus = () => { api.marketplacePublished().then(setPubStatus).catch(() => {}) }
  // A yanked/removed marketplace extension is kept server-side as an imported one: it loses
  // the Marketplace label but stays untrusted third-party code, under the same limits as any
  // import. When that happens, drop its stale marketplace status and refresh the catalog +
  // publish status so the change shows.
  const reloadMktStatus = () => api.marketplaceInstalled().then((s: Record<string, any>) => {
    const detached = Object.keys(s).filter((k) => s[k]?.detached)
    if (detached.length) {
      const cleaned = { ...s }; detached.forEach((k) => delete cleaned[k])
      setMktStatus(cleaned); ed.reload(); reloadPubStatus()
    } else {
      setMktStatus(s)
    }
  }).catch(() => {})
  useEffect(() => { reloadMktStatus(); reloadPubStatus() }, [])
  const saver = useSaver(async () => {
    const orig = new Map((ed.baseline() ?? []).map((e: any) => [e.key, e.enabled]))
    const changed = (ed.data ?? []).filter((e) => e.enabled !== orig.get(e.key))
    await Promise.all(changed.map((e) => api.putExtension({ key: e.key, enabled: e.enabled })))
    ed.markSaved()
  })
  const toggle = (key: string, v: boolean) =>
    ed.setData((prev: any[] | null) => (prev ?? []).map((e) => (e.key === key ? { ...e, enabled: v } : e)))
  // Leaving the catalog for the marketplace or the editor unmounts the SaveDock along with
  // the view, and coming back calls `ed.reload()`, which re-seeds the baseline from the
  // server — so pending enable/disable toggles were destroyed silently and the bar that had
  // said "You have unsaved changes." vanished with them. Every other route out of a dirty
  // page in this console asks first; these three didn't.
  //
  // Guarding on the way *out* also fixes the editor's Back prompt, which reads the module-wide
  // dirty registry: with the catalog left clean, the only draft it can be describing is the
  // source, which is what its wording claims.
  const leaveCatalog = async (): Promise<boolean> => {
    if (!ed.dirty) return true
    const r = await confirmDialog({
      title: 'You have unsaved changes',
      message: 'Extensions you enabled or disabled here haven’t been saved yet.',
      confirmLabel: 'Discard',
      cancelLabel: 'Keep editing',
      tone: 'warning',
    })
    return r === true
  }
  const openEditor = async (key: string | null) => {
    if (!(await leaveCatalog())) return
    setEditKey(key); setView('editor')
  }
  const startUpdate = async (key: string) => {
    setUpdErr(null); setUpdPreview(null); setUpdKey(key)
    try { setUpdPreview(await api.marketplaceUpdatePreview(key)) }
    catch (e: any) { setUpdKey(null); toast('Update check failed: ' + e.message, 'danger') }
  }
  const applyUpdate = async (granted: string[]) => {
    if (!updKey) return
    setUpdBusy(true); setUpdErr(null)
    try {
      await api.marketplaceUpdate(updKey, granted)
      setUpdKey(null); setUpdPreview(null); setUpdBusy(false)
      ed.reload(); reloadMktStatus()
    } catch (e: any) { setUpdErr(e.message); setUpdBusy(false) }
  }

  // ── Build mode: the focused code editor (drill-in) ──
  if (view === 'editor') {
    return (
      <Suspense fallback={<Spinner />}>
        {/* The editor registers a dirty guard, and it covers tab switch, server switch and
            window close — but not this button, which is the one an operator actually uses to
            leave. Hand-written source is, in the editor's own words, the costliest thing in
            the console to lose. Same three-way prompt the shell uses. */}
        <ExtensionEditor
          editKey={editKey}
          onBack={async () => {
            if (hasUnsavedChanges()) {
              const r = await confirmDialog({
                title: 'You have unsaved changes',
                message: 'This extension’s source has edits that were never saved.',
                confirmLabel: 'Discard',
                cancelLabel: 'Keep editing',
                tone: 'warning',
              })
              if (r !== true) return
            }
            setView('catalog'); ed.reload(); reloadPubStatus()
          }}
          onChanged={ed.reload}
        />
      </Suspense>
    )
  }
  // ── Marketplace mode: browse the registry and install ──
  if (view === 'marketplace') {
    return (
      <Marketplace
        onBack={() => { setView('catalog'); ed.reload() }}
        onInstalled={(key) => { setView('catalog'); setSelKey(key); ed.reload() }}
      />
    )
  }
  if (ed.loading || ed.error) return <Loading of={ed} what="your extensions" />

  // ── Catalog mode: a searchable rail + a rich detail panel ──
  const rows = ed.data ?? []
  const ql = q.trim().toLowerCase()
  const match = (e: any) =>
    (filter === 'all' || (filter === 'on' && e.enabled) || (filter === 'custom' && e.editable)) &&
    (!ql || e.name.toLowerCase().includes(ql) || (e.description || '').toLowerCase().includes(ql))
  const shown = rows.filter(match)
  // Group every extension (built-in, custom, marketplace) under its own category, adding a
  // group for any category present. Sorted A→Z with the catch-all "General" last.
  const catOf = (e: any) => e.category || 'General'
  const cats = Array.from(new Set(shown.map(catOf))).sort((a, b) =>
    a === b ? 0 : a === 'General' ? 1 : b === 'General' ? -1 : a.localeCompare(b))
  const effective = shown.find((e) => e.key === selKey) ?? shown[0] ?? null
  const enabledCount = rows.filter((e) => e.enabled).length
  const customCount = rows.filter((e) => e.editable).length

  const railItem = (e: any) => (
    <button
      key={e.key}
      className={'ext-item' + (e.enabled ? ' on' : '') + (effective?.key === e.key ? ' active' : '')}
      // Which row the detail pane is showing was carried by a CSS class alone, so six
      // buttons announced identically. `.on` is a green dot with no text equivalent, which
      // is meaning in colour only — the state goes in the accessible name instead.
      aria-current={effective?.key === e.key ? 'true' : undefined}
      onClick={() => setSelKey(e.key)}
    >
      <span className="dot" />
      <span className="nm">{e.name}</span>
      <span className="visually-hidden">{e.enabled ? '— enabled' : '— disabled'}</span>
      {mktStatus[e.key]?.update_available && <span className="cust" style={{ color: 'var(--accent)' }} role="img" aria-label="Update available" data-tip="Update available"><Icon.update size={13} /></span>}
      {mktStatus[e.key]?.yanked && <span className="cust" style={{ color: 'var(--warn)' }} role="img" aria-label="Removed from marketplace" data-tip="Removed from marketplace"><Icon.warn size={13} /></span>}
      {pubStatus[e.key]?.has_changes && <span className="dot" style={{ background: 'var(--warn)', boxShadow: 'none' }} role="img" aria-label="Unpublished changes" data-tip="Unpublished changes" />}
      {e.editable && <span className="cust">{e.origin === 'marketplace' ? 'Market' : 'Custom'}</span>}
    </button>
  )

  return (
    <>
      <div className="head-row">
        <PageHead icon="extensions" title="Extensions" doc="extensions" sub="Optional packages of extra features." />
        {props.isOperator && (
          <div className="head-actions">
            <button className="ghost" onClick={async () => { if (await leaveCatalog()) setView('marketplace') }}>Marketplace</button>
            <button className="ghost icon-btn" onClick={() => setImporting(true)} data-tip="Import .olx" aria-label="Import .olx"><Icon.download size={16} /></button>
            <button className="primary" onClick={() => void openEditor(null)}><Icon.add size={14} /> New extension</button>
          </div>
        )}
      </div>

      {importing && (
        <ImportDialog
          onClose={() => setImporting(false)}
          onImported={(key) => { setImporting(false); setSelKey(key); ed.reload() }}
        />
      )}

      {updKey && updPreview && (
        <ConsentModal
          preview={updPreview} busy={updBusy} err={updErr}
          title={`Update ${updPreview.name}`}
          subtitle={`Updating ${updPreview.from_version ?? ''} → ${updPreview.to_version ?? ''}. Re-check what it can access before granting.`}
          onClose={() => { setUpdKey(null); setUpdPreview(null); setUpdErr(null) }}
          onInstall={applyUpdate}
        />
      )}

      <div className="ext-wrap">
        <aside className="ext-rail">
          <div className="ext-rail-head"><Text value={q} onChange={setQ} placeholder="Search extensions…" ariaLabel="Search extensions" /></div>
          <Segmented className="ext-seg" ariaLabel="Filter extensions" value={filter} onChange={setFilter}
            options={[
              { value: 'all' as const, label: 'All' },
              { value: 'on' as const, label: 'Enabled' },
              { value: 'custom' as const, label: 'Custom' },
            ]} />
          <div className="ext-list">
            {shown.length === 0 && <div className="ext-empty-rail">No extensions match.</div>}
            {cats.map((cat) => (
              <div key={cat}>
                <div className="ext-glabel">{cat}</div>
                {shown.filter((e) => catOf(e) === cat).map(railItem)}
              </div>
            ))}
          </div>
        </aside>

        <section className="ext-detail">
          {effective ? (
            <ExtensionBoundary key={effective.key} e={effective} isOperator={props.isOperator} onToggle={toggle} onDeleted={() => { setSelKey(null); ed.reload() }}>
              <ExtensionDetail e={effective} isOperator={props.isOperator} onToggle={toggle} onEdit={openEditor} onUpdate={startUpdate} mkt={mktStatus[effective.key]} pub={pubStatus[effective.key]} onPublished={reloadPubStatus} />
            </ExtensionBoundary>
          ) : (
            <div className="ext-overview">
              <div className="ext-stats">
                <div className="ext-stat"><div className="n">{rows.length}</div><div className="l">Available</div></div>
                <div className="ext-stat"><div className="n">{enabledCount}</div><div className="l">Enabled</div></div>
                <div className="ext-stat"><div className="n">{customCount}</div><div className="l">Custom</div></div>
              </div>
              <div>Select an extension to see what it does{props.isOperator ? ', or create your own.' : '.'}</div>
            </div>
          )}
        </section>
      </div>

      <SaveDock dirty={ed.dirty} saver={saver} onReset={ed.reset} onUndo={undoOf(ed, saver)} />
    </>
  )
}
