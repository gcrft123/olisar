// Pieces of the setup wizard that the console's settings, the bot list and the server panel use
// too. Apart from setup.tsx so the console doesn't download the wizard to show them.
import { Fragment, useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { CopyGlyph, Icon } from './icons'
import { toast } from './overlays'
import { Badge, copyText } from './ui'

// A code-preview box (DESIGN.md CodeBlock) with a copy button that flips to a check. `off`:
// what's in it stands in for something not ready yet, so it's dimmed and can't be copied.
export function Cb({ file, code, off }: { file: string; code: string; off?: boolean }) {
  const [done, setDone] = useState(false)
  return (
    <div className={'codeblock' + (off ? ' off' : '')}>
      <div className="head">
        <span className="file">{file}</span>
        <button
          type="button"
          className="cb-copy"
          disabled={off}
          aria-label="Copy"
          data-tip={done ? 'Copied' : 'Copy'}
          onClick={async () => {
            if (!(await copyText(code))) { toast('Couldn’t copy. Select the text to copy it yourself.', 'danger'); return }
            setDone(true); setTimeout(() => setDone(false), 1400)
          }}
        >
          <CopyGlyph copied={done} />
        </button>
      </div>
      <pre><code>{code}</code></pre>
    </div>
  )
}

// The app's SSH public key, fetched lazily when `enabled` (generated on first backend call).
// Surfaces loading/error/retry so the key box never sticks on "generating…" if the fetch
// hangs or fails (the fetch itself carries a timeout via api.serverPubkey). Each bot has its
// own key: `botId` names one that isn't the bot on screen.
export function usePubkey(enabled: boolean, botId?: string) {
  const [pubkey, setPubkey] = useState('')
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')
  const retry = useCallback(() => {
    setLoading(true); setErr('')
    ;(botId ? api.botPubkey(botId) : api.serverPubkey())
      .then((r: any) => setPubkey(r.public_key || ''))
      .catch((e: any) => setErr(e?.message || 'Couldn’t generate the SSH key.'))
      .finally(() => setLoading(false))
  }, [botId])
  useEffect(() => { if (enabled && !pubkey && !loading && !err) retry() }, [enabled, pubkey, loading, err, retry])
  return { pubkey, loading, err, retry }
}

// Renders the SSH public key with the three states: loading → "generating…", error → message +
// Retry, ready → a copyable code box. Shared by the setup deploy step and the reconnect screens.
export function PubkeyBox({ state }: { state: ReturnType<typeof usePubkey> }) {
  if (state.err) {
    return (
      <div className="pubkey-err">
        <span className="err">{state.err}</span>
        <button className="ghost" onClick={state.retry}>Retry</button>
      </div>
    )
  }
  const ready = !!state.pubkey && !state.loading
  return <Cb file="app SSH public key" code={ready ? state.pubkey : 'generating…'} off={!ready} />
}

export function CopyText({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false)
  return (
    <button className="ghost" onClick={async () => {
      if (!(await copyText(text))) { toast(`Couldn’t copy it: ${text}`, 'danger'); return }
      setDone(true); setTimeout(() => setDone(false), 1200)
    }}>
      {done ? <><Icon.check size={13} weight="Bold" /> Copied</> : label}
    </button>
  )
}

// A redirect URL to register, ticked off once Discord lists it.
export function RedirectRow({ url, added }: { url: string; added: boolean }) {
  return (
    <div className="redirect-box">
      <span>{url}</span>
      {added
        ? <span className="wiz-pop"><Badge tone="success" icon="check-circle">Added</Badge></span>
        : <CopyText text={url} />}
    </div>
  )
}

// The chevron a `<details className="disclosure">` turns (the same one as ui.tsx Disclosure).
export function DisclosureChev() {
  return (
    <span className="disclosure-chev" aria-hidden="true">
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M9 6l6 6-6 6" /></svg>
    </span>
  )
}

// Tailscale's errors end in a help link, which as plain text had to be retyped.
export function Linkified({ text }: { text: string }) {
  return (
    <>
      {text.split(/(https?:\/\/\S+)/g).map((part, i) => {
        if (!/^https?:\/\//.test(part)) return part
        const url = part.replace(/[.,;:]+$/, '')
        return <Fragment key={i}><a href={url} target="_blank" rel="noreferrer">{url}</a>{part.slice(url.length)}</Fragment>
      })}
    </>
  )
}
