// A saved key's field, on the API keys page and on an extension that has keys of its own.

import { useState, type ReactNode } from 'react'
import { api } from '../api'
import { Icon } from '../icons'
import { confirmDialog, toast } from '../overlays'
import { Badge, Field, useFieldIds } from '../ui'

// `value` autofills the field from the operator's environment on a local request
// (the backend only sends it over loopback) — same as the first-run wizard.
export type KeyStatus = { dashboard: boolean; env: boolean; value?: string }

// A key input is a plain <input> rather than <Text> because it carries autoComplete/spellCheck
// of its own — so it has to claim the enclosing Field's ids by hand.
//
// Masked by default. These are secrets: the page's own header says a saved key is never
// shown again, and the app calls itself a secure console — but the field rendered a pasted
// Gemini key in full, at 13.5px, for anyone screen-sharing or recording. Reveal is a
// deliberate act, and it re-masks on blur so a revealed key can't be left on screen.
function KeyInput(props: { value: string; placeholder: string; onChange: (v: string) => void }) {
  const f = useFieldIds()
  const [shown, setShown] = useState(false)
  return (
    <div className="key-input">
      <input
        type={shown ? 'text' : 'password'}
        id={f?.id}
        aria-labelledby={f?.labelId}
        aria-describedby={f?.descId}
        autoComplete="off"
        spellCheck={false}
        className="mono"
        placeholder={props.placeholder}
        value={props.value}
        onChange={(e) => props.onChange(e.target.value)}
        onBlur={() => setShown(false)}
      />
      {!!props.value && (
        <button
          type="button"
          className="ghost icon-btn key-reveal"
          onClick={() => setShown((v) => !v)}
          data-tip={shown ? 'Hide' : 'Reveal'}
          aria-label={shown ? 'Hide the key' : 'Reveal the key'}
          aria-pressed={shown}
        >
          {shown ? <Icon.eyeOff size={16} /> : <Icon.eye size={16} />}
        </button>
      )}
    </div>
  )
}

export function KeyField(props: {
  fieldKey: string
  label: string
  desc: ReactNode
  status: KeyStatus
  value: string
  example?: string
  onChange: (v: string) => void
  onClear: () => void
  /** Whether the key works, under its status (see useKeyCheck). */
  check?: ReactNode
}) {
  const s = props.status
  // The placeholder is an example, never the status: a placeholder disappears the moment
  // you type, so "a key is already saved" vanished exactly as you were about to overwrite
  // it. Status is a persistent line under the field instead.
  const placeholder = props.example || 'Paste your key'
  // One statement of state per field. The badge already says "Saved"; repeating it in a
  // sentence and again beside a trash icon said the same thing three ways, four fields over.
  const state = s.dashboard
    ? 'Leave blank to keep it.'
    : s.env
      ? 'Coming from this machine’s environment — paste to override.'
      : ''
  return (
    <Field label={props.label} desc={props.desc}>
      <KeyInput placeholder={placeholder} value={props.value} onChange={props.onChange} />
      <div className="key-status">
        {s.dashboard ? (
          <>
            {/* "set in dashboard" read equally as "done" and as an instruction to go do it. */}
            <Badge tone="success" icon="check-circle">Saved</Badge>
            <button className="ghost icon-btn" onClick={props.onClear} data-tip="Remove this key" aria-label={`Remove the saved ${props.label}`}>
              <Icon.trash size={16} />
            </button>
          </>
        ) : s.env ? (
          <Badge icon="round-arrow-down">From environment</Badge>
        ) : (
          <Badge icon="minus-circle">Not set</Badge>
        )}
        {state && <span className="key-state">{state}</span>}
      </div>
      {props.check}
    </Field>
  )
}

// Removing a saved key is the only unrecoverable action where keys are edited — the keys
// page says outright that a key is never shown again — so it always asks first.
export async function removeKey(field: string, label: string): Promise<boolean> {
  const ok = await confirmDialog({
    title: `Remove the saved ${label}?`,
    message: 'The stored value is erased and cannot be shown or recovered from the console. You’ll need to paste the key again to restore it.',
    confirmLabel: 'Remove key',
    cancelLabel: 'Keep it',
    tone: 'danger',
  })
  if (ok !== true) return false
  await api.clearKey(field)
  toast(`${label} removed.`, 'neutral')
  return true
}
