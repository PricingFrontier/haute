/**
 * Values priced as they are entered (specs/workbench), the one loop Preview's sample and the
 * underwriter app's quote share: priced on the next task, with no pause (a value reaches the
 * quote only once entered, so there is no typing to wait for), one pricing at a time, and,
 * asked again while one runs, once more when it finishes, on the values as they are then.
 * `priceOnce` is the store's own: what it prices, through what, and which answers are
 * still its.
 */

export interface PricingLoop {
  /**
   * Price on the next task, each call before then joining that pricing: the values one
   * action sets (a row added to every table a grid shows, say) are priced once.
   */
  schedule: () => void
  /** Drop the pricing waiting to run and the one more asked for meanwhile; one under way finishes. */
  cancel: () => void
  /** Price now; asked again while one runs, price once more when it finishes. */
  priceNow: () => Promise<void>
  /** Price now what waits to run, and wait until nothing waits and nothing runs. */
  settle: () => Promise<void>
}

export function pricingLoop(priceOnce: () => Promise<void>): PricingLoop {
  let timer: ReturnType<typeof setTimeout> | null = null
  let run: Promise<void> | null = null
  let again = false

  const stopWaiting = () => {
    if (timer !== null) clearTimeout(timer)
    timer = null
  }

  const priceNow = (): Promise<void> => {
    if (run !== null) {
      again = true
      return run
    }
    run = (async () => {
      try {
        do {
          again = false
          await priceOnce()
        } while (again)
      } finally {
        run = null
      }
    })()
    return run
  }

  return {
    schedule: () => {
      stopWaiting()
      timer = setTimeout(() => {
        timer = null
        void priceNow()
      }, 0)
    },
    cancel: () => {
      stopWaiting()
      again = false
    },
    priceNow,
    settle: async () => {
      // A value entered while it waits is priced before it settles: it settles once
      // nothing waits to run and nothing is being priced.
      while (timer !== null || run !== null) {
        if (timer !== null) {
          stopWaiting()
          await priceNow()
        } else {
          await run
        }
      }
    },
  }
}
