// Pages that load when they're opened, each in a file of its own. The console fetches them all
// once it has painted (see preloadPages), so opening one is instant; this only waits when
// someone gets there first.

import { lazy, type ComponentType } from 'react'

/** A page's file couldn't be fetched, even after a reload. React keeps that answer for as long
 *  as the console is open, so trying again takes another reload. */
export class PageFileError extends Error {
  constructor(cause: unknown) {
    super(cause instanceof Error ? cause.message : String(cause))
    if (cause instanceof Error) this.name = cause.name
  }
}

const RELOADED = 'olisar_reloaded_for_page'
const loaders: (() => Promise<unknown>)[] = []

/** A page file is named for the release it came from, so a console left open while the bot
 *  updates asks for one that's gone. Reloading brings the new release, with the same page
 *  open. Only once: if the file still can't be had, the page's error boundary says so. */
export function lazyPage<T extends ComponentType<any>>(load: () => Promise<{ default: T }>) {
  loaders.push(load)
  return lazy(async () => {
    try {
      const page = await load()
      sessionStorage.removeItem(RELOADED)
      return page
    } catch (error) {
      if (sessionStorage.getItem(RELOADED)) { sessionStorage.removeItem(RELOADED); throw new PageFileError(error) }
      sessionStorage.setItem(RELOADED, '1')
      window.location.reload()
      return new Promise<never>(() => {})
    }
  })
}

/** Fetch every page, a moment after startup: the browser counts as idle while the console
 *  waits for its first answers, and over remote access these would share the line with them. */
export function preloadPages(): void {
  const start = () => { for (const load of loaders) load().catch(() => {}) }
  setTimeout(() => {
    if ('requestIdleCallback' in window) requestIdleCallback(start, { timeout: 5000 })
    else start()
  }, 2000)
}
