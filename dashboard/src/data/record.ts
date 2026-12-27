import { useQuery } from '@tanstack/react-query'
import { getJson } from './api'
import type { Level } from './types'

/** One district of `/api/warnings` that a reader must see on a target day (live/district_warnings.py). */
export interface DistrictRow {
  district_id: string
  district: string
  state: string | null
  country: string
  level: Level
  level_name: string
  /** `rule`: the district is at Warning or above; `cells`: it is below, but one of its cells is at Emergency. */
  listed_for: 'rule' | 'cells'
  cells: number
  watch: number
  warning: number
  emergency: number
  /** Raised cells with mostly snow in the last 7 days; only known for the day of the run. */
  mostly_snow?: number
}

export interface WarningDay {
  date: string
  lead: number
  available: boolean
  carried: boolean
  rule_confirmed: boolean
  issued_utc: string
  reason?: string | null
  districts: DistrictRow[]
  /** Districts without a scored cell that day: nothing is known about them. */
  unassessed: string[]
}

export type Unavailable = { available: false; reason: string }

interface Volume {
  share: number
  median: number
  limit: number
}

/** What stands behind the warnings of a run (live/alert_evidence.py). */
export type Evidence =
  | Unavailable
  | {
      available: true
      /** Per target day, by district: the share of days it is usually at its level or above, and residents of its raised cells. */
      days: { date: string; districts: Record<string, { usual: number | null; people: number | null }> }[]
      /** `unusual`: larger than on 99 of 100 days of that time of year in 2007-2017; `unseen`: larger than on any. */
      volume: { date: string; region: string; unusual: boolean; unseen: boolean; 'Warning+': Volume; Emergency: Volume }[]
      track_record: {
        region: string
        month: number
        enough: boolean
        levels: Record<string, { district_days: number; landslide_days: number }>
        same_season: { of: number; hits: number; expected: number; ci: [number, number] } | null
      }[]
      failed_checks: { check: string; text: string }[]
      attribution: string
    }

export type Warnings = { evidence?: Evidence } & (Unavailable | { available: true; date: string; attribution: string; days: WarningDay[] })

export interface ServiceDay {
  date: string
  status: string
  issued_utc?: string
  absent_leads?: number[]
  audit_violations?: number
}

export interface Slide {
  date: string
  place: string
  source_url: string
  finding: string
  leads: Record<string, { level_name: string | null; why_nothing: string | null }>
}

export type AccountRecord =
  | Unavailable
  | {
      available: true
      today: string
      enough_slides: boolean
      expected_slides: number
      service: { first_day: string; last_day: string; n_days: number; counts: Record<string, number>; days: ServiceDay[] }
      slides: Slide[]
      log: { issuer: string; entries: number; head: string | null; problems: string[] }[]
    }

export type Health =
  | Unavailable
  | { available: true; date: string; checked_ist: string; healthy: boolean; late: string[]; failures: string[]; gaps: string[] }

/** Both change once per run; the query is asked again when the view opens. */
export const useWarnings = () =>
  useQuery({ queryKey: ['warnings'], queryFn: ({ signal }) => getJson<Warnings>('/api/warnings', signal), staleTime: 60_000 })

export const useRecord = () =>
  useQuery({
    queryKey: ['record'],
    queryFn: ({ signal }) => getJson<{ record: AccountRecord; health: Health }>('/api/record', signal),
    staleTime: 60_000,
  })

/** One row per district over the days, the most severe first; a day without the district has no entry. */
export function districtRows(days: WarningDay[]): { row: DistrictRow; byDay: Map<string, DistrictRow> }[] {
  const found = new Map<string, { row: DistrictRow; byDay: Map<string, DistrictRow> }>()
  for (const day of days) {
    for (const row of day.districts) {
      const entry = found.get(row.district_id) ?? { row, byDay: new Map<string, DistrictRow>() }
      entry.byDay.set(day.date, row)
      found.set(row.district_id, entry)
    }
  }
  const peak = (e: { byDay: Map<string, DistrictRow> }) =>
    Math.max(...[...e.byDay.values()].map((r) => r.level * 1e6 + r.emergency))
  return [...found.values()].sort((a, b) => peak(b) - peak(a))
}
