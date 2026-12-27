import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { afterAll, afterEach, beforeAll, expect, it } from 'vitest'
import Record from './Record'

const district = (id: string, level: number, over: object = {}) => ({
  district_id: id, district: `District ${id}`, state: 'Kerala', country: 'India', level,
  level_name: ['Normal', 'Watch', 'Warning', 'Emergency'][level], listed_for: level >= 2 ? 'rule' : 'cells',
  cells: 40, watch: 0, warning: 5, emergency: 0, ...over,
})
const day = (date: string, lead: number, districts: object[], over: object = {}) => ({
  date, lead, available: true, carried: false, unassessed: [], rule_confirmed: lead === 0, issued_utc: '2026-07-01T06:00:00+00:00', districts, ...over,
})
const warnings = {
  available: true, date: '2026-07-01', attribution: 'Districts: geoBoundaries (ODbL 1.0)',
  days: [
    day('2026-07-01', 0, [district('a', 2, { mostly_snow: 4 })], { unassessed: ['b'] }),
    day('2026-07-02', 1, [district('b', 3, { emergency: 9 }), district('a', 1, { emergency: 1 })]),
    day('2026-07-03', 2, [], { available: false }),
  ],
}
const record = {
  available: true, today: '2026-07-01', enough_slides: false, expected_slides: 1.2,
  service: {
    first_day: '2026-06-30', last_day: '2026-07-01', n_days: 2, counts: { complete: 1, 'no run': 1 },
    days: [{ date: '2026-06-30', status: 'no run' }, { date: '2026-07-01', status: 'complete', audit_violations: 0 }],
  },
  slides: [{
    date: '2026-06-30', place: 'Burliar', source_url: 'https://example.org/a', finding: 'missed: nothing on record (no run)',
    leads: { '0': { level_name: null, why_nothing: 'no run' }, '1': { level_name: 'Watch', why_nothing: null } },
  }],
  log: [{ issuer: 'local', entries: 1, head: 'ab12', problems: [] }],
}
const health = { available: true, date: '2026-07-01', checked_ist: '2026-07-01T13:00:00+05:30', healthy: false, late: ['no forecast for D+2'], failures: [], gaps: [] }

const server = setupServer(
  http.get('*/api/warnings', () => HttpResponse.json(warnings)),
  http.get('*/api/record', () => HttpResponse.json({ record, health })),
)
beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Record />
    </QueryClientProvider>,
  )

it('puts the most severe district first and never shows an unknown day as quiet', async () => {
  show()
  const rows = within(await screen.findByRole('table')).getAllByRole('row').slice(1)
  expect(rows.map((r) => within(r).getByRole('rowheader').textContent)).toEqual(['District bKerala', 'District aKerala'])
  expect(within(rows[0]!).getAllByRole('cell').map((c) => c.textContent)).toEqual(['Not known', 'Emergency9 of 40 cells at Emergency', 'Not known'])
  expect(within(rows[1]!).getAllByRole('cell')[0]).toHaveTextContent('Warning5 of 40 cells at WarningMostly snow in 4 of 5 raised cells')
  expect(screen.getByText('Districts without rain data, so not assessed: 1 on 1 Jul.')).toBeInTheDocument()
  expect(screen.getByText(/No forecast for 3 Jul. That is not an all-clear./)).toBeInTheDocument()
})

it('shows the twelve most severe districts first and the rest on request', async () => {
  const many = Array.from({ length: 14 }, (_, i) => district(`n${i}`, 2))
  server.use(http.get('*/api/warnings', () => HttpResponse.json({ ...warnings, days: [day('2026-07-01', 0, many)] })))
  show()
  const table = await screen.findByRole('table')
  expect(within(table).getAllByRole('rowheader')).toHaveLength(12)
  await userEvent.click(screen.getByRole('button', { name: 'Show all 14 districts' }))
  expect(within(table).getAllByRole('rowheader')).toHaveLength(14)
})

it('states a miss as a miss, with what was said on each day', async () => {
  show()
  expect(await screen.findByText('Missed: nothing on record (no run).')).toBeInTheDocument()
  expect(screen.getByText('The day before').nextSibling).toHaveTextContent('Watch')
  expect(screen.getByText('On the day').nextSibling).toHaveTextContent('Nothing: no run')
  expect(screen.getByText(/too few to say how good/)).toBeInTheDocument()
})

it('lists every day of the service and what the health check found', async () => {
  show()
  const strip = await screen.findByRole('list', { name: 'The service day by day' })
  expect(within(strip).getAllByRole('listitem').map((i) => i.textContent)).toEqual([
    '30 Jun 2026: no run', '1 Jul 2026: today and all three forecasts issued in time'])
  expect(screen.getByText(/no forecast for D\+2\./)).toBeInTheDocument()
})

it('says why there is nothing to show before the first run with warnings', async () => {
  server.use(
    http.get('*/api/warnings', () => HttpResponse.json({ available: false, reason: 'no live run yet' })),
    http.get('*/api/record', () => HttpResponse.json({ record: { available: false, reason: 'the daily run has not written the record yet' }, health: { available: false, reason: 'no health check yet' } })),
  )
  show()
  expect(await screen.findByText('No district warnings to show: no live run yet.')).toBeInTheDocument()
  expect(await screen.findByText('No record to show: the daily run has not written the record yet.')).toBeInTheDocument()
})

it('says what stands behind the warnings: the size of the day, the month before, and the check that failed', async () => {
  const share = (value: number) => ({ share: value, median: 0.003, limit: 0.09, highest: 0.1 })
  const volume = (date: string, region: string, value: number, unusual: boolean, unseen: boolean) => ({
    date, region, unusual, unseen, 'Warning+': share(value), Emergency: share(0),
  })
  const levels = { Emergency: { district_days: 2306, landslide_days: 0 }, Warning: { district_days: 3998, landslide_days: 0 }, 'below Warning': { district_days: 140667, landslide_days: 0 } }
  const evidence = {
    available: true, days: [{ date: '2026-07-01', districts: { a: { usual: 0.38, people: 180000 } } }, { date: '2026-07-02', districts: { b: { usual: 0, people: null } } }],
    volume: [
      volume('2026-07-01', 'himalaya', 0.06, false, false), volume('2026-07-01', 'western_ghats', 0.095, true, false),
      volume('2026-07-02', 'himalaya', 0.13, true, true), volume('2026-07-02', 'western_ghats', 0.02, false, false),
    ],
    track_record: [{ region: 'himalaya', month: 12, enough: false, levels, same_season: null }],
    failed_checks: [{ check: 'A3', text: '' }], attribution: 'Residents: WorldPop 2020',
  }
  server.use(http.get('*/api/warnings', () => HttpResponse.json({ ...warnings, evidence })))
  show()
  expect(await screen.findByText('This high on 38% of days at this time of year')).toBeInTheDocument()
  expect(screen.getByText('About 1,80,000 residents in raised cells')).toBeInTheDocument()
  expect(screen.getByText('Residents not known')).toBeInTheDocument()
  expect(screen.getByText(/^Unusually many cells/)).toHaveTextContent(
    'Unusually many cells at Warning or above: 1 Jul Western Ghats 10% (usually under 1%); 2 Jul Himalaya 13% (usually under 1%, more than on any day tested).',
  )
  expect(screen.getByText(/not for the forecast days/)).toHaveTextContent('Research results, not official warnings.')
  await userEvent.click(screen.getByText('How far to trust these levels'))
  expect(screen.getByText(/^Himalaya, December 2007-2017/)).toHaveTextContent('0 of 2,306 at Emergency')
  expect(screen.getByText(/^Himalaya, December 2007-2017/)).toHaveTextContent('Too few to say what a level is worth')
  expect(screen.getByText(/declared check A3 failed/)).toBeInTheDocument()
  expect(screen.getByText(/Residents: WorldPop 2020/)).toBeInTheDocument()
})
