// Members: the profiles the bot builds.

import React, { useId, useRef, useState } from 'react'
import { api } from '../api'
import { botName } from '../botname'
import type { BadgeIconName } from '../icons'
import { confirmDialog } from '../overlays'
import { rectToViewport, uiScale } from '../theme'
import { Badge, Section, Text, serverDate, useAsync } from '../ui'
import { PageHead, Loading } from './page-parts'
import { RoleChip } from './role-chip'

// Abbreviated so the three memory chips are the same size and never wrap — "Preference"
// rendered 60x40 beside 23px siblings and broke mid-word into "Prefere / nce".
const MEMORY_KIND: Record<string, { label: string; icon: BadgeIconName }> = {
  fact: { label: 'Fact', icon: 'info-circle' },
  preference: { label: 'Pref.', icon: 'bookmark-circle' },
  event: { label: 'Event', icon: 'bolt-circle' },
}

// ── Members (the profiles Olisar builds) ─────────────────────────────────────
const MAX_ROLES = 3  // cap role chips per card so they don't overflow
// The "+N" chip on a member card: hover/focus opens a wide, height-capped popup with every
// role. It flips above or below the chip toward whichever side has more room.
type MemberRole = { id: string; name: string }

function RolesChip({ count, roles, colourOf }: { count: number; roles: MemberRole[]; colourOf: (r: MemberRole) => string }) {
  const popId = useId()
  const [open, setOpen] = useState(false)
  const [up, setUp] = useState(false)
  const [right, setRight] = useState(false)
  const ref = useRef<HTMLButtonElement>(null)
  const show = () => {
    const r = ref.current?.getBoundingClientRect()
    if (r) {
      const below = window.innerHeight - r.bottom
      setUp(below < 280 && r.top > below)  // open upward only when there's more room above
      // …and to the left when the 300px card would run off the right edge. innerWidth is
      // viewport px and the card's width is a CSS length, so both go to viewport px before
      // the comparison — the rect only carries the zoom on some engines (see rectScale()).
      setRight(rectToViewport(r.left) + 300 * uiScale() > window.innerWidth - 16)
    }
    setOpen(true)
  }
  return (
    // A real button. This was a bare `tabIndex={0}` span with no role and no name, so a
    // keyboard user landed on something that announced only "+2" — and `.rolepop-wrap`
    // killed the UA outline without providing a replacement, making it the one control in
    // the console you could focus with no indication you had.
    <button ref={ref} type="button" className="tag more rolepop-wrap"
      // The label named the control but overrode the subtree, so the role names inside the
      // popup existed nowhere a screen reader could reach — and they appear nowhere else in
      // the DOM. Name the button by what it hides, and point at the list for the detail.
      aria-label={`${count} more: ${roles.map((r) => r.name).join(', ')}`}
      aria-expanded={open} aria-describedby={open ? popId : undefined}
      onMouseEnter={show} onMouseLeave={() => setOpen(false)} onFocus={show} onBlur={() => setOpen(false)}
      onClick={() => (open ? setOpen(false) : show())}>
      +{count}
      {open && (
        <span id={popId} className={'rolepop ' + (up ? 'up' : 'down') + (right ? ' right' : '')} role="tooltip">
          <span className="rolepop-head">All roles ({roles.length})</span>
          <span className="rolepop-list">{roles.map((r) => <RoleChip key={r.id || r.name} name={r.name} color={colourOf(r)} />)}</span>
        </span>
      )}
    </button>
  )
}

function fmtDate(iso: string | null): string {
  if (!iso) return '—'
  const d = serverDate(iso)
  return isNaN(+d) ? '—' : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

export function Members() {
  const profiles = useAsync<any[]>(api.getProfiles)
  const { data, loading } = profiles
  // Roles come back on the profile as {id, name}; the colour lives on /api/roles. Join by
  // id — role names are not unique in a Discord guild.
  const { data: guildRoles } = useAsync<any[]>(api.getRoles)
  const roleColour = React.useMemo(() => {
    const byId = new Map((guildRoles ?? []).map((r: any) => [String(r.role_id), r.color || '']))
    return (r: MemberRole) => byId.get(String(r.id)) || ''
  }, [guildRoles])
  const [q, setQ] = useState('')
  const [building, setBuilding] = useState<Record<string, boolean>>({})
  const [overrides, setOverrides] = useState<Record<string, string>>({})
  const [errs, setErrs] = useState<Record<string, string>>({})
  if (loading || profiles.error) return <Loading of={profiles} what="the member list" />
  const rows = data ?? []
  const impressionOf = (p: any): string => overrides[p.user_id] ?? p.impression
  const learned = rows.filter((r) => impressionOf(r) || r.memories?.length).length
  const term = q.trim().toLowerCase()
  const shown = term
    ? rows.filter((r) =>
        r.display_name.toLowerCase().includes(term)
        || (r.roles || []).some((x: MemberRole) => (x.name || '').toLowerCase().includes(term))
        || (impressionOf(r) || '').toLowerCase().includes(term))
    : rows

  const build = async (uid: string, name: string, hasExisting: boolean) => {
    // Overwrites what's there and spends model quota. Replacing something you're looking at
    // is worth one question; creating the first one isn't.
    if (hasExisting && !(await confirmDialog({
      title: `Rebuild the impression of ${name}?`,
      message: 'The current impression is replaced with a freshly generated one, and the rebuild uses your model quota.',
      confirmLabel: 'Rebuild',
      cancelLabel: 'Keep the current one',
      tone: 'warning',
    }))) return
    setBuilding({ ...building, [uid]: true })
    setErrs({ ...errs, [uid]: '' })
    try {
      const r = await api.buildImpression(uid)
      if (r.ok) setOverrides((o) => ({ ...o, [uid]: r.impression }))
      else setErrs((e) => ({ ...e, [uid]: r.error || 'Could not build.' }))
    } catch (e: any) {
      setErrs((er) => ({ ...er, [uid]: e?.message || 'Request failed.' }))
    } finally {
      setBuilding((b) => ({ ...b, [uid]: false }))
    }
  }

  return (
    <>
      <PageHead
        icon="members"
        title="Members"
        doc="members"
        sub={`The private impression ${botName()} forms of each member. Anyone can wipe theirs with /forget-me.`}
      />
      <Section stacked title="Profiles" hint={`${rows.length} known · ${learned} with an impression`}>
        {rows.length > 0 && (
          <Text value={q} onChange={setQ} placeholder="Filter by name, role, or impression…" ariaLabel="Filter members by name, role, or impression" />
        )}
        {rows.length === 0 && <div className="empty">No member profiles yet. {botName()} builds them as people talk in channels it remembers.</div>}
        {rows.length > 0 && shown.length === 0 && <div className="empty">No members match “{q}”.</div>}
        {/* A list, not a grid of cards. Three cards across left each one as tall as its
            wordiest neighbour, and a member with nothing learned yet was mostly empty box. */}
        {shown.length > 0 && (
          <div className="member-list">
            {shown.map((p) => {
              const roles: MemberRole[] = p.roles || []
              const extra = roles.length - MAX_ROLES
              const impression = impressionOf(p)
              const busy = !!building[p.user_id]
              return (
                <div className="member-row" key={p.user_id}>
                  <div className="member-who">
                    <div className="member-head">
                      <span className="member-av">
                        {p.avatar
                          ? <img src={p.avatar} alt="" loading="lazy" />
                          : (p.display_name || '?').trim().slice(0, 1).toUpperCase()}
                      </span>
                      <div className="member-id">
                        <span className="member-name">{p.display_name}</span>
                        <span className="member-meta">last seen {fmtDate(p.last_seen)}</span>
                      </div>
                    </div>
                    {roles.length > 0 && (
                      <div className="member-roles">
                        {roles.slice(0, MAX_ROLES).map((r) => (
                          <RoleChip key={r.id || r.name} name={r.name} color={roleColour(r)} />
                        ))}
                        {extra > 0 && <RolesChip count={extra} roles={roles} colourOf={roleColour} />}
                      </div>
                    )}
                  </div>
                  <div className="member-read">
                    {impression
                      ? <div className="member-impression">{impression}</div>
                      : <div className="member-none">No impression yet.</div>}
                    {p.memories?.length > 0 && (
                      <div className="member-memories">
                        {p.memories.map((m: any, i: number) => (
                          <div className="mem" key={i}><Badge icon={MEMORY_KIND[m.kind]?.icon ?? 'info-circle'}>{MEMORY_KIND[m.kind]?.label ?? m.kind}</Badge> {m.content}</div>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="member-actions">
                    {/* The row's only action. As a ghost — transparent fill, transparent
                        border, --text-2 — it read as caption text rather than a control. */}
                    <button disabled={busy} onClick={() => build(p.user_id, p.display_name || 'this member', !!impression)}>
                      {busy ? 'Building…' : impression ? 'Rebuild impression' : 'Create impression'}
                    </button>
                    {errs[p.user_id] && <span className="err sm">{errs[p.user_id]}</span>}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </Section>
    </>
  )
}
