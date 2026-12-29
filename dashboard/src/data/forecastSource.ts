import type { ForecastSource } from './types'

/** The forecast rain source as one phrase with its licence ("ECMWF IFS HRES (CC BY 4.0)", "GFS fallback"); null when unknown. */
export function sourceName(source: ForecastSource | null | undefined): string | null {
  return source?.label ?? null
}

/** Short name of the forecast rain source for a label or a bar: "ECMWF" or "GFS" (GFS when the run did not say). */
export function forecastShortName(source: ForecastSource | null | undefined): string {
  return source?.source?.startsWith('ecmwf') ? 'ECMWF' : 'GFS'
}
