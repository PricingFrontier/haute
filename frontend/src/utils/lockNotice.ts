import type { GitLockNotice } from "../api/types"

/** What the readiness's `lock_notice` says, in the analyst's words: a changed file means
 *  reinstalling from it; a removed one is never offered as the thing to install from. */
export function lockNoticeText(notice: GitLockNotice): string {
  if (notice.state === "removed") {
    return (
      "requirements.lock.txt was removed. Install as this branch's setup instructions say, " +
      "or ask whoever maintains the project's dependencies."
    )
  }
  if (notice.state === "unreadable") {
    return `requirements.lock.txt can't be read: ${notice.detail ?? "no reason was given"}.`
  }
  return (
    "requirements.lock.txt changed. If this computer installs from it with pip, stop haute " +
    "serve, run the setup's first two lines again, and start haute serve again. Where uv is " +
    "installed, run uv sync."
  )
}
