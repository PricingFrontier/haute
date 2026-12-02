/**
 * The loop Preview's sample and the underwriter app's quote are priced through
 * (specs/workbench): on the next task, one pricing at a time, one more when asked again
 * meanwhile, and settled once nothing waits and nothing runs.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { pricingLoop } from "../pricingLoop"

/** A pricing that finishes when told to, counting how many began. */
function pricings() {
  const finishes: (() => void)[] = []
  const priceOnce = vi.fn(() => new Promise<void>((resolve) => finishes.push(resolve)))
  return { priceOnce, finish: () => finishes.shift()?.() }
}

describe("pricingLoop", () => {
  afterEach(() => vi.useRealTimers())

  it("prices on the next task with no pause, each call before then joining that pricing", async () => {
    vi.useFakeTimers()
    const { priceOnce, finish } = pricings()
    const loop = pricingLoop(priceOnce)

    loop.schedule()
    loop.schedule()
    expect(priceOnce).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(0)
    expect(priceOnce).toHaveBeenCalledTimes(1)
    finish()
  })

  it("runs one pricing at a time, and once more after it however often it is asked meanwhile", async () => {
    const { priceOnce, finish } = pricings()
    const loop = pricingLoop(priceOnce)

    const running = loop.priceNow()
    void loop.priceNow()
    void loop.priceNow()
    expect(priceOnce).toHaveBeenCalledTimes(1)
    finish()
    await vi.waitFor(() => expect(priceOnce).toHaveBeenCalledTimes(2))
    finish()
    await running
    expect(priceOnce).toHaveBeenCalledTimes(2)
  })

  it("drops what waits and the one more asked for once cancelled, the pricing under way finishing", async () => {
    vi.useFakeTimers()
    const { priceOnce, finish } = pricings()
    const loop = pricingLoop(priceOnce)

    const running = loop.priceNow()
    void loop.priceNow()
    loop.schedule()
    loop.cancel()
    finish()
    await running
    await vi.advanceTimersByTimeAsync(1000)
    expect(priceOnce).toHaveBeenCalledTimes(1)
  })

  it("settles once nothing waits and nothing runs, pricing what waited first", async () => {
    vi.useFakeTimers()
    const { priceOnce, finish } = pricings()
    const loop = pricingLoop(priceOnce)
    loop.schedule()

    let settled = false
    const settling = loop.settle().then(() => (settled = true))
    await vi.waitFor(() => expect(priceOnce).toHaveBeenCalledTimes(1))
    expect(settled).toBe(false)
    finish()
    await settling
    expect(settled).toBe(true)
  })
})
