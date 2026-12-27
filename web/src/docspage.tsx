import { useEffect, useRef, useState } from 'react'
import { DOCS, DOC_GROUPS } from './docs'
import { hasFeedbackHost, openFeedback } from './feedback'
import { Icon } from './icons'
import { Markdown } from './ui'

const SITE_DOCS = 'https://gcrft123.github.io/olisar/docs.html'

// ── Docs (OpenClaw-style: left nav · content · on-this-page) ─────────────────

export default function Docs(props: { onNavigate?: (tab: string) => void; embedded?: boolean; start?: string }) {
  // The open section lives in the URL (#/docs/<id>), so it can be bookmarked, shared and
  // survive a reload. It used to be component state only: every reload — and every click on
  // a "On this page" anchor, which overwrote the route with a bare #slug — landed the reader
  // back on "What Olisar is".
  //
  // `embedded` is the first-run screens' docs drawer (onboarding.tsx), which isn't a route:
  // it opens at `start` and leaves the address alone, since the console's tab routing reads it
  // and would open on the docs after setup.
  const { embedded, start } = props
  const known = (id?: string) => !!id && DOCS.some((d) => d.id === id)
  const docFromHash = () => {
    const seg = decodeURIComponent(location.hash.replace(/^#\/?/, '')).split('?')[0].split('/')[1]
    return seg && known(seg) ? seg : DOCS[0].id
  }
  const [active, setActive] = useState(() => (embedded ? (known(start) ? start! : DOCS[0].id) : docFromHash()))
  useEffect(() => { if (embedded && known(start)) setActive(start!) }, [embedded, start])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (embedded) return
    const cur = decodeURIComponent(location.hash.replace(/^#\/?/, '')).split('?')[0]
    if (cur !== 'docs/' + active) history.replaceState(null, '', '#/docs/' + active)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active])
  useEffect(() => {
    if (embedded) return
    const onPop = () => setActive(docFromHash())
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  // The palette can name a section directly; jumping there is the whole point of indexing
  // the docs body rather than only its title.
  useEffect(() => {
    if (embedded) return
    const go = (e: Event) => {
      const id = (e as CustomEvent).detail
      if (DOCS.some((d) => d.id === id)) setActive(id)
    }
    window.addEventListener('olisar:goto-doc', go)
    return () => window.removeEventListener('olisar:goto-doc', go)
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  const [q, setQ] = useState('')
  const shellRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    // Embedded, the drawer around it is what scrolls.
    if (embedded) shellRef.current?.parentElement?.scrollTo({ top: 0 })
    else window.scrollTo({ top: 0 })
  }, [active])  // eslint-disable-line react-hooks/exhaustive-deps

  const section = DOCS.find((s) => s.id === active) ?? DOCS[0]
  // Linear order follows the grouped sidebar, not the raw DOCS array, so the
  // prev/next buttons match what's shown in the nav.
  const order = DOC_GROUPS.flatMap((g) => g.ids)
  const oidx = order.indexOf(section.id)
  const prev = DOCS.find((s) => s.id === order[oidx - 1])
  const next = DOCS.find((s) => s.id === order[oidx + 1])

  const term = q.trim().toLowerCase()
  const matches = (s: { title: string; body: string }) =>
    !term || s.title.toLowerCase().includes(term) || s.body.toLowerCase().includes(term)

  // In-doc links: `tab:id` jumps to a dashboard settings tab; `#id` jumps to another
  // doc page (or scrolls to a heading on the current one).
  const goLink = (url: string) => {
    if (url.startsWith('tab:')) { props.onNavigate?.(url.slice(4)); return }
    const id = url.replace(/^#/, '')
    const heading = document.getElementById(id)
    if (DOCS.some((s) => s.id === id)) setActive(id)
    else if (heading) heading.scrollIntoView({ behavior: 'smooth', block: 'start' })
    // The Setup pages are only on the public site, so a link to one opens it there.
    else window.open(SITE_DOCS + '#' + id, '_blank', 'noreferrer')
  }

  return (
    // Two panes: the section nav and the article. The "On this page" rail is gone; the
    // article takes its width instead.
    <div className="docs-shell" ref={shellRef}>
      <nav className="docs-nav" aria-label="Documentation">
        <input
          className="docs-search"
          type="text"
          value={q}
          placeholder="Search docs…"
          aria-label="Search docs"
          onChange={(e) => setQ(e.target.value)}
        />
        {term && !DOCS.some(matches) && (
          <p className="docs-nofind">No section mentions “{q.trim()}”.</p>
        )}
        {DOC_GROUPS.map((g) => {
          const items = g.ids
            .map((id) => DOCS.find((s) => s.id === id))
            .filter((s): s is (typeof DOCS)[number] => !!s && matches(s))
          if (!items.length) return null
          return (
            <div className="docs-group" key={g.label}>
              <div className="docs-nav-label">{g.label}</div>
              {items.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  className={'docs-nav-item' + (s.id === active ? ' active' : '')}
                  aria-current={s.id === active ? 'page' : undefined}
                  onClick={() => setActive(s.id)}
                >
                  {s.title}
                </button>
              ))}
            </div>
          )
        })}
      </nav>

      {/* A plain div, not <main>: the console already has one <main> around the whole page,
          and a nested second one leaves assistive tech two "main content" targets. */}
      <div className="docs-content">
        <h1 className="docs-title">{section.title}</h1>
        {/* Before setup there are no console pages to link to, so, as on the docs site, a
            `tab:` link reads as its words. */}
        <Markdown md={embedded ? section.body.replace(/\[([^\]]+)\]\(tab:[^)]+\)/g, '$1') : section.body} onDocLink={goLink} />
        <div className="docs-prevnext">
          {prev ? (
            <button className="ghost" onClick={() => setActive(prev.id)}><Icon.arrowLeft size={15} /> {prev.title}</button>
          ) : <span />}
          {next ? (
            <button className="ghost" onClick={() => setActive(next.id)}>{next.title} <Icon.arrowRight size={15} /></button>
          ) : <span />}
        </div>
        {/* The only place a question has a home: everywhere else Feedback opens as a bug
            report or general feedback, and a reader who got lost here has neither. */}
        {hasFeedbackHost() && (
          <p className="docs-ask">
            Something unclear or missing?{' '}
            <button className="linklike" onClick={() => openFeedback({
              category: 'Question',
              message: `About the “${section.title}” page in the docs:\n\n`,
            })}>Ask the team</button>
          </p>
        )}
      </div>

    </div>
  )
}
