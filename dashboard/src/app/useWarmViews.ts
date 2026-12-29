import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { outlinesOf } from '../components/sensors/GaugeMap'
import { reliefOf } from '../components/sensors/relief'
import { useBasemap, useGrid, useMode } from '../data/hooks'
import { sensorsQuery, sourcesStatusQuery } from '../data/sources'
import { whenIdle } from '../lib/idle'
import { useIntro } from '../state/intro'

/** Each view's chart code. */
const CHARTS = [
  () => import('../charts/ShapBars'),
  () => import('../charts/SourcesCompare'),
  () => import('../charts/RainHistory'),
  () => import('../charts/RiskTrend'),
  () => import('../charts/LatencyHistory'),
]

/**
 * True once the first view stands. Building the 3D scene holds up every other drawing for a few hundred ms, so a view
 * that only has it as a backdrop comes first; the map, the landing and the presentation need it at once.
 */
export function useSceneWanted(): boolean {
  const { pathname } = useLocation()
  const mode = useMode()
  const grid = useGrid(mode.data?.latest_date, 0)
  const [up, setUp] = useState(false)
  const now = up || pathname === '/' || pathname === '/map' || pathname === '/deck'
  const answered = mode.isError || mode.data?.latest_date === null || grid.isFetched
  useEffect(() => {
    if (now) setUp(true)
    else if (answered) return whenIdle(() => setUp(true), 1000)
  }, [now, answered])
  return now
}

/** Once the first view stands, fetch what the others open with, so moving between them never waits. */
export function useWarmViews(sceneWanted: boolean): void {
  const client = useQueryClient()
  const introDone = useIntro((s) => s.status === 'done')
  const { pathname } = useLocation()
  // The presentation has no way into the other views.
  const settled = pathname !== '/deck' && introDone && sceneWanted
  const mode = useMode().data
  const date = mode && mode.mode !== 'none' ? mode.latest_date : null
  useEffect(() => {
    if (!settled || date === null) return
    return whenIdle(() => {
      void client.prefetchQuery(sourcesStatusQuery)
      void client.prefetchQuery(sensorsQuery(date))
      // A chart that fails to load here is asked for again by the view that needs it.
      for (const load of CHARTS) load().catch(() => undefined)
    })
  }, [client, settled, date])

  const basemap = useBasemap(settled).data
  useEffect(() => {
    if (!settled || !basemap) return
    const relief = whenIdle(() => reliefOf(basemap))
    const outlines = whenIdle(() => outlinesOf(basemap))
    return () => {
      relief()
      outlines()
    }
  }, [settled, basemap])
}
