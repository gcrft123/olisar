import { useEffect, useState } from 'react'
import { api } from '../api'
import { Icon } from '../icons'
import { confirmDialog, promptDialog, toast } from '../overlays'
import { Badge, Spinner, Text, usePoll } from '../ui'
import { ConsentModal } from './extension-consent'
import { ReportModal } from './extension-report'

// Browse the marketplace registry and install via the shared consent flow. The bot
// proxies to the registry and re-verifies every bundle locally before installing.
export function Marketplace(props: { onBack: () => void; onInstalled: (key: string) => void }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState<string | null>(null)
  const [sel, setSel] = useState<any>(null)
  const [preview, setPreview] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [perr, setPerr] = useState<string | null>(null)
  const [pubInfo, setPubInfo] = useState<any>(null)
  const [report, setReport] = useState<any>(null)

  const runSearch = async () => {
    setLoading(true); setErr(null)
    try { const d = await api.marketplaceSearch(q); setResults(d.results || []) }
    catch (e: any) { setErr(e.message) } finally { setLoading(false) }
  }
  useEffect(() => { runSearch(); api.marketplacePublisher().then(setPubInfo).catch(() => {}) }, []) // initial load

  // Verification runs on the registry, in a browser: open its Discord sign-in, then check back
  // until the registry counts this publisher as verified (its link lasts 10 minutes).
  const [verifying, setVerifying] = useState(false)
  usePoll(async () => {
    const info = await api.marketplacePublisher()
    setPubInfo(info)
    if (info?.verified) {
      setVerifying(false)
      toast('Verified with Discord. Your published extensions now show a verified badge.', 'success')
    }
  }, 3000, verifying)
  useEffect(() => {
    if (!verifying) return
    const t = window.setTimeout(() => setVerifying(false), 10 * 60 * 1000)
    return () => window.clearTimeout(t)
  }, [verifying])
  const verify = async () => {
    try {
      const { url } = await api.marketplaceVerifyStart()
      window.open(url, '_blank', 'noopener')
      setVerifying(true)
    } catch (e: any) {
      toast(e?.message || 'Couldn’t start Discord verification', 'danger')
    }
  }

  const openInstall = async (item: any) => {
    setSel(item); setPreview(null); setPerr(null); setBusy(true)
    try {
      const p = await api.marketplaceInstallPreview({ namespace: item.namespace, name: item.name, version: item.version })
      setPreview(p)
    } catch (e: any) { setPerr(e.message); setSel(null); toast('Couldn’t load: ' + e.message, 'danger') } finally { setBusy(false) }
  }
  const doInstall = async (granted: string[]) => {
    if (!sel) return
    setBusy(true); setPerr(null)
    try {
      const r = await api.marketplaceInstall({ namespace: sel.namespace, name: sel.name, version: sel.version, granted_permissions: granted })
      toast('Extension installed', 'success')
      props.onInstalled(r.key)
    } catch (e: any) { setPerr(e.message); setBusy(false) }
  }
  const doYank = async (item: any) => {
    if (!(await confirmDialog({
      title: `Yank ${item.id}?`,
      message: "It'll stop appearing in the marketplace for everyone.",
      confirmLabel: 'Yank',
      tone: 'danger',
      requirePhrase: { phrase: `yank ${item.id}` },
    }))) return
    try { await api.marketplaceYank(item.name); await runSearch() }  // whole extension, all versions
    catch (e: any) { toast('Yank failed: ' + e.message, 'danger') }
  }
  const changeHandle = async () => {
    const h = (await promptDialog({
      title: 'Change publisher handle',
      message: 'Your new namespace in the marketplace: 2 to 64 characters, a-z 0-9 _ -. Verification carries over.',
      prompt: { defaultValue: pubInfo?.handle || '', placeholder: 'handle' },
      confirmLabel: 'Change handle',
    }))?.trim()
    if (!h || h === pubInfo?.handle) return
    try { await api.marketplaceRegister(h); setPubInfo(await api.marketplacePublisher()); await runSearch() }
    catch (e: any) { toast('Couldn’t change handle: ' + e.message, 'danger') }
  }

  return (
    <>
      <div className="mkt-head">
        <button className="ghost" onClick={props.onBack}><Icon.arrowLeft size={15} /> Back</button>
        <form className="mkt-search" onSubmit={(e) => { e.preventDefault(); runSearch() }}>
          <Text value={q} onChange={setQ} placeholder="Search the marketplace…" ariaLabel="Search the marketplace" />
          <button type="submit">Search</button>
        </form>
      </div>

      {pubInfo?.registered && (
        <div className="mkt-pubbar">
          <span>Publishing as <code>{pubInfo.handle}</code></span>
          {pubInfo.verified
            ? <Badge tone="success" icon="verified-check">Discord-verified</Badge>
            : <button className="ghost" onClick={verify}>
                {verifying ? <><span className="spinner" /> Finish in your browser</> : 'Verify with Discord'}
              </button>}
          <span className="grow" />
          <button className="ghost" onClick={changeHandle}>Change handle</button>
        </div>
      )}

      {loading ? <Spinner /> : err ? (
        <div className="settings-err" role="alert">{err}</div>
      ) : results.length === 0 ? (
        <div className="ext-overview"><div>No extensions found.</div></div>
      ) : (
        // A list, like Members: a grid of twelve boxed cards was twelve more borders around
        // what is really a name, a line of description and an Install button.
        <div className="mkt-list">
          {results.map((r) => (
            <div key={r.id} className="mkt-row">
              <div className="mkt-main">
                <div className="mkt-titleline">
                  <span className="mkt-name">{r.name}</span>
                  <span className="import-ver">v{r.version}</span>
                  <Badge icon="hashtag-circle">{r.category}</Badge>
                  {r.publisher_verified
                    ? <Badge tone="success" icon="verified-check">{r.publisher}</Badge>
                    : <Badge icon="user-circle">{r.publisher || 'Unknown publisher'}</Badge>}
                </div>
                {r.description && <div className="mkt-desc">{r.description}</div>}
                {r.permissions?.length > 0 && (
                  <div className="mkt-perms">{r.permissions.map((p: string) => <span key={p} className="tag">{p}</span>)}</div>
                )}
              </div>
              <div className="mkt-card-foot">
                <button className="danger icon-btn sm" data-tip="Report this extension" onClick={() => setReport(r)} aria-label="Report"><Icon.flag size={15} /></button>
                {pubInfo?.handle && r.publisher === pubInfo.handle && (
                  <button className="danger" onClick={() => doYank(r)}>Yank</button>
                )}
                {/* Not primary: a grid of twelve cards was a grid of twelve primaries, and
                    the page lost its one loudest control. Install here opens the consent
                    screen — the primary lives there, on the button that actually installs. */}
                {/* Opening the consent screen runs this bot's own risk review first, which
                    takes a few seconds the first time; say so rather than sit disabled. */}
                <button onClick={() => openInstall(r)} disabled={busy && sel?.id === r.id}>
                  {busy && sel?.id === r.id && !preview ? <><span className="spinner" /> Reviewing…</> : 'Install'}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {sel && preview && (
        <ConsentModal
          preview={preview} busy={busy} err={perr}
          title="Install from marketplace" subtitle="Review what it adds and what it can access before granting."
          onClose={() => { setSel(null); setPreview(null); setPerr(null) }} onInstall={doInstall}
        />
      )}

      {report && <ReportModal target={report} onClose={() => setReport(null)} />}
    </>
  )
}
