import { describe, expect, it } from 'vitest'
import { forecastShortName, sourceName } from './forecastSource'
import type { ForecastSource } from './types'

const ecmwf: ForecastSource = {
  source: 'ecmwf_hres',
  label: 'ECMWF IFS HRES (CC BY 4.0)',
  mapped: false,
  fallback: false,
  cycle: '2026-10-23T18:00:00+00:00',
  attribution: 'Contains ECMWF open data (IFS), licensed CC BY 4.0',
}

describe('the forecast source', () => {
  it('names the source with its licence and shortens it for labels', () => {
    expect(sourceName(ecmwf)).toBe('ECMWF IFS HRES (CC BY 4.0)')
    expect(sourceName(null)).toBeNull()
    expect(forecastShortName(ecmwf)).toBe('ECMWF')
    expect(forecastShortName({ ...ecmwf, source: 'gfs', label: 'GFS fallback' })).toBe('GFS')
    expect(forecastShortName(undefined)).toBe('GFS')
  })
})
