import EChart from './EChart'
import { buildLatencyOption, latencyOf, type LatencyRun } from './latencyOption'

interface LatencyHistoryProps {
  run: LatencyRun
}

/** Source latency of the newest daily run against the expected latencies. */
export default function LatencyHistory({ run }: LatencyHistoryProps) {
  const summary = run.rows
    .map((r) => `${r.label} ${latencyOf(r) === null ? 'no latency reported' : `${latencyOf(r)!.toFixed(1)} hours`}`)
    .join(', ')
  return (
    <EChart
      option={buildLatencyOption(run)}
      height={256}
      label={`Source latency in hours for the run of ${run.date}: ${summary}`}
    />
  )
}
