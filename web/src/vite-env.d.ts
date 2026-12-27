/// <reference types="vite/client" />

interface Window {
  /** API reads started before the script loaded (early.ts), by path. `guild` is the server
   *  one was asked for, '' when it's the same for all of them. */
  __olisarEarly?: Map<string, { guild: string; res: Promise<Response> }>
}
