import { QueryClient } from '@tanstack/react-query'
import { gzipSync } from 'node:zlib'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { comingRun } from './publicSite'

const files: Record<string, unknown> = {}
const asked: string[] = []

async function site() {
  vi.stubEnv('VITE_PUBLIC_SITE', '1')
  vi.resetModules()
  return { api: await import('./api'), site: await import('./publicSite') }
}

beforeEach(() => {
  asked.length = 0
  for (const name of Object.keys(files)) delete files[name]
  files['/data/mode.json'] = { mode: 'live', set: 'live', build: 'b1', shards: [10, 20, 30], dates: ['2026-12-29'] }
  vi.stubGlobal('fetch', async (url: string) => {
    asked.push(url)
    const body = files[url]
    if (body === undefined) return new Response('not found', { status: 404 })
    return new Response(url.endsWith('.json') ? JSON.stringify(body) : gzipSync(JSON.stringify(body)))
  })
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('the file site', () => {
  it('reads a cell from the file that holds it, once for all cells of the file', async () => {
    files['/data/2026-12-29/cells-2/1.bin?v=b1'] = { 20: { cell_id: 20 }, 29: { cell_id: 29 } }
    const { api } = await site()
    expect(await api.getJson('/risk/cell/29?date=2026-12-29&set=live&lead=2')).toEqual({ cell_id: 29 })
    expect(await api.getJson('/risk/cell/20?date=2026-12-29&set=live&lead=2')).toEqual({ cell_id: 20 })
    expect(asked).toEqual(['/data/mode.json', '/data/2026-12-29/cells-2/1.bin?v=b1'])
  })

  it('answers the history, the maps and the tables from their files', async () => {
    files['/data/2026-12-29/history/2.bin?v=b1'] = { 31: { cell_id: 31 } }
    files['/data/2026-12-29/grid-3.bin?v=b1'] = { lead: 3 }
    files['/data/places.bin?v=b1'] = { n: 1 }
    const { api } = await site()
    expect(await api.getJson('/api/cells/31/history?date=2026-12-29&set=live&days=30')).toEqual({ cell_id: 31 })
    expect(await api.getJson('/api/grid?date=2026-12-29&lead=3')).toEqual({ lead: 3 })
    expect(await api.getJson('/api/places')).toEqual({ n: 1 })
  })

  it('says 404 for a day or cell the site does not hold', async () => {
    files['/data/2026-12-29/cells-0/0.bin?v=b1'] = { 10: {} }
    const { api } = await site()
    await expect(api.getJson('/api/grid?date=2026-12-01&lead=0')).rejects.toMatchObject({ status: 404 })
    await expect(api.getJson('/risk/cell/11?date=2026-12-29&set=live')).rejects.toMatchObject({ status: 404 })
  })

  it('refreshes the answers when a new build is out', async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] })
    const { api, site: publicSite } = await site()
    await api.getJson('/api/mode')
    const client = new QueryClient()
    const refresh = vi.spyOn(client, 'invalidateQueries').mockResolvedValue()
    publicSite.watchSite(client)
    await vi.advanceTimersByTimeAsync(5 * 60_000)
    expect(refresh).not.toHaveBeenCalled()
    files['/data/mode.json'] = { build: 'b2', shards: [10] }
    await vi.advanceTimersByTimeAsync(5 * 60_000)
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledOnce())
  })
})

describe('comingRun', () => {
  const written = '2026-12-30T11:00:00+05:30'
  it.each([
    ['2026-12-29T12:00:00+05:30', written],
    ['2026-12-30T11:30:00+05:30', '2026-12-31T11:00:00+05:30'],
    ['2027-01-02T10:00:00+05:30', '2027-01-02T11:00:00+05:30'],
  ])('seen at %s names %s', (now, expected) => {
    expect(comingRun(written, Date.parse(now))).toBe(expected)
  })
})
