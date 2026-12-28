import { prefersReducedMotion } from '../lib/motion'
import { cubicBezier } from '../scene/cameraEase'

/** Leaves at once, spends most of its time settling. */
const EASE = cubicBezier(0.45, 0, 0.15, 1)
/** One chapter's glide, and what each further chapter adds when the rail skips some. */
const GLIDE_MS = 950
const PER_CHAPTER_MS = 150
/** A move inside a chapter taller than the window: its length, and the share of the window it covers at most. */
const WITHIN_MS = 500
const WITHIN_SHARE = 0.85

/** A wheel silent for this long has finished its gesture. */
const GESTURE_GAP_MS = 140
/** Wheel travel that counts as meaning to move, in px. */
const INTENT_PX = 24
const LINE_PX = 40

const STEP_KEYS: Record<string, 1 | -1> = { ArrowDown: 1, PageDown: 1, ' ': 1, ArrowUp: -1, PageUp: -1 }

/**
 * Turns wheel events into chapter steps. A trackpad keeps sending events after the fingers have left it, each smaller
 * than the last: that tail belongs to the step already taken. A mouse wheel turned on sends events that do not shrink.
 */
export class WheelSteps {
  private travel = 0
  private lastAt = Number.NEGATIVE_INFINITY
  private lastSize = 0
  private spent = false

  /** The step this event asks for, or 0. `busy` is true while a glide runs. */
  next(delta: number, now: number, busy: boolean): 1 | 0 | -1 {
    const size = Math.abs(delta)
    const fresh = now - this.lastAt > GESTURE_GAP_MS
    const turnedOn = size >= INTENT_PX && size >= this.lastSize
    this.lastAt = now
    this.lastSize = size
    if (busy) {
      this.spent = true
      return 0
    }
    if (fresh || (this.spent && turnedOn)) {
      this.travel = 0
      this.spent = false
    }
    if (this.spent) return 0
    this.travel += delta
    if (Math.abs(this.travel) < INTENT_PX) return 0
    this.spent = true
    return this.travel > 0 ? 1 : -1
  }
}

/**
 * Scrolls the story chapter by chapter: one turn of the wheel or one key press glides to the next chapter and stops on
 * it exactly. A chapter taller than the window is shown to its end first. Touch and the scrollbar keep the browser's
 * own scrolling and snapping.
 */
export function chapterScroll(view: HTMLElement, sections: readonly HTMLElement[]) {
  const wheel = new WheelSteps()
  let frame = 0

  const offset = (i: number) => sections[i]!.getBoundingClientRect().top - view.getBoundingClientRect().top
  /** The chapter that holds the middle of the window. */
  const current = () => {
    const middle = view.clientHeight / 2
    let i = 0
    while (i < sections.length - 1 && offset(i + 1) <= middle) i++
    return i
  }
  /** How far the current chapter goes on beyond the edge the reader is moving toward, in px; 0 when it fits. */
  const beyond = (i: number, step: 1 | -1) => {
    const px = step > 0 ? sections[i]!.getBoundingClientRect().bottom - view.getBoundingClientRect().bottom : offset(i)
    return px * step > 2 ? px : 0
  }

  const stop = () => {
    cancelAnimationFrame(frame)
    frame = 0
    view.style.scrollSnapType = ''
  }

  const glide = (distance: number, duration: number) => {
    stop()
    if (Math.abs(distance) < 1) return
    const from = view.scrollTop
    if (prefersReducedMotion()) {
      view.scrollTop = from + distance
      return
    }
    const startedAt = performance.now()
    view.style.scrollSnapType = 'none'          // snapping would pull every frame of the glide back to a chapter
    const tick = () => {
      const progress = Math.min(1, (performance.now() - startedAt) / duration)
      view.scrollTop = from + distance * EASE(progress)
      if (progress < 1) frame = requestAnimationFrame(tick)
      else stop()
    }
    frame = requestAnimationFrame(tick)
  }

  const goTo = (index: number) => {
    const chapters = Math.max(1, Math.abs(index - current()))
    glide(offset(index), GLIDE_MS + (chapters - 1) * PER_CHAPTER_MS)
  }

  const move = (step: 1 | -1) => {
    const i = current()
    const rest = beyond(i, step)
    const most = view.clientHeight * WITHIN_SHARE
    if (rest !== 0) glide(Math.max(-most, Math.min(most, rest)), WITHIN_MS)
    else if (sections[i + step]) goTo(i + step)
  }

  const onWheel = (event: WheelEvent) => {
    if (event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return       // zoom, or a sideways swipe
    event.preventDefault()
    const delta = event.deltaY * (event.deltaMode === 1 ? LINE_PX : event.deltaMode === 2 ? view.clientHeight : 1)
    const step = wheel.next(delta, performance.now(), frame !== 0)
    if (step !== 0) move(step)
  }

  const onKey = (event: KeyboardEvent) => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return
    if (event.key === ' ' && event.target instanceof Element && event.target.closest('button, a')) return
    const step = event.key === ' ' && event.shiftKey ? -1 : STEP_KEYS[event.key]
    const edge = event.key === 'Home' ? 0 : event.key === 'End' ? sections.length - 1 : undefined
    if (step === undefined && edge === undefined) return
    event.preventDefault()
    if (frame !== 0) return
    if (step !== undefined) move(step)
    else goTo(edge!)
  }

  view.addEventListener('wheel', onWheel, { passive: false })
  view.addEventListener('touchstart', stop, { passive: true })
  window.addEventListener('keydown', onKey)
  return {
    goTo,
    dispose() {
      stop()
      view.removeEventListener('wheel', onWheel)
      view.removeEventListener('touchstart', stop)
      window.removeEventListener('keydown', onKey)
    },
  }
}
