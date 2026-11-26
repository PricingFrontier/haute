import { execFileSync } from "node:child_process"
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"

import { expect, type Page } from "@playwright/test"

import { commitMilestone, expectOnBranch, openGitPanel, test, toast } from "./gitJourneys"
import { e2eGit, e2eProjectRoot, e2eWorkingBranch, resetE2eProject } from "./projectIsolation"

// The team journey (specs/frontend-git-ui "Teammates' branches", "Creating from the latest
// default", "Bringing in the latest default"): a teammate's pushed branch opened from the
// branch manager, a branch started at the latest main, and the latest main brought in with
// a node both sides changed. The teammate is a second clone the test drives with git.

const pipelineFile = join("rating", "main.py")
const mineLine = 'value_doubled=pl.col("value") * 3'
const theirsLine = 'value_doubled=pl.col("value") * 4'
const baseLine = 'value_doubled=pl.col("value") * 2'

let scratch = ""
let bare = ""
let teammate = ""

function git(cwd: string, args: string[]): string {
  return execFileSync("git", args, { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] })
}

function teammateCommits(branch: string, from: string, line: string, message: string): void {
  git(teammate, ["fetch", "-q", "origin"])
  git(teammate, ["checkout", "-q", "-B", branch, from])
  const file = resolve(teammate, pipelineFile)
  writeFileSync(file, readFileSync(file, "utf8").replace(baseLine, line))
  git(teammate, ["commit", "-qam", message])
}

/** Change the pipeline on disk, as an editor outside Haute does, and reload so the canvas
 *  holds what is on disk before the toolbar's commit saves it. */
async function editOnDisk(page: Page, from: string, to: string, branch: string): Promise<void> {
  const file = resolve(e2eProjectRoot, pipelineFile)
  writeFileSync(file, readFileSync(file, "utf8").replace(from, to))
  await page.reload()
  await expectOnBranch(page, branch)
}

async function pushControl(page: Page) {
  const control = page.getByTestId("git-push-control")
  await expect(control).toBeVisible()
  return control
}

test.describe("working with a teammate through a remote", () => {
  test.beforeEach(() => {
    resetE2eProject()
    scratch = mkdtempSync(join(tmpdir(), "haute-e2e-team-"))
    bare = join(scratch, "origin.git")
    teammate = join(scratch, "teammate")
    git(scratch, ["init", "-q", "--bare", "-b", "main", bare])
    e2eGit(["remote", "add", "origin", bare])
    e2eGit(["push", "-q", "origin", "main", `${e2eWorkingBranch}`, `${e2eWorkingBranch}-save`])
    git(scratch, ["clone", "-q", bare, teammate])
    git(teammate, ["config", "user.name", "Teammate"])
    git(teammate, ["config", "user.email", "teammate@example.com"])
  })

  test.afterEach(() => {
    e2eGit(["remote", "remove", "origin"])
    rmSync(scratch, { recursive: true, force: true })
  })

  test("a teammate's branch is listed after Refresh, opened, saved to and pushed", async ({ page }) => {
    teammateCommits("teammate/rates", "origin/main", theirsLine, "Teammate's rates")
    git(teammate, ["branch", "-f", "teammate/rates-save", "teammate/rates"])
    git(teammate, ["push", "-q", "origin", "teammate/rates", "teammate/rates-save"])

    await page.goto("/")
    await expectOnBranch(page, e2eWorkingBranch)
    await openGitPanel(page)
    await page.getByTestId("teammate-branches-refresh").click()
    const row = page.getByTestId("teammate-branch").filter({ hasText: "teammate/rates" })
    await expect(row).toContainText("Teammate")
    await row.getByTestId("teammate-branch-open").click()
    await page.getByTestId("branch-manager-confirm-switch-go").click()
    await expectOnBranch(page, "teammate/rates")
    expect(readFileSync(resolve(e2eProjectRoot, pipelineFile), "utf8")).toContain(theirsLine)

    await editOnDisk(page, theirsLine, mineLine, "teammate/rates")
    await commitMilestone(page, "My change on the teammate's branch")
    await openGitPanel(page)
    const control = await pushControl(page)
    await control.getByTestId("git-push-button").click()
    await expect(toast(page, /Pushed/)).toBeVisible()
    expect(git(bare, ["rev-parse", "teammate/rates"]).trim()).toBe(e2eGit(["rev-parse", "teammate/rates"]).trim())
  })

  test("a new branch starts at the latest main", async ({ page }) => {
    teammateCommits("main", "origin/main", theirsLine, "Merge pull request #1")
    git(teammate, ["push", "-q", "origin", "main"])

    await page.goto("/")
    await openGitPanel(page)
    await page.getByTestId("branch-manager-create-input").fill("next-work")
    await page.getByTestId("branch-manager-create-menu").click()
    await page.getByTestId("branch-manager-create-from-default").click()
    await expectOnBranch(page, "next-work")
    expect(readFileSync(resolve(e2eProjectRoot, pipelineFile), "utf8")).toContain(theirsLine)
  })

  test("the latest main is brought in, a node both sides changed chosen as mine", async ({ page }) => {
    await page.goto("/")
    await expectOnBranch(page, e2eWorkingBranch)
    await editOnDisk(page, baseLine, mineLine, e2eWorkingBranch)
    await commitMilestone(page, "My rates")
    const file = resolve(e2eProjectRoot, pipelineFile)
    teammateCommits("main", "origin/main", theirsLine, "Merge pull request #2")
    git(teammate, ["push", "-q", "origin", "main"])

    await openGitPanel(page)
    const control = await pushControl(page)
    await control.getByTestId("git-bring-in-button").click()
    const dialog = page.getByTestId("bring-in-dialog")
    await expect(dialog.getByTestId("bring-in-incoming-commit")).toContainText("Merge pull request #2")
    const conflict = dialog.getByTestId("bring-in-conflict").filter({ hasText: "enriched" })
    await conflict.getByTestId("bring-in-conflict-toggle").click()
    await expect(conflict.getByTestId("bring-in-side").first()).toContainText("* 3")
    await expect(conflict.getByTestId("bring-in-side").last()).toContainText("* 4")
    await conflict.getByTestId("bring-in-yours").click()
    await dialog.getByTestId("bring-in-go").click()
    await expect(toast(page, "Brought in the latest main")).toBeVisible()
    await expect(dialog).not.toBeVisible()

    expect(readFileSync(file, "utf8")).toContain(mineLine)
    const parents = e2eGit(["rev-list", "--parents", "-n", "1", e2eWorkingBranch]).trim().split(" ")
    expect(parents).toHaveLength(4) // the milestone, its previous, its save and main's commit
    await expect(page.getByTestId("git-panel")).toContainText("Brought in the latest main from origin")
    await expect(page.locator(".react-flow__node").filter({ hasText: "enriched" })).toBeVisible()
  })
})
