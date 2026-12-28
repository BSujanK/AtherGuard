import { describe, expect, it } from 'vitest'
import { WheelSteps } from './chapterScroll'

const run = (events: [delta: number, at: number, busy?: boolean][]) => {
  const wheel = new WheelSteps()
  return events.map(([delta, at, busy = false]) => wheel.next(delta, at, busy))
}

describe('WheelSteps', () => {
  it('moves one chapter for one notch, either way', () => {
    expect(run([[100, 0], [-100, 2000]])).toEqual([1, -1])
  })

  it('ignores a brush of the wheel and adds up a slow one', () => {
    expect(run([[10, 0], [10, 1000]])).toEqual([0, 0])
    expect(run([[10, 0], [10, 50], [10, 100]])).toEqual([0, 0, 1])
  })

  it('does not count the tail of a trackpad flick as a second step', () => {
    // An event every 16 ms, each 3% smaller; the glide ends at 950 ms with the flick still running.
    const flick = Array.from({ length: 120 }, (_, i): [number, number, boolean] => [200 * 0.97 ** i, i * 16, i > 0 && i * 16 < 950])
    expect(run(flick).filter(Boolean)).toEqual([1])
  })

  it('takes the next chapter when a mouse wheel is still turning after the glide', () => {
    const notches = Array.from({ length: 12 }, (_, i): [number, number, boolean] => [100, i * 90, i > 0 && i * 90 < 950])
    expect(run(notches).filter(Boolean)).toEqual([1, 1])
  })
})
