/**
 * The underwriter app's quotes end to end through `haute app serve` (specs/workbench, WB-42):
 * the journeys' project made a workbench project whose release builds, served as an analyst
 * serves it; a quote made in the New quote window, typed, priced and saved in the browser, and
 * read from dev's SQLite file with plain SQL, the values typed in the form's own input table
 * and the price beside them in its output table, each row under the quote's reference and
 * option; marked final, bound, the bind undone giving a reason, reopened giving a reason and saved again, read again as a draft with
 * the new value and the activity of each step; bound again and renewed under its own reference,
 * its policy one row of the Quotes page and both terms on its own page; its details amended at
 * the agreed price once bound; changed by an MTA whose date is sent from its own calendar button, by
 * one after it and by one dated between the two, charged from each day it changes the premium, and
 * cancelled from inception, two charges typed over on their panel and kept; another quote archived, and
 * its reference keyed again; and a column added to the form, in its table
 * once the app starts again, the quote opening at its address.
 */
import { writeFileSync } from "node:fs"
import { resolve } from "node:path"
import { expect, test, type Locator, type Page } from "@playwright/test"

import { buildAppPage, makeDevStore, readStore, runOnStore, startAppServe, type AppServe } from "./appServe"
import { e2eGit, e2eProjectRoot, resetE2eProject } from "./projectIsolation"
import { buildWorkbenchPipeline, enableWorkbench, FORM_FILES, readFormFile, writeFormFiles } from "./workbenchProject"

/** The form's sheet: one Collection showing the policy's limit and region, and the premium priced. */
const SHEET_FILES: Record<string, unknown> = {
  "sheets/sheet_1.json": {
    title: "Sheet 1",
    width: 1280,
    sections: [
      {
        title: "Section 1",
        height: 560,
        components: [{ component: "policy", x: 184, y: 112, w: 720, h: 120 }],
      },
    ],
  },
  "components/policy.json": { type: "collection", fields: ["policy.limit", "policy.region", "pricing.premium"] },
}

/**
 * The project's test quotes, which its release is validated on as `haute deploy` validates
 * the pipeline: the scaffold's example is no quote of the form, and a Workbench Input's
 * request names the quote's reference.
 */
function writeTestQuotes(): void {
  const quotes = [
    {
      input: { quote_details: { quote_reference: "TEST-1", quote_option: 1 }, policy: { limit: 1000, region: "north" } },
      expected: { pricing: { premium: 100.0 } },
    },
  ]
  writeFileSync(resolve(e2eProjectRoot, "tests", "quotes", "example.json"), JSON.stringify(quotes, null, 2) + "\n")
}

const REFERENCE = "E2E-1"
const LABEL = `${REFERENCE}/1`
/** Another quote's, as long as a policy number. */
const OTHER = "MAR-2026-000124"
const REOPENED_BECAUSE = "The broker asked for a higher limit"
const UNDONE_BECAUSE = "Bound before the broker agreed"
const AMENDED_BECAUSE = "The limit was typed wrong"

/** The quote's rows in each of the form's tables and in its activity, as SQLite holds them. */
function quoteRows() {
  const quote = { params: [REFERENCE, 1] }
  const where = "WHERE quote_reference = ? AND quote_option = ?"
  return readStore({
    details: { ...quote, sql: `SELECT quote_reference, quote_option, stage, saved_by, priced_release FROM quote_details ${where}` },
    policy: { ...quote, sql: `SELECT quote_reference, quote_option, "limit", region FROM policy ${where}` },
    pricing: { ...quote, sql: `SELECT quote_reference, quote_option, premium FROM pricing ${where}` },
    amounts: { ...quote, sql: `SELECT premium_charged, fee_charged, total_charged FROM transaction_details ${where}` },
    activity: { ...quote, sql: `SELECT action, reason FROM haute_activity ${where} ORDER BY activity_id` },
  })
}

/**
 * `day` typed in the date box `box`, the focus left on the box's own calendar button, where a
 * Tab from the year or a day picked in the calendar leaves it: the last of its four stops.
 */
async function typedToItsCalendar(box: Locator, day: string): Promise<void> {
  await box.fill(day)
  for (let stop = 1; stop < 4; stop += 1) await box.page().keyboard.press("Tab")
  await expect(box).toBeFocused()
}

/** A quote made in the New quote window, opened from the Quotes page. */
async function makeQuote(page: Page, reference: string, name: string): Promise<void> {
  await page.getByTestId("new-quote").click()
  const newQuote = page.getByRole("dialog", { name: "New quote" })
  await newQuote.getByRole("textbox", { name: "Quote reference" }).fill(reference)
  await newQuote.getByRole("textbox", { name: "Quote name" }).fill(name)
  await newQuote.getByLabel("Inception date").fill("2026-11-01")
  await newQuote.getByLabel("Expiry date").fill("2027-10-31")
  await newQuote.getByRole("button", { name: "Create" }).click()
}

/** The Actions menu of the entry labelled `label` opened once its button is in view and no message covers it: a page that scrolls, as a click scrolls it from under one, closes the menu open on it. */
async function openActions(page: Page, label: string): Promise<void> {
  const actions = page.getByRole("button", { name: `Actions for ${label}` })
  await expect(page.getByTestId("toast-notification")).toHaveCount(0)
  await actions.scrollIntoViewIfNeeded()
  await actions.click()
}

/** Every app started, each stopped once the test ends, however it ends. */
const started: AppServe[] = []

async function serve(staticDir: string): Promise<AppServe> {
  const app = await startAppServe(staticDir)
  started.push(app)
  return app
}

test.describe("the underwriter app's quotes", () => {
  test.beforeEach(() => {
    resetE2eProject()
  })

  test.afterEach(async () => {
    const testInfo = test.info()
    for (const [index, app] of started.splice(0).entries()) {
      await app.stop()
      // A journey that failed shows what each app it started printed, in its report.
      if (testInfo.status !== testInfo.expectedStatus) {
        await testInfo.attach(`haute app serve ${index + 1}`, { body: app.output(), contentType: "text/plain" })
      }
    }
  })

  test("a quote saved in haute app serve is read from dev's database, marked final, bound, its bind undone, reopened and saved again, and a form change refuses dev's quote, naming the column, until the SQL the schema pane writes from dev's tables runs there", async ({ page }, testInfo) => {
    // The app's page is built, and the app builds the project's release twice.
    test.setTimeout(5 * 60_000)
    const staticDir = testInfo.outputPath("app-page")
    // Signed in as the analyst's git identity, which the journeys' project sets.
    const principal = e2eGit(["config", "user.email"]).trim()

    const app = await test.step("the journeys' project made a workbench project, whose release haute app serve builds and serves", async () => {
      enableWorkbench({ ...FORM_FILES, ...SHEET_FILES })
      makeDevStore()
      writeTestQuotes()
      await Promise.all([
        buildAppPage(staticDir),
        (async () => {
          await page.goto("/")
          await expect(page.getByRole("toolbar", { name: /pipeline toolbar/i })).toBeVisible()
          await buildWorkbenchPipeline(page)
        })(),
      ])
      return serve(staticDir)
    })

    const limit = page.getByRole("textbox", { name: "Limit" })
    const premium = page.getByTestId("priced-pricing:premium")
    const unsaved = page.getByTestId("quote-unsaved")
    const question = page.getByTestId("question")

    await test.step("a quote made in the New quote window, typed, priced and saved", async () => {
      await page.goto(app.url)
      await expect(page.getByTestId("quotes-empty")).toBeVisible()
      await makeQuote(page, REFERENCE, "Fleet")
      await expect(page).toHaveURL(`${app.url}/quotes/${REFERENCE}/1/edit`)
      await expect(page.getByTestId("quote-reference")).toHaveText(LABEL)
      await expect(page.getByTestId("stage-draft")).toBeVisible()

      await limit.fill("1000")
      await limit.press("Enter")
      await page.getByRole("combobox", { name: "Region" }).selectOption("north")
      await expect(premium).toHaveText(/^100(\.0+)?$/, { timeout: 60_000 })
      await expect(unsaved).toBeVisible()
      await page.getByTestId("save-quote").click()
      await expect(unsaved).toHaveCount(0)
      // Saved with a price of this release, which the page never calls priced: Mark final is offered.
      await expect(page.getByRole("button", { name: "Mark final" })).toBeEnabled()
    })

    await test.step("its rows read from dev's database: the values typed and the price, under its reference and option", async () => {
      const saved = quoteRows()
      expect(saved.details).toEqual([
        { quote_reference: REFERENCE, quote_option: 1, stage: "draft", saved_by: principal, priced_release: app.release },
      ])
      expect(saved.policy).toEqual([{ quote_reference: REFERENCE, quote_option: 1, limit: 1000, region: "north" }])
      expect(saved.pricing).toEqual([{ quote_reference: REFERENCE, quote_option: 1, premium: 100 }])
      expect(saved.amounts).toEqual([{ premium_charged: 100, fee_charged: 0, total_charged: 100 }])
    })

    await test.step("marked final", async () => {
      await page.getByRole("button", { name: "Mark final" }).click()
      await expect(question).toContainText(`Mark ${LABEL} final?`)
      await question.getByRole("button", { name: "Mark final" }).click()
      await expect(page.getByTestId("stage-final")).toBeVisible()
      expect(quoteRows().details).toMatchObject([{ stage: "final" }])
    })

    await test.step("bound, holding what it held, and the bind undone giving a reason", async () => {
      const final = quoteRows()
      await page.getByRole("button", { name: "Bind", exact: true }).click()
      await expect(question).toContainText(`Bind ${LABEL}?`)
      await question.getByRole("button", { name: "Bind" }).click()
      await expect(page.getByTestId("stage-bound")).toBeVisible()
      await expect(page.getByTestId("notice-bound")).toContainText(`Bound by ${principal}`)
      await expect(limit).toBeDisabled()
      await page.screenshot({ path: testInfo.outputPath("app-quote-bound.png") })
      const bound = quoteRows()
      expect(bound.details).toMatchObject([{ stage: "bound" }])
      expect([bound.policy, bound.pricing, bound.amounts]).toEqual([final.policy, final.pricing, final.amounts])

      await page.getByRole("button", { name: "Undo bind" }).click()
      await question.getByLabel("Why it is being undone").fill(UNDONE_BECAUSE)
      await question.getByRole("button", { name: "Undo bind" }).click()
      await expect(page.getByTestId("stage-final")).toBeVisible()
    })

    await test.step("reopened giving a reason, changed and saved again", async () => {
      await page.getByRole("button", { name: "Reopen" }).click()
      await question.getByLabel("Why it is being reopened").fill(REOPENED_BECAUSE)
      await question.getByRole("button", { name: "Reopen" }).click()
      await expect(page.getByTestId("stage-draft")).toBeVisible()

      await limit.fill("2500")
      await limit.press("Enter")
      await expect(premium).toHaveText(/^250(\.0+)?$/, { timeout: 60_000 })
      await expect(unsaved).toBeVisible()
      await page.getByTestId("save-quote").click()
      await expect(unsaved).toHaveCount(0)

      const again = quoteRows()
      expect(again.details).toEqual([
        { quote_reference: REFERENCE, quote_option: 1, stage: "draft", saved_by: principal, priced_release: app.release },
      ])
      expect(again.policy).toEqual([{ quote_reference: REFERENCE, quote_option: 1, limit: 2500, region: "north" }])
      expect(again.pricing).toEqual([{ quote_reference: REFERENCE, quote_option: 1, premium: 250 }])
      expect(again.amounts).toEqual([{ premium_charged: 250, fee_charged: 0, total_charged: 250 }])
      expect(again.activity).toEqual([
        { action: "created", reason: null },
        { action: "saved", reason: null },
        { action: "finalised", reason: null },
        { action: "bound", reason: null },
        { action: "undone", reason: UNDONE_BECAUSE },
        { action: "reopened", reason: REOPENED_BECAUSE },
        { action: "saved", reason: null },
      ])
    })

    await test.step("marked final again and a detail amended that moves no premium, final still and nothing asked", async () => {
      await page.getByRole("button", { name: "Mark final" }).click()
      await question.getByRole("button", { name: "Mark final" }).click()
      await page.getByRole("button", { name: "Amend" }).click()
      await expect(page.getByTestId("quote-amending")).toBeVisible()
      await page.getByRole("combobox", { name: "Region" }).selectOption("south")
      await page.screenshot({ path: testInfo.outputPath("app-amend-final.png") })
      await page.getByTestId("apply-amendment").click()
      await expect(page.getByText(`Amended ${LABEL}`)).toBeVisible()
      await expect(page.getByTestId("stage-final")).toBeVisible()
      const amended = quoteRows()
      expect(amended.policy).toEqual([{ quote_reference: REFERENCE, quote_option: 1, limit: 2500, region: "south" }])
      expect(amended.amounts).toEqual([{ premium_charged: 250, fee_charged: 0, total_charged: 250 }])
      expect(amended.activity.at(-1)).toEqual({ action: "amended", reason: null })
    })

    await test.step("bound again and renewed under its own reference, one row of the Quotes page and two terms of its policy's page", async () => {
      await page.getByRole("button", { name: "Bind", exact: true }).click()
      await question.getByRole("button", { name: "Bind" }).click()
      await expect(page.getByTestId("stage-bound")).toBeVisible()

      await page.getByTestId("back-to-policy").click()
      await expect(page).toHaveURL(`${app.url}/policies/${REFERENCE}`)
      await expect(page.getByTestId("status-bound")).toBeVisible()
      await openActions(page, LABEL)
      await page.getByRole("menuitem", { name: "Renew" }).click()
      const renew = page.getByRole("dialog", { name: `Renew ${LABEL}` })
      await expect(renew.getByRole("button", { name: "Create" })).toBeDisabled()
      await renew.getByRole("radio", { name: `Continue ${REFERENCE}` }).check()
      await renew.getByLabel("Inception date").fill("2027-10-31")
      await renew.getByLabel("Expiry date").fill("2028-10-30")
      await renew.getByRole("button", { name: "Create" }).click()
      await expect(page).toHaveURL(`${app.url}/quotes/${REFERENCE}/2/edit`)
      await expect(page.getByTestId("quote-reference")).toHaveText(`${REFERENCE}/2`)
      const terms = readStore({ terms: { sql: "SELECT quote_option, term, stage, source_option, source_relation FROM quote_details WHERE quote_reference = ? ORDER BY quote_option", params: [REFERENCE] } }).terms
      expect(terms).toEqual([
        { quote_option: 1, term: 1, stage: "bound", source_option: null, source_relation: null },
        { quote_option: 2, term: 2, stage: "draft", source_option: 1, source_relation: "renewal" },
      ])

      await page.getByTestId("back-to-policy").click()
      await expect(page.getByTestId("term-1").getByTestId(`entry-${LABEL}`)).toContainText("Bound")
      await expect(page.getByTestId("term-2").getByTestId(`entry-${REFERENCE}/2`)).toContainText("Draft")
      await page.screenshot({ path: testInfo.outputPath("app-policy.png") })
      await page.getByRole("link", { name: "Quotes" }).click()
      const row = page.getByTestId(`policy-row-${REFERENCE}`)
      await expect(row).toContainText("Bound")
      await expect(row).toContainText("Term 2, Option 2 · You")
      await expect(page.getByText("1 reference", { exact: true })).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath("app-policies.png") })
      await row.getByRole("button", { name: `Open ${REFERENCE}` }).click()
      await expect(page.getByTestId("policy-head")).toBeVisible()
    })

    await test.step("the bound quote amended from its policy's page, its new premium shown as it is typed and asked about before it is changed", async () => {
      await openActions(page, LABEL)
      await page.getByRole("menuitem", { name: "Amend" }).click()
      await expect(page.getByTestId("quote-amending")).toBeVisible()
      const apply = page.getByTestId("apply-amendment")

      await limit.fill("2600")
      await limit.press("Enter")
      await expect(premium).toHaveText(/^260(\.0+)?$/, { timeout: 60_000 })
      await apply.click()
      await expect(question).toContainText(`Change the premium of ${LABEL}?`)
      await expect(question).toContainText("250.00 → 260.00")
      await page.screenshot({ path: testInfo.outputPath("app-amend-question.png") })
      await question.getByRole("button", { name: "Cancel" }).click()
      await expect(page.getByTestId("quote-amending")).toBeVisible()
      expect(quoteRows().amounts).toEqual([{ premium_charged: 250, fee_charged: 0, total_charged: 250 }])

      await apply.click()
      await question.getByLabel("Reason").fill(AMENDED_BECAUSE)
      await question.getByRole("button", { name: "Change the premium" }).click()
      await expect(page.getByText(`Amended ${LABEL}`)).toBeVisible()
      await expect(page.getByTestId("quote-amending")).toHaveCount(0)
      await expect(page.getByTestId("stage-bound")).toBeVisible()

      const amended = quoteRows()
      expect(amended.policy).toEqual([{ quote_reference: REFERENCE, quote_option: 1, limit: 2600, region: "south" }])
      expect(amended.pricing).toEqual([{ quote_reference: REFERENCE, quote_option: 1, premium: 260 }])
      expect(amended.amounts).toEqual([{ premium_charged: 260, fee_charged: 0, total_charged: 260 }])
      expect(amended.activity.at(-1)).toEqual({ action: "amended", reason: AMENDED_BECAUSE })
    })

    await test.step("the policy changed by an MTA charged for the days left, one amount typed over, by two made out of the order of their dates, then cancelled from inception, all it was charged refunded", async () => {
      const panel = page.getByTestId("charge-panel")
      const total = panel.getByTestId("charge-total")
      const change = async (option: number, name: string) => {
        await page.goto(`${app.url}/policies/${REFERENCE}`)
        await openActions(page, `${REFERENCE}/${option}`)
        await page.getByRole("menuitem", { name }).click()
        return page.getByTestId("new-quote-window")
      }
      const saveAndAction = async () => {
        await page.getByTestId("save-quote").click()
        await expect(unsaved).toHaveCount(0)
        await page.getByRole("button", { name: "Action", exact: true }).click()
        await question.getByRole("button", { name: "Action" }).click()
        await expect(page.getByTestId("notice-actioned")).toBeVisible()
      }

      // Sent while the focus rests on a date's own calendar button, which a blur does not leave.
      const mta = await change(1, "MTA")
      await typedToItsCalendar(mta.getByLabel("Effective date", { exact: true }), "2027-06-01")
      await mta.getByRole("button", { name: "Create" }).click()
      await expect(page.getByTestId("quote-reference")).toHaveText(`${REFERENCE}/3`)
      const held = () => readStore({ held: { sql: "SELECT effective_date, total_charged FROM transaction_details WHERE quote_reference = ? AND quote_option = 3", params: [REFERENCE] } }).held
      expect(held()).toMatchObject([{ effective_date: "2027-06-01" }])
      await limit.fill("3500")
      await limit.press("Enter")
      await typedToItsCalendar(panel.getByLabel("Effective date", { exact: true }), "2027-05-02")
      await page.keyboard.press("Control+s")
      await expect(page.getByText(`Saved ${REFERENCE}/3`)).toBeVisible({ timeout: 60_000 })
      // The difference of 90 from the premium as amended, for 183 of the policy's 365 days.
      expect(held()).toEqual([{ effective_date: "2027-05-02", total_charged: 45.12 }])
      await expect(total).toHaveText("45.12")
      await page.screenshot({ path: testInfo.outputPath("app-mta.png") })
      await panel.getByLabel("Premium override").fill("40")
      await panel.getByLabel("Premium override").press("Enter")
      await panel.getByLabel(/Override reason/).fill("Agreed with the broker")
      await panel.getByLabel(/Override reason/).press("Enter")
      await expect(total).toHaveText("40.00", { timeout: 60_000 })
      await saveAndAction()

      const newLimit = async (option: number, day: string, to: string) => {
        const next = await change(option, "MTA")
        await next.getByLabel("Effective date", { exact: true }).fill(day)
        await next.getByRole("button", { name: "Create" }).click()
        await expect(page.getByTestId("quote-reference")).toHaveText(`${REFERENCE}/${option + 1}`)
        await limit.fill(to)
        await limit.press("Enter")
      }
      // 50 more from 1 August, for 92 days; then 100 more from 15 June, which leaves that one nothing to charge.
      await newLimit(3, "2027-08-01", "4000")
      await expect(total).toHaveText("12.60", { timeout: 60_000 })
      // The policy's full term before and after each change, and what is charged from its day, however the browser writes one.
      await expect(panel.getByTestId("charge-entry-3")).toHaveText(/^Option 3, from .*2027260\.00350\.0040\.00$/)
      await expect(panel.getByTestId("charge-entry-own")).toHaveText(/^This MTA, from .*2027350\.00400\.0012\.60$/)
      await saveAndAction()
      await newLimit(4, "2027-06-15", "4500")
      await expect(total).toHaveText("25.48", { timeout: 60_000 })
      // Between the two by its date, which starts the later one from what it leaves.
      await expect(panel.getByTestId(/^charge-entry/)).toHaveText([/^Quote, from .*2026260\.00260\.00$/, /^Option 3,/, /^This MTA, from .*2027350\.00450\.0038\.08$/, /^Option 4, from .*2027450\.00450\.000\.00$/])
      await expect(panel.getByTestId("charged-to-be-charged")).toHaveText("338.08")
      await expect(panel.getByTestId("charged-so-far")).toHaveText("312.60")
      await page.screenshot({ path: testInfo.outputPath("app-mta-out-of-order.png") })
      // On a screen too low for them all, the entries scroll between the heads and the totals with their boxes.
      const tall = page.viewportSize()!
      await page.setViewportSize({ width: tall.width, height: 440 })
      expect(await panel.evaluate((node) => node.scrollHeight - node.clientHeight)).toBeGreaterThan(50)
      for (const last of [false, true]) {
        await expect(panel.getByLabel("Premium override")).toBeInViewport({ ratio: 1 })
        await expect(panel.getByRole("columnheader", { name: "Full term after" })).toBeInViewport({ ratio: 1 })
        await page.screenshot({ path: testInfo.outputPath(`app-mta-low-${last ? "end" : "start"}.png`) })
        await panel.evaluate((node) => node.scrollTo(0, node.scrollHeight))
      }
      await page.setViewportSize(tall)
      await saveAndAction()

      const cancel = await change(5, "Cancel policy")
      await cancel.getByRole("checkbox", { name: "Cancelled from inception" }).check()
      await expect(cancel.getByLabel("Effective date", { exact: true })).toHaveValue("2026-11-01")
      await cancel.getByLabel(/Cancellation reason/).fill("Not wanted")
      await cancel.getByRole("button", { name: "Create" }).click()
      await expect(page.getByTestId("quote-reference")).toHaveText(`${REFERENCE}/6`)
      await expect(total).toHaveText("338.08", { timeout: 60_000 })
      await page.screenshot({ path: testInfo.outputPath("app-cancellation.png") })
      // Its window's values are what it was made with, so only what it charges is new to save.
      await panel.getByLabel("Premium override").fill("338.08")
      await panel.getByLabel("Premium override").press("Enter")
      await panel.getByLabel(/Override reason/).fill("In full")
      await panel.getByLabel(/Override reason/).press("Enter")
      await expect(total).toHaveText("338.08", { timeout: 60_000 })
      await saveAndAction()

      const { charged } = readStore({ charged: { sql: "SELECT quote_option, premium_override, premium_charged, total_charged FROM transaction_details WHERE quote_reference = ? AND quote_option <> 2 ORDER BY quote_option", params: [REFERENCE] } })
      expect(charged).toEqual([
        { quote_option: 1, premium_override: null, premium_charged: 260, total_charged: 260 },
        { quote_option: 3, premium_override: 40, premium_charged: 40, total_charged: 40 },
        { quote_option: 4, premium_override: null, premium_charged: 12.6, total_charged: 12.6 },
        { quote_option: 5, premium_override: null, premium_charged: 25.48, total_charged: 25.48 },
        { quote_option: 6, premium_override: -338.08, premium_charged: -338.08, total_charged: -338.08 },
      ])
      await page.goto(`${app.url}/policies/${REFERENCE}`)
      await expect(page.getByTestId("term-1")).toContainText("Cancelled from inception")
      // Each step of an option is a row, with what the premium came to, and each change is one row.
      await expect(page.getByTestId(`step-${LABEL}`)).toHaveCount(8)
      await expect(page.getByTestId(`step-${LABEL}`).nth(4)).toContainText(`Reopened: ${REOPENED_BECAUSE}250.00250.00250.00`)
      await expect(page.getByTestId(`step-${LABEL}`).nth(6)).toContainText(/Final.*Amended.*250\.00250\.00/)
      await expect(page.getByTestId(`entry-${LABEL}`)).toContainText(`Amended: ${AMENDED_BECAUSE}`)
      await expect(page.getByTestId(`entry-${LABEL}`)).toContainText("260.00260.00260.00")
      for (const change of [3, 4, 5, 6]) {
        await expect(page.getByTestId(`entry-${REFERENCE}/${change}`)).toContainText("Actioned")
        await expect(page.getByTestId(`step-${REFERENCE}/${change}`)).toHaveCount(0)
      }
      await expect(page.getByTestId(`entry-${REFERENCE}/3`)).toContainText("350.0040.00300.00")
      await expect(page.getByTestId(`entry-${REFERENCE}/4`)).toContainText("400.0012.60312.60")
      await expect(page.getByTestId(`entry-${REFERENCE}/5`)).toContainText("450.0025.48338.08")
      await expect(page.getByTestId(`entry-${REFERENCE}/6`)).toContainText("-338.080.00")
      await page.getByTestId(`entry-${REFERENCE}/6`).scrollIntoViewIfNeeded()
      await page.screenshot({ path: testInfo.outputPath("app-policy.png") })

      // Archived, the renewal leaves the page for the archive's screen, until it is restored there.
      await page.getByRole("button", { name: `Archive ${REFERENCE}/2` }).click()
      await expect(page.getByTestId("term-2")).toHaveCount(0)
      await page.getByRole("button", { name: "Archive (1)" }).click()
      await expect(page.getByTestId("term-1")).toHaveCount(0)
      await expect(page.getByTestId(`entry-${REFERENCE}/2`)).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath("app-policy-archive.png") })
      await page.getByRole("button", { name: `Restore ${REFERENCE}/2` }).click()
      await expect(page.getByTestId("term-1")).toBeVisible()
      await expect(page.getByTestId("term-2")).toBeVisible()
    })

    await test.step("the one list of quotes, its statuses turned on and off, and a draft archived from it and restored", async () => {
      await page.goto(app.url)
      const row = (reference: string) => page.getByTestId(`policy-row-${reference}`)
      await expect(page.getByTestId("status-filter-cancelled")).toContainText("1")
      await expect(page.getByRole("table", { name: "Quotes" }).getByRole("row")).toHaveCount(1)
      await page.getByTestId("status-filter-cancelled").click()
      await expect(row(REFERENCE)).toBeVisible()
      await expect(page.getByRole("button", { name: `Archive ${REFERENCE}`, exact: true })).toBeDisabled()

      await makeQuote(page, OTHER, "Trawler")
      await expect(page).toHaveURL(`${app.url}/quotes/${OTHER}/1/edit`)
      // Save stands still as what was typed is committed, which a press on it does first.
      const save = page.getByTestId("save-quote")
      await expect(page.getByTestId("stage-draft")).toBeVisible()
      const stood = await save.boundingBox()
      await limit.fill("1000")
      await limit.press("Enter")
      await expect(unsaved).toBeVisible()
      expect(await save.boundingBox()).toEqual(stood)
      await save.click()
      await expect(unsaved).toHaveCount(0)
      await page.goto(`${app.url}/?status=draft,final,bound,cancelled`)
      await expect(row(OTHER)).toBeVisible()
      await expect(row(REFERENCE)).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath("app-quotes-list.png") })

      await page.getByRole("button", { name: `Archive ${OTHER}` }).click()
      await expect(row(OTHER)).toHaveCount(0)
      await page.getByTestId("status-filter-archived").click()
      await expect(row(OTHER).getByTestId("stage-archived")).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath("app-quotes-list-archived.png") })
      await page.getByRole("button", { name: "Undo" }).click()
      await page.getByTestId("status-filter-archived").click()
      await expect(row(OTHER).getByTestId("status-draft")).toBeVisible()
    })

    await test.step("the reference of a quote archived keyed again, the new one the option after it and the archived one not restored beside it", async () => {
      await page.getByRole("button", { name: `Archive ${OTHER}` }).click()
      await expect(page.getByTestId(`policy-row-${OTHER}`)).toHaveCount(0)
      await makeQuote(page, OTHER, "Trawler, keyed again")
      await expect(page).toHaveURL(`${app.url}/quotes/${OTHER}/2/edit`)
      await expect(page.getByTestId("quote-reference")).toHaveText(`${OTHER}/2`)

      await page.goto(`${app.url}/policies/${OTHER}`)
      await expect(page.getByTestId(`entry-${OTHER}/2`)).toBeVisible()
      await expect(page.getByTestId(`entry-${OTHER}/1`)).toHaveCount(0)
      await page.getByRole("button", { name: "Archive (1)" }).click()
      await expect(page.getByTestId(`entry-${OTHER}/1`).getByText("Trawler", { exact: true })).toBeVisible()
      const restore = page.getByRole("button", { name: `Restore ${OTHER}/1` })
      await expect(restore).toBeDisabled()
      await expect(restore).toHaveAttribute("title", `Restore: ${OTHER} is now used by ${OTHER}/2, so ${OTHER}/1 stays archived.`)
      await page.screenshot({ path: testInfo.outputPath("app-policy-reference-again.png") })
    })

    const restarted = await test.step("a column added to the form refuses dev's quote, naming it, as the app starts again, its list still read and its table left as it was", async () => {
      const policy = readFormFile("schema/policy.json")
      writeFormFiles({ "schema/policy.json": { ...policy, inputs: [...policy.inputs, { name: "excess", type: "int" }] } })
      await app.stop()
      const again = await serve(staticDir)

      // The list reads quote_details alone, which still fits.
      await page.goto(again.url)
      await expect(page.getByTestId("quotes-page")).toBeVisible()
      await expect(page.getByTestId("quotes-error")).toHaveCount(0)
      // The quote reads every table: opening it names the column policy lacks.
      await page.goto(`${again.url}/quotes/${REFERENCE}/1`)
      const refused = page.getByTestId("quote-load-error")
      await expect(refused).toContainText("The dev database doesn't match the form:")
      await expect(refused).toContainText("Missing fields: policy.excess")
      await page.screenshot({ path: testInfo.outputPath("app-quote-refused.png") })
      const { columns } = readStore({ columns: { sql: "SELECT name FROM pragma_table_info('policy')" } })
      expect(columns.map((column) => column.name)).not.toContain("excess")
      return again
    })

    await test.step("the schema pane compares the form with dev's tables, marking the column, and its SQL run on dev opens the quotes", async () => {
      await page.goto("/")
      await page.getByTestId("view-switcher-workbench").click()
      await page.getByRole("button", { name: "Schema" }).click()
      await page.getByRole("combobox", { name: "Database", exact: true }).selectOption("dev")
      const fieldStatus = page.getByTestId("database-mark-policy-excess")
      await expect(fieldStatus).toContainText("New column")
      await fieldStatus.click()
      await expect(page.getByRole("region", { name: "Database details for policy.excess", exact: true })).toContainText("initially empty")
      await expect(page.getByRole("textbox", { name: "Label of excess" })).toHaveCount(0)
      await page.getByTestId("schema-column-excess").scrollIntoViewIfNeeded()
      await page.screenshot({ path: testInfo.outputPath("schema-field-details.png") })
      const viewport = page.viewportSize()!
      await page.setViewportSize({ width: 500, height: 844 })
      await page.getByTestId("schema-pane").screenshot({ path: testInfo.outputPath("schema-search-database-narrow.png") })
      await page.setViewportSize(viewport)

      await page.getByText(/^Database changes/).click()
      await expect(page.getByRole("region", { name: "Changes for policy" })).toContainText("excess")
      await page.screenshot({ path: testInfo.outputPath("schema-sql-options.png") })
      await page.getByText(/^Database changes/).click()
      await page.getByRole("button", { name: "Export SQL", exact: true }).click()
      const window = page.getByTestId("store-sql-window")
      await expect(window.getByRole("combobox")).toHaveCount(0)
      await expect(window.getByRole("button", { name: /Refresh|Check/ })).toHaveCount(0)
      const sql = window.getByTestId("store-sql")
      await expect(sql).toBeVisible()
      await expect(sql).toContainText("ADD COLUMN excess")
      await page.screenshot({ path: testInfo.outputPath("schema-review.png") })
      await page.setViewportSize({ width: 390, height: 844 })
      await page.screenshot({ path: testInfo.outputPath("schema-review-narrow.png") })
      await page.setViewportSize(viewport)
      await page.setViewportSize({ width: 800, height: 480 })
      await page.screenshot({ path: testInfo.outputPath("schema-review-short.png") })
      await page.setViewportSize(viewport)
      const downloaded = page.waitForEvent("download")
      await window.getByRole("button", { name: "Download SQL" }).click()
      expect((await downloaded).suggestedFilename()).toBe("dev-database-schema.sql")
      await expect(window.getByText(/Compatible with this schema/)).toHaveCount(0)
      runOnStore(await sql.innerText())
      await window.getByRole("button", { name: "Close", exact: true }).click()
      await page.getByRole("button", { name: "Refresh", exact: true }).click()
      await expect(fieldStatus).toContainText("Matches")
      await expect(page.getByRole("option", { name: "dev", exact: true })).toHaveAttribute("aria-description", "Compatible")
      await page.getByText("Database changes · No additions", { exact: true }).click()
      await expect(page.getByText("No missing tables or columns.", { exact: true })).toBeVisible()

      const { columns } = readStore({ columns: { sql: "SELECT name FROM pragma_table_info('policy')" } })
      expect(columns.map((column) => column.name)).toContain("excess")
      // The app checks the store again on its own bound, with no restart.
      await page.goto(`${restarted.url}/quotes/${REFERENCE}/1`)
      await expect(page.getByTestId("quote-reference")).toHaveText(LABEL, { timeout: 60_000 })
      await expect(page.getByRole("main", { name: "Sheets" })).toBeVisible()
    })
  })
})
