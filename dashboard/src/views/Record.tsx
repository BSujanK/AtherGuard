import { useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'
import EmptyState from '../components/EmptyState'
import {
  type AccountRecord,
  districtRows,
  type Evidence,
  type DistrictRow,
  type Health,
  type ServiceDay,
  useRecord,
  useWarnings,
  type WarningDay,
} from '../data/record'
import { formatIst } from '../data/sources'
import { formatDate, formatDayMonth } from '../data/summary'
import styles from './Record.module.css'

/** What a day of the service strip stands for, in the words of verify/accountability.py. */
const DAY_STATE: Record<string, { label: string; tone: string }> = {
  complete: { label: 'Today and all three forecasts issued in time', tone: 'complete' },
  incomplete: { label: 'Issued with a day missing or without scores', tone: 'partial' },
  'computed after the day': { label: 'Computed after the day: no warning', tone: 'late' },
  'no run': { label: 'No run', tone: 'none' },
}

/** Rows shown before the button: about one screen. */
const FIRST_ROWS = 12

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className={styles.section} aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  )
}

const cellsText = (row: DistrictRow): string =>
  row.emergency > 0 ? `${row.emergency} of ${row.cells} cells at Emergency` : `${row.warning} of ${row.cells} cells at Warning`

function columnNote(day: WarningDay): string {
  if (!day.available) return 'No forecast'
  return day.carried ? `From the run of ${formatIst(day.issued_utc)}` : `Issued ${formatIst(day.issued_utc)}`
}

const REGION: Record<string, string> = { himalaya: 'Himalaya', western_ghats: 'Western Ghats' }
const percent = (share: number): string => (share > 0 && share < 0.01 ? 'under 1%' : `${Math.round(share * 100)}%`)

const MONTH = new Intl.DateTimeFormat('en-GB', { month: 'long', timeZone: 'UTC' })
const LEVELS = ['Emergency', 'Warning', 'below Warning']

/** How far the warnings can be trusted, from the levels of the same chain in 2007-2017. */
function Behind({ evidence, today }: { evidence: Extract<Evidence, { available: true }>; today: string }) {
  return (
    <>
      <p className={styles.fine}>
        "This high on 38% of days at this time of year" means: in 2007-2017 the district was at that level or above on 38% of such days. The larger the
        share, the less the level says about this day. Those are levels of the day itself, not forecasts. Residents are not the people in danger; how many
        are is not known.
      </p>
      {evidence.volume
        .filter((v) => v.date === today || v.unusual)
        .map((v) => (
          <p key={v.date + v.region} className={v.unusual ? styles.problem : styles.fine}>
            {formatDayMonth(v.date)}, {REGION[v.region] ?? v.region}: {percent(v['Warning+'].share)} of cells at Warning or above. At this time of year in
            2007-2017 it was usually {percent(v['Warning+'].median)}, and up to {percent(v['Warning+'].limit)} on 99 of 100 days.
            {v.unseen
              ? ' This is larger than on any of those days: the system was not tested on a day like this.'
              : v.unusual && ' This is unusually large.'}
          </p>
        ))}
      {!evidence.volume.some((v) => v.date === today) && (
        <p className={styles.problem}>No cell has a score for {formatDayMonth(today)}, so the size of the day could not be checked.</p>
      )}
      {evidence.track_record.map((r) => (
        <p key={r.region + r.month} className={styles.fine}>
          {REGION[r.region] ?? r.region}, {MONTH.format(Date.UTC(2001, r.month - 1))} 2007-2017: a landslide was recorded on{' '}
          {LEVELS.map(
            (level) =>
              `${r.levels[level]!.landslide_days} of ${r.levels[level]!.district_days.toLocaleString('en-IN')} district-days ${level === 'below Warning' ? level : `at ${level}`}`,
          ).join(', ')}
          .{!r.enough && ' Too few landslides in this month to say what a level is worth.'}
          {r.same_season && r.same_season.ci[0] <= 1 && ' For this season it is not shown that a warning picks the day and not only the place.'}
        </p>
      ))}
      {evidence.failed_checks.length > 0 && (
        <p className={styles.fine}>
          These counts are no chance of a landslide today: most landslides are never recorded, and the recorded rate was not stable from year to year (declared
          check {evidence.failed_checks.map((c) => c.check).join(', ')} failed).
        </p>
      )}
    </>
  )
}

function DistrictTable({ days, evidence }: { days: WarningDay[]; evidence: Extract<Evidence, { available: true }> | null }) {
  const [all, setAll] = useState(false)
  const rows = districtRows(days)
  const known = days.filter((d) => d.available)
  const unknown = days.filter((d) => !d.available)
  const unassessed = known.filter((d) => d.unassessed.length > 0)
  return (
    <>
      {rows.length === 0 ? (
        <p className={styles.lead}>
          No district is at Warning or above on {known.length === days.length ? 'any of the four days' : 'the days that could be forecast'}.
        </p>
      ) : (
        <div className={styles.scroll} role="region" aria-labelledby="warnings-title" tabIndex={0}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">District</th>
                {days.map((day) => (
                  <th key={day.date} scope="col">
                    <span className="num">{formatDayMonth(day.date)}</span>
                    <small>{columnNote(day)}</small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(all ? rows : rows.slice(0, FIRST_ROWS)).map(({ row, byDay }) => (
                <tr key={row.district_id}>
                  <th scope="row">
                    {row.district}
                    <small>{row.state ?? row.country}</small>
                  </th>
                  {days.map((day) => {
                    const said = byDay.get(day.date)
                    const behind = evidence?.days.find((d) => d.date === day.date)?.districts[row.district_id]
                    const known = day.available && !day.unassessed.includes(row.district_id)
                    if (!said) {
                      return (
                        <td key={day.date} className={styles.quiet} data-label={formatDayMonth(day.date)} data-known={known}>
                          {known ? 'Below Warning' : 'Not known'}
                        </td>
                      )
                    }
                    return (
                      <td key={day.date} data-label={formatDayMonth(day.date)}>
                        <span className={styles.level} data-level={said.level_name}>
                          {said.level_name}
                        </span>
                        <div>
                          <small className="num">{cellsText(said)}</small>
                          {said.mostly_snow ? (
                            <small className="num">
                              Mostly snow in {said.mostly_snow} of {said.warning + said.emergency} raised cells
                            </small>
                          ) : null}
                          {behind ? (
                            <>
                              {behind.usual !== null && <small className="num">This high on {percent(behind.usual)} of days at this time of year</small>}
                              <small className="num">
                                {behind.people === null ? 'Residents not known' : `About ${behind.people.toLocaleString('en-IN')} residents in raised cells`}
                              </small>
                            </>
                          ) : null}
                        </div>
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > FIRST_ROWS && !all && (
        <button type="button" className={styles.more} onClick={() => setAll(true)}>
          Show all {rows.length} districts
        </button>
      )}
      {unknown.length > 0 && (
        <p className={styles.problem}>
          No forecast for {unknown.map((d) => formatDayMonth(d.date)).join(', ')}. That is not an all-clear.
        </p>
      )}
      {unassessed.length > 0 && (
        <p className={styles.problem}>
          Districts without rain data, so not assessed: {unassessed.map((d) => `${d.unassessed.length} on ${formatDayMonth(d.date)}`).join(', ')}.
        </p>
      )}
      <p className={styles.fine}>
        The levels count snow as rain, so in winter a raised district may only have had snow. A district is raised by the share of its cells at a level. The rule was checked on past landslides for the day of the run only, not for the
        forecast days. These are research results: official warnings come from the authorities.
      </p>
    </>
  )
}

function Warnings() {
  const query = useWarnings()
  if (query.isPending) return <p role="status">Loading the district warnings</p>
  if (query.isError) return <Failed what="The district warnings" message={query.error.message} queryKey={['warnings']} />
  if (!query.data.available) return <p className={styles.lead}>No district warnings to show: {query.data.reason}.</p>
  const evidence = query.data.evidence?.available ? query.data.evidence : null
  return (
    <>
      <DistrictTable days={query.data.days} evidence={evidence} />
      {evidence && <Behind evidence={evidence} today={query.data.date} />}
      <p className={styles.fine}>
        {query.data.attribution}
        {evidence && `. ${evidence.attribution}`}
      </p>
    </>
  )
}

function Failed({ what, message, queryKey }: { what: string; message: string; queryKey: string[] }) {
  const queryClient = useQueryClient()
  return (
    <EmptyState
      title={`${what} could not be read`}
      action={
        <button type="button" onClick={() => void queryClient.invalidateQueries({ queryKey })}>
          Try again
        </button>
      }
    >
      {message}
    </EmptyState>
  )
}

const dayText = (d: ServiceDay): string =>
  `${formatDate(d.date)}: ${(DAY_STATE[d.status]?.label ?? d.status).toLowerCase()}` +
  (d.audit_violations ? `, ${d.audit_violations} audit violations` : '')

function Service({ service }: { service: Extract<AccountRecord, { available: true }>['service'] }) {
  const { counts, n_days: n } = service
  return (
    <>
      <p className={styles.lead}>
        <b className="num">{counts.complete ?? 0}</b> of {n} days were issued in full and in time.
      </p>
      <ol className={styles.strip} aria-label="The service day by day">
        {service.days.map((d) => (
          <li key={d.date} data-tone={DAY_STATE[d.status]?.tone ?? 'none'} title={dayText(d)}>
            <span className="sr-only">{dayText(d)}</span>
          </li>
        ))}
      </ol>
      <div className={styles.ends} aria-hidden="true">
        <span className="num">{formatDate(service.first_day)}</span>
        <span className="num">{formatDate(service.last_day)}</span>
      </div>
      <ul className={styles.legend}>
        {Object.entries(DAY_STATE).map(([status, { label, tone }]) => (
          <li key={status}>
            <span data-tone={tone} aria-hidden="true" />
            <b className="num">{counts[status] ?? 0}</b> {label}
          </li>
        ))}
      </ul>
    </>
  )
}

const SAID = [
  ['3', '3 days before'],
  ['2', '2 days before'],
  ['1', 'The day before'],
  ['0', 'On the day'],
] as const

function Slides({ record }: { record: Extract<AccountRecord, { available: true }> }) {
  if (record.slides.length === 0) {
    return <p className={styles.lead}>No reported landslide is on file for these days. Most landslides are never reported.</p>
  }
  return (
    <>
      <ul className={styles.slides}>
        {record.slides.map((slide) => (
          <li key={`${slide.date}-${slide.place}`}>
            <h3>{slide.place}</h3>
            <p>
              <span className="num">{formatDate(slide.date)}</span>.{' '}
              <strong>{slide.finding.charAt(0).toUpperCase() + slide.finding.slice(1)}.</strong>{' '}
              <a href={slide.source_url} target="_blank" rel="noreferrer">
                News report
              </a>
            </p>
            <dl className={styles.said}>
              {SAID.map(([lead, label]) => {
                const said = slide.leads[lead]
                return (
                  <div key={lead}>
                    <dt>{label}</dt>
                    <dd>{said?.why_nothing ? `Nothing: ${said.why_nothing}` : (said?.level_name ?? 'Nothing')}</dd>
                  </div>
                )
              })}
            </dl>
          </li>
        ))}
      </ul>
      {!record.enough_slides && (
        <p className={styles.fine}>Fewer than ten landslides: too few to say how good the live warnings are.</p>
      )}
    </>
  )
}

function HealthNote({ health }: { health: Health }) {
  if (!health.available) return null
  const problems = [...health.failures, ...health.late]
  return (
    <p className={problems.length > 0 ? styles.problem : styles.fine}>
      Checked {formatIst(health.checked_ist)}: {problems.length > 0 ? `${problems.join('; ')}.` : `the run of ${formatDate(health.date)} is healthy.`}
    </p>
  )
}

function Held() {
  const query = useRecord()
  if (query.isPending) return <p role="status">Loading the record</p>
  if (query.isError) return <Failed what="The record" message={query.error.message} queryKey={['record']} />
  const { record, health } = query.data
  return (
    <>
      <Section id="service-title" title="Did it run?">
        <HealthNote health={health} />
        {record.available ? <Service service={record.service} /> : <p className={styles.lead}>No record to show: {record.reason}.</p>}
      </Section>
      {record.available && (
        <Section id="slides-title" title="Did it warn?">
          <Slides record={record} />
          <ul className={styles.log}>
            {record.log.map((log) => (
              <li key={log.issuer}>
                Issue log of the {log.issuer} run, {log.entries} lines, {log.problems.length === 0 ? 'unbroken' : `broken: ${log.problems[0]}`}
                {log.head && <code>{log.head}</code>}
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  )
}

export default function Record() {
  return (
    <div className={styles.view}>
      <header>
        <h1>Warnings &amp; record</h1>
        <p>Which districts are warned, for which day, and what became of earlier warnings.</p>
      </header>
      <Section id="warnings-title" title="Districts at Warning or above">
        <Warnings />
      </Section>
      <div className={styles.record}>
        <Held />
      </div>
    </div>
  )
}
