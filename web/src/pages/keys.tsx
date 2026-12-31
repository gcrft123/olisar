import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { botName } from '../botname'
import { Icon } from '../icons'
import {
  Badge, Field, Num, SaveDock, Section, Select, Toggle, useAsync, useDirtyGuard, useSaver,
} from '../ui'
import { KeyField, removeKey, type KeyStatus } from './key-fields'
import { PageHead, Loading } from './page-parts'

// Checks a key once typing pauses: the typed value, or the saved one when nothing is typed,
// so the page says whether the key in use actually works rather than only that one is set.
// `dep` is what was typed; only the answer for the latest value lands.
function useKeyCheck<T>(dep: string, run: () => Promise<T>): { checking: boolean; result: T | null } {
  const [st, setSt] = useState<{ checking: boolean; result: T | null }>({ checking: true, result: null })
  const seq = useRef(0)
  const runRef = useRef(run)
  runRef.current = run
  useEffect(() => {
    const n = ++seq.current
    setSt((prev) => ({ ...prev, checking: true }))
    const t = setTimeout(() => {
      runRef.current()
        .then((r) => { if (n === seq.current) setSt({ checking: false, result: r }) })
        .catch(() => { if (n === seq.current) setSt({ checking: false, result: null }) })
    }, 450)
    return () => clearTimeout(t)
  }, [dep])
  return st
}

// A key check's result under its field. `bad` null means there's nothing to say: no key, or
// the service couldn't be reached to ask. `works` replaces the plain "Works".
function KeyCheckLine(props: { checking: boolean; ok: boolean | null; bad: string; next?: string; works?: string }) {
  if (props.checking) return <div className="check-line" role="status"><span className="spinner" /> Checking…</div>
  if (props.ok) return <div className="check-line ok" role="status"><Icon.check size={14} weight="Bold" /> {props.works ?? 'Works'}</div>
  // A step still to take, not a mistake: said plainly rather than in red.
  if (props.ok === false && props.next) return <div className="check-line" role="status">{props.next}</div>
  if (props.ok === false && props.bad) return <div className="check-line err" role="alert">{props.bad}</div>
  return null
}

type BillingSettings = {
  monthly_budget_usd: number; budget_action: 'stop' | 'cheapest'; gemini_images: boolean
  routing_free: boolean; routing_paid: boolean; routing_pro: boolean
}
type Billing = BillingSettings & { tier: 'free' | 'paid' | null; checked_at: string | null }

export function ApiKeys() {
  const keys = useAsync<Record<string, KeyStatus>>(api.getKeys)
  const { data, loading, reload } = keys
  // Whether the saved Gemini key has billing on, and the settings that only matter if it
  // does. A failed read leaves them off the page rather than blocking the keys.
  const billing = useAsync<Billing>(api.getBilling)
  const [edits, setEdits] = useState<Record<string, string>>({})
  const [bEdits, setBEdits] = useState<Partial<BillingSettings>>({})
  // Bumped when a key is saved or removed, so the checks run again on what's now in use.
  const [keyVersion, setKeyVersion] = useState(0)
  const saver = useSaver(async () => {
    const body: Record<string, string> = {}
    for (const [k, v] of Object.entries(edits)) if (v.trim()) body[k] = v.trim()
    if (Object.keys(body).length) await api.putKeys(body)
    if (Object.keys(bEdits).length) await api.putBilling(bEdits)
    setEdits({})
    setBEdits({})
    if (Object.keys(body).length) setKeyVersion((n) => n + 1)
    reload()
    billing.reload()
  })
  // These must run before the loading return: a hook called only on the render where data
  // has arrived is a different hook count than the render before it, which is a hard React
  // crash rather than a degraded page. `edits` exists from the first render, so there is
  // nothing to wait for.
  const bChanged = Object.entries(bEdits).some(([k, v]) => billing.data?.[k as keyof BillingSettings] !== v)
  const dirty = Object.values(edits).some((v) => v.trim() !== '') || bChanged
  useDirtyGuard(() => dirty)   // not useEditable-backed, so register by hand
  const typed = (k: string) => (edits[k] ?? '').trim()
  // The Gemini check asks Google about billing afresh each time, not from the answer the
  // bot keeps for a day, since turning billing on or off is why someone comes here.
  const gemini = useKeyCheck(
    typed('gemini_api_key') + '|' + keyVersion,
    () => api.checkGeminiKey(typed('gemini_api_key')),
  )
  const cf = useKeyCheck(
    typed('cloudflare_api_token') + '|' + typed('cloudflare_account_id') + '|' + keyVersion,
    () => api.checkCloudflareKey(typed('cloudflare_api_token'), typed('cloudflare_account_id')),
  )
  // That fresh answer can land after the billing settings were read from the old one. When
  // it disagrees about the saved key, read them again (once per answer, so a tier the
  // settings can't learn doesn't loop).
  const synced = useRef<unknown>(null)
  useEffect(() => {
    const r = gemini.result as any
    if (!r?.tier || typed('gemini_api_key') || !billing.data || synced.current === r) return
    synced.current = r
    if (r.tier !== billing.data.tier) billing.refresh().catch(() => {})
  }, [gemini.result, billing.data])  // eslint-disable-line react-hooks/exhaustive-deps
  // A token that can read its own account answers with the ID, so it's filled in rather than
  // asked for. Cloudflare's Workers AI token can't, which is why the field is still here.
  const found = (cf.result as any)?.account_id
  useEffect(() => {
    if (found && !typed('cloudflare_account_id')) setEdits((e) => ({ ...e, cloudflare_account_id: found }))
  }, [found])  // eslint-disable-line react-hooks/exhaustive-deps

  if (loading || !data) return <Loading of={keys} what="the key status" />
  const set = (k: string, v: string) => setEdits({ ...edits, [k]: v })
  // Autofilled from the environment (local-only) unless the operator has edited the field.
  const val = (k: string) => edits[k] ?? (data[k]?.value ?? '')
  // Removing a saved key used to be the one destructive control in the console with no
  // guard: one stray click on the Gemini row took the bot mute with nothing to undo.
  const clear = async (k: string, label: string) => {
    if (!(await removeKey(k, label))) return
    setKeyVersion((n) => n + 1)
    reload()
    billing.reload()
  }
  const st = (k: string): KeyStatus => data[k] ?? { dashboard: false, env: false }
  const A = (href: string, text: string) => <a href={href} target="_blank" rel="noreferrer">{text}</a>
  const g = gemini.result as any
  const c = cf.result as any
  const cfBad = (field: 'token' | 'account') => (c?.set && c.ok === false && c.problem === field)
  const b = billing.data
  const setB = <K extends keyof BillingSettings>(k: K, v: BillingSettings[K]) => setBEdits({ ...bEdits, [k]: v })
  const bval = <K extends keyof BillingSettings>(k: K): BillingSettings[K] => (bEdits[k] ?? b?.[k]) as BillingSettings[K]
  // The saved key's tier: what the budget and Gemini images depend on.
  const paid = b?.tier === 'paid'
  const geminiImages = paid && !!bval('gemini_images')
  // Model routing keeps one switch per tier, so turning billing on brings back the choice
  // made for it. Until Google has said which tier the key is on, it's the free one's.
  const routingKey: 'routing_paid' | 'routing_free' = paid ? 'routing_paid' : 'routing_free'

  return (
    <>
      <PageHead
        icon="keys" doc="keys"
        title="API keys"
        sub="One set of keys powers every server on this install. Once saved, a key is never shown again."
      />

      {/* Required first, then the optional one. The UEX key lives on the Star Citizen
          extension's page, since nobody without the extension needs it. */}
      <Section title="Google Gemini" hint={`Required. Powers everything ${botName()} says.`}>
        <KeyField
          fieldKey="gemini_api_key"
          label="Gemini API key"
          desc={<>Create a key in {A('https://aistudio.google.com/apikey', 'Google AI Studio → Get API key')}.</>}
          status={st('gemini_api_key')}
          value={val('gemini_api_key')}
          example="AQ.…"
          onChange={(v) => set('gemini_api_key', v)}
          onClear={() => clear('gemini_api_key', 'Gemini API key')}
          check={g?.set !== false && (
            <KeyCheckLine
              checking={gemini.checking}
              ok={g?.ok ?? null}
              bad={typed('gemini_api_key') ? 'Google didn’t accept that key.' : 'Google no longer accepts the saved key.'}
              works={g?.tier === 'paid' ? 'Works · billing on' : g?.tier === 'free' ? 'Works · free tier' : undefined}
            />
          )}
        />
        {/* A budget only means something once Google charges for the key. */}
        {paid && (
          <>
            <Field label="Monthly budget" desc="Warns at 80%. 0 is no budget.">
              <Num value={bval('monthly_budget_usd')} onChange={(v) => setB('monthly_budget_usd', v)} min={0} step={5} unit="USD" def={0} />
            </Field>
            <Field label="At the budget">
              <Select
                value={bval('budget_action')}
                onChange={(v) => setB('budget_action', v as BillingSettings['budget_action'])}
                options={[
                  { value: 'cheapest', label: 'Keep replying on the cheapest model' },
                  { value: 'stop', label: 'Stop until next month' },
                ]}
              />
            </Field>
          </>
        )}
        {b && (
          <Field
            label="Model routing"
            desc="Automatically routes to the best model for each request."
          >
            <Toggle value={!!bval(routingKey)} onChange={(v) => setB(routingKey, v)} />
          </Field>
        )}
        {/* Pro only answers through routing's deep tier, and only on a billed key. */}
        {paid && bval('routing_paid') && (
          <Field
            label="Use Gemini Pro for hard questions"
            desc={<>Smarter but slower and more expensive. See <button className="linklike" onClick={() => window.dispatchEvent(new CustomEvent('olisar:open-doc', { detail: 'models' }))}>Docs</button> for more information on pricing.</>}
          >
            <Toggle value={!!bval('routing_pro')} onChange={(v) => setB('routing_pro', v)} />
          </Field>
        )}
        {b && (
          <Field
            label="Make images with Gemini"
            desc={paid ? 'About 3¢ an image.' : undefined}
            badge={paid ? undefined : <Badge icon="minus-circle">Needs billing</Badge>}
          >
            <Toggle value={geminiImages} onChange={(v) => setB('gemini_images', v)} disabled={!paid} />
          </Field>
        )}
      </Section>
      <Section
        title="Cloudflare Workers AI"
        hint={geminiImages
          ? 'Optional. Makes images if Gemini can’t.'
          : `Optional. Turns on image generation. Without it, ${botName()} says it can't make images.`}
      >
        <KeyField
          fieldKey="cloudflare_api_token"
          label="API token"
          desc={<>On Cloudflare’s {A('https://dash.cloudflare.com/?to=/:account/ai/workers-ai', 'Workers AI page')}, choose <strong>Use REST API</strong>, then <strong>Create a Workers AI API Token</strong>.</>}
          status={st('cloudflare_api_token')}
          value={val('cloudflare_api_token')}
          example="cloudflare api token"
          onChange={(v) => set('cloudflare_api_token', v)}
          onClear={() => clear('cloudflare_api_token', 'Cloudflare API token')}
          check={!cf.checking && cfBad('token') && <KeyCheckLine checking={false} ok={false} bad="Cloudflare didn’t accept that token." />}
        />
        <KeyField
          fieldKey="cloudflare_account_id"
          label="Account ID"
          desc="Shown on the same page, beside the token."
          status={st('cloudflare_account_id')}
          value={val('cloudflare_account_id')}
          example="cloudflare account id"
          onChange={(v) => set('cloudflare_account_id', v)}
          onClear={() => clear('cloudflare_account_id', 'Cloudflare account ID')}
          check={c?.set !== false && !cfBad('token') && (
            <KeyCheckLine
              checking={cf.checking}
              ok={c?.ok ?? null}
              bad="That token can’t use this account."
              next={val('cloudflare_account_id') || st('cloudflare_account_id').dashboard || st('cloudflare_account_id').env
                ? undefined
                : 'Paste the account ID too.'}
            />
          )}
        />
      </Section>

      <SaveDock dirty={dirty} saver={saver} onReset={() => { setEdits({}); setBEdits({}) }} />
    </>
  )
}
