import type { QueryClient } from '@tanstack/react-query'
import { ApiError } from './api'
import { useStreamStatus } from './stream'

/** True in the build for a file host (`vite build --mode public`): there is no API, the answers are files under /data. */
export const PUBLIC_SITE = import.meta.env.VITE_PUBLIC_SITE === '1'

const POLL_MS = 5 * 60_000
const SHARDS_KEPT = 40
const DAY_MS = 86_400_000

interface SiteMode {
  /** Changes when any file does; part of every address, so the files can be cached for good. */
  build: string
  /** The first cell id of each cell file, ascending. */
  shards: number[]
  next_run?: string
}

let mode: Promise<SiteMode> | null = null

async function read(url: string, init?: RequestInit): Promise<Response> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, 'The site is not reachable.')
  }
  if (!res.ok) throw new ApiError(res.status, res.status === 404 ? 'This day is no longer on the site.' : `Request failed (${res.status})`)
  return res
}

function readMode(): Promise<SiteMode> {
  const next = read('/data/mode.json', { cache: 'no-cache' }).then((res) => res.json() as Promise<SiteMode>)
  mode = next
  next.catch(() => {
    if (mode === next) mode = null
  })
  return next
}

async function readPacked(name: string, signal?: AbortSignal): Promise<unknown> {
  const { build } = await (mode ?? readMode())
  const res = await read(`/data/${name}.bin?v=${build}`, { signal })
  return new Response(res.body!.pipeThrough(new DecompressionStream('gzip'))).json()
}

/** The last cell files read, newest last: the next cell someone opens is usually a neighbour. */
const shards = new Map<string, Promise<unknown>>()

async function readCell(folder: string, cell: number): Promise<unknown> {
  const { build, shards: starts } = await (mode ?? readMode())
  let k = starts.length - 1
  while (k > 0 && starts[k]! > cell) k--
  const name = `${folder}/${k}`
  const key = `${build}/${name}`
  const held = shards.get(key) ?? readPacked(name)
  shards.delete(key)
  shards.set(key, held)
  held.catch(() => shards.delete(key))
  if (shards.size > SHARDS_KEPT) shards.delete(shards.keys().next().value!)
  const body = ((await held) as Record<string, unknown>)[cell]
  if (body === undefined) throw new ApiError(404, `Cell ${cell} is not covered on this day.`)
  return body
}

/** The next run a file written earlier names, moved to the first day on which it is still to come. */
export function comingRun(nextRun: string | undefined, now = Date.now()): string | undefined {
  const at = Date.parse(nextRun ?? '')
  if (!nextRun || Number.isNaN(at) || at > now) return nextRun
  const day = Date.parse(nextRun.slice(0, 10)) + Math.ceil((now - at) / DAY_MS) * DAY_MS
  return new Date(day).toISOString().slice(0, 10) + nextRun.slice(10)
}

/** The answer to one of the API's paths, from the files `python -m aetherguard.serve.public_site` writes. */
export async function getFromSite(path: string, signal?: AbortSignal): Promise<unknown> {
  const url = new URL(path, window.location.origin)
  const day = url.searchParams.get('date') ?? ''
  const lead = url.searchParams.get('lead') ?? '0'
  const cell = /^\/risk\/cell\/(\d+)$|^\/api\/cells\/(\d+)\/history$/.exec(url.pathname)
  if (cell) return cell[1] ? readCell(`${day}/cells-${lead}`, Number(cell[1])) : readCell(`${day}/history`, Number(cell[2]))
  switch (url.pathname) {
    case '/api/mode': {
      const site = await readMode()
      return { ...site, next_run: comingRun(site.next_run) }
    }
    case '/api/grid':
      return readPacked(`${day}/grid-${lead}`, signal)
    case '/api/rain':
      return readPacked(`${day}/rain`, signal)
    case '/sensors':
      return readPacked(`${day}/sensors`, signal)
    case '/api/sources/status':
      return readPacked('sources', signal)
    case '/api/places':
    case '/api/basemap':
      return readPacked(url.pathname.slice('/api/'.length), signal)
    default:
      throw new ApiError(404, `${url.pathname} is not on the site.`)
  }
}

/** The file site's stand-in for the event stream: look for a new build now and then, and when the page is shown again. */
export function watchSite(client: QueryClient): void {
  useStreamStatus.getState().set('open')
  const look = async () => {
    if (document.hidden) return
    const before = await mode?.catch(() => null)
    const now = await readMode().catch(() => null)
    if (before && now && before.build !== now.build) {
      shards.clear()
      void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'basemap' && q.queryKey[0] !== 'places' })
    }
  }
  setInterval(() => void look(), POLL_MS)
  document.addEventListener('visibilitychange', () => void look())
}
