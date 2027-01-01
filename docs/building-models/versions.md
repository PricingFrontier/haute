# Versions

Haute keeps your project's history as saves and milestones on a branch. A **branch** is
your own line of work on the project: your changes exist only there until they are
reviewed and merged. Click the branch name in the toolbar to open the Git panel, which
shows that history.

New to branches, pushing and pull requests?
[Before You Start](../deployment/before-you-start.md#git-workflow-branches-pull-requests-and-merging)
explains them in plain English.

## Saves and milestones

Every save (Ctrl+S) is recorded on your working branch, the branch you have chosen to work
on in Haute. **Commit**, in the toolbar, gathers the saves since the last milestone into a
milestone, under a message and, if you like, a version label.

The dialog that **Commit** opens has a box for the version label:

- **Current version**, under the box, shows the highest numbered label used so far and when
  it was made. Hover over it for its milestone.
- **Major**, **Minor** and **Patch**, beside the box, fill it with the next number after the
  current version: after 2.0 they give 3.0, 2.1 and 2.0.1.

A label names one milestone, so a label that is already used is refused. A version label
is a git tag on the milestone. It changes no file, not even the version in `pyproject.toml`.

The panel lists the saves since the last milestone in a highlighted box, then the
milestones. Opening a milestone shows the saves in it. Each row's commit code is a short ID
for that save or milestone.

A save is recorded exactly as you wrote it. Your project's git hooks (checks that git
runs when you commit) run when you **Commit**, as `git commit` would run them, over
everything the milestone records.

`haute init` sets up one of them, a pre-commit hook. It fixes and formats the Python
with ruff, a code-checking tool, and what it changes is recorded as one more save before
the milestone. A copy of the project you clone gets the same hook once you choose your
working branch.

[When a milestone is refused](#when-a-milestone-is-refused) says what to do when a hook
refuses.

## Sharing your work for review

**Push**, at the top of the Git panel, sends your branch and its saves to the remote you
choose, such as your team's repository on GitHub, GitLab or Azure DevOps. Nothing leaves
your computer until you press it. Then open a pull request from your branch on that site,
where your team reviews and merges it ([Before You Start](../deployment/before-you-start.md)
explains pull requests).

The line beside **Push** says how your branch stands against the remote: **synced**, or how
far ahead or behind it is. If the remote has changes you don't, **Catch up**
brings them in when it can do so without a merge; when it cannot, Haute offers **Spin off a
copy**, which keeps your work on a branch beside the shared one.

### Signing in to your remote

When you open the Git panel, Haute checks whether it can reach the remote. If you need to
sign in first, as on a new computer or the first time you use Azure DevOps, the panel says
**Not signed in to** and the site's name, with a **Sign in** button.

1. Press **Sign in**. A sign-in window opens from Git Credential Manager, the sign-in
    helper that comes with Git for Windows. It opens over your browser window.
2. Sign in with your work account.
3. Once the site accepts you, the **Not signed in to** line goes. Haute remembers the
    sign-in, so you won't be asked again on that computer.

Push, Catch up and the other actions never open a sign-in window themselves. If you need
to sign in, they say so.

Some repositories let anyone read them and ask you to sign in only to push. Haute checks
for that too, so the line shows before your first Push.

If no window opens, your computer has no helper that can show one. Haute's message then
gives a command. Run it once from a terminal in the project folder, sign in there, then come
back to Haute. It is one of these, and neither sends anything to the site:

```bash
git ls-remote origin
git push --dry-run origin HEAD
```

### Signing in to Azure DevOps pipelines

On Azure DevOps, Push also creates your project's pipeline, and the policy that runs it on pull
requests, where they are missing. Where your computers can't run uv, it starts the run that
makes the package lock too ([Azure DevOps Pipelines](../deployment/ci/azure-devops.md#step-3-create-the-pipeline)).
The sign-in above is for your code alone, so these need another. Until you have made it, the
Git panel says **Not signed in to Azure DevOps pipelines**, with a **Sign in** button.

1. Press **Sign in**. Microsoft's sign-in page opens in your browser.
2. Choose the account you use for Azure DevOps.
3. When the page says you can close it, go back to Haute. The line has gone.
4. Press **Push**, even if you have nothing new to push.

Haute keeps this sign-in until you stop it. The line is back the next time you start Haute, and
most often you only have to choose your account again.

- **You closed the page before you finished.** Open it again from your browser's history and
    finish there. Haute waits five minutes for it. After that, you can press **Sign in** again.
- **You signed in with the wrong account.** Stop Haute, start it again, and press **Sign in**.
- **You use the Azure CLI.** If you are signed in with `az login`, Push uses that sign-in and
    the line doesn't show. If it can't use it, Push says why and the line shows.

You can Push without signing in. Your work reaches Azure DevOps all the same, and Push says what
it left undone there.

### If the site refuses permission to push

After you sign in, Haute may say that the site **refused permission to push**. Catch up
still works, but the site will not take a Push from the account you signed in with, and
signing in again will not change that. Ask whoever manages the repository to give your
account write access.

### Your project's first Push

The first Push to an empty repository also publishes `main`, the branch your team merges
into. `main` becomes the repository's default branch.

On GitHub and Azure DevOps, Haute's CI runs when work reaches `main`, so a new project's
first version is always made on `main`.

A project whose first version was made outside Haute may have its branch named `master`
instead, the name Git for Windows uses. If that project has Haute's GitHub or Azure
DevOps CI, Push stops before sending anything and asks you to rename the branch first:

```bash
git branch -m master main
```

A repository that already has commits, such as one made on the site with a README and
then cloned, keeps the default branch it has. In that repository:

- Your first save records the project's own files along with your pipeline: `haute.toml`,
  `pyproject.toml`, `uv.lock`, the CI file and the rest of what `haute init` wrote. That
  save is called **Added project files**.
- Your first pull request then brings the whole project to the default branch, and there
  is nothing to `git add` yourself.
- Other files you keep beside the pipeline, such as data or notes, are still yours to add.

## Starting your next change

Once your pull request has merged, start the next change from what the team's main branch
holds now:

1. In the Git panel, type the new branch's name.
2. Open the arrow beside **Create**.
3. Choose **Create from origin's default branch** (the menu names each remote you have).

Haute reads the remote, starts the branch from what its default branch holds now, and
opens it.

Start each change this way. A branch made with **Create** starts from the branch you are
on, which causes two problems:

- It doesn't have what merged from your colleagues.
- After a pull request that was squashed (merged as one commit), it brings the old commits
  back, so the next pull request shows conflicts.

## Working with your team

A team shares a project through a remote on GitHub, GitLab or Azure DevOps. Each analyst
works on a branch of their own, pushes it, and gets it into `main` with a pull request on the
host, where it is reviewed and merged. Cloning the project and adding the remote are done
once, in a terminal (`git clone <url>`). Everything after that happens in Haute.

### Opening a teammate's branch

The branch manager, at the top of the Git panel, lists the branches your teammates have
pushed. They appear under the remote's name, each with who saved it last and when. The list
is what the remote held the last time Haute asked it. Choose **Refresh** to ask again. A
branch deleted on the remote leaves the list at the next Refresh.

Choose **Open** on a branch to make it your working branch. Its saves and milestones come
with it, and from then on it works like any branch you push:

- **Push** sends your saves to the remote.
- **Catch up** brings in saves your teammate has pushed since.
- If you have both saved since you last shared, Push is refused. **Spin off a copy** keeps
  your saves on a copy of the branch. Push the copy and open a pull request from it into the
  shared branch.

When a fresh clone first opens, the **Choose a working branch** dialog (the branch chooser)
lists the same branches.

### Bringing in the latest main

While you work, teammates' pull requests change `main`. **Bring in main**, beside Push,
brings those changes into your branch, so your pull request shows only your own changes
and is checked against the latest `main`.

Before you start:

- Commit your saves as a milestone. If you have saves not yet in a milestone, Haute opens
  the milestone dialog, then checks again.
- If your teammate has pushed to your branch since you last shared it, catch up.

Then:

1. Choose **Bring in main**. Haute asks the remote and shows what would come in: the
    milestones merged into `main` since your branch last had them. Nothing in your project
    changes yet.
2. Choose **Bring in**. It is recorded as one milestone, "Brought in the latest main from
    origin".

### When you and main changed the same thing

Usually your changes and `main`'s come together without a question: different nodes,
different files, or the same node changed the same way. When both changed the same thing
differently, Bring in lists each one and you choose whose version to keep:

- **A node** that you and `main` both changed. You keep **Yours** or take **main**'s, its
  code and its settings together. Open the node to see both versions side by side.
- **A node deleted on one side and changed on the other.** You keep the changed node or
  delete it.
- **Module code**, the imports and set-up code above the nodes, when both sides changed it.
- **A submodel's inputs and outputs**, when both sides changed them. A submodel used by several
  pipelines is asked about once.
- **A submodel deleted on one side and changed on the other.** You keep it or delete it.
- **A file** outside a pipeline, such as a rate table or a workbook. You keep one whole
  version, or the deletion when one side deleted it. A file renamed differently on each side is
  one choice between the two versions.

**Keep all your pipelines** and **Take all of main's pipelines** settle every pipeline choice at
once.

Connections and positions never need a choice. A connection either side added is kept, and
one either side removed goes. Positions take each side's moves, and yours where both moved
the same node.

If what you chose would leave a pipeline that does not load, for example a node whose code
uses an input the other version removed, Haute says which node and keeps your choices. Choose
the other version for it. To combine both versions of a node, keep one, then edit the node in
the editor and save. Your next milestone records the edit.

## Going back to a version

Choose **Restore this version** on any earlier save or milestone (the button on its row, or
right-click it). Your branch carries on from that version: Haute records its files as a new
save. The saves since then stay in the history, so you can undo the restore by restoring one
of them. You stay on the same branch, with nothing to reconnect.

The project root's `files/` is left as it is ([Project Files](project-files.md)).

## Starting a branch from a version

To try something from an earlier version without changing your branch, choose **Start a
branch from this version**, name the branch, and it opens at that version.

Right-clicking a row also offers:

- **New branch from here, stay on this branch**, which makes the branch without opening it;
- **Move the later saves to a new branch**, which puts the later saves on the new branch
  and winds this branch back to the version you chose. It is offered on the saves since
  the last milestone and on the latest milestone.

## Archiving and deleting branches

The branch manager at the top of the Git panel archives and deletes branches. An archived
branch stays under **Archived** until you restore it.

A deleted branch goes to **Deleted**, which keeps the 20 most recent deletions. Restore
brings one back exactly as it was. If another branch has taken its name since, Restore asks
for another name. Deleting or archiving the branch you are on leaves its last milestone
open, and the branch chooser opens.

Switching, archiving and deleting a branch can also be undone from the toolbar's Undo until
the page reloads.

Earlier versions of Haute could leave a branch in two parts if the server stopped during
an archive or a delete. Haute names such a branch when it starts, and the branch
manager lists it with **Repair**. Repair finishes an archive that stopped part way. A
branch that went missing comes back at its last milestone, with its saves since then
waiting to be committed again.

## Files changed outside Haute

A file you change in another program, such as a rate table saved in Excel, is on disk but not
in version history. The editor's **Save** saves what is on the canvas and in the workbench,
so it does not record that file. Before Haute switches branch, opens a new branch, catches up,
spins off a copy, or archives or deletes the branch you are on, it asks about such files and
names them. It also names a file you copied in where the other branch has one of that name.

- **Record** saves them as one save on the branch you are on, then goes on. The change stays
  with that branch.
- **Put back** returns them to the version history has, then goes on. A file version history
  does not have, such as one you copied in, is removed.

Recording before **Catch up** makes a save the shared branch does not have, so Catch up then
asks you to **Spin off a copy**, which keeps your save on a copy beside the shared line.

---

The sections from here to
[When git refuses the repository](#when-git-refuses-the-repository) are for when something
stops you.

## When a milestone is refused

If a hook refuses, nothing is committed and your saves are untouched. When the refusal comes
from the pre-commit hook, the message lists each problem by the node whose code holds it
(or by file and line outside a node), quoting the line:

```
Node `priced`: `check = df.filter(pl.col("x") > 0)` - Local variable `check` is assigned
to but never used (F841)
```

These are problems ruff cannot fix for you, because the fix depends on what you meant.
Open the node, change the line, save, and commit again. The common ones:

| Code | What it means | What to do |
|---|---|---|
| F841 | A variable is set but never used. | Delete the line, or use the variable. |
| F821 | A name is used that nothing defines, usually a typo. | Correct the name. The pipeline would fail on it when run. |
| E711 | `== None` or `!= None`. | In a Polars expression use `pl.col("x").is_null()` or `.is_not_null()`; for a Python value use `is None`. |
| E712 | `== True` or `== False`. | In a Polars expression compare the column itself, or use `~`; for a Python value use `if x:` or `is True`. |
| E741 | A variable named `l`, `O` or `I`. | Rename it. |
| E722 | A bare `except:`. | Name the exceptions to catch, such as `except ValueError:`. |

To keep a line as it is, end it with `# noqa: ` and its code, such as `# noqa: F841`. To
change which problems ruff checks for the whole project, edit the `[tool.ruff]` table in
`pyproject.toml`. The project's CI runs the same check on every pull request, so a problem
left here also fails there.

If the message instead says ruff could not run, the hook could not start `uv run ruff`:
check that uv is installed and that `uv sync` succeeds in the project folder. If your
computer's policy blocks uv, take it off PATH: the hook then skips ruff, as below.

Whoever installed uv is the one to take it off:

- **You installed it**, as [Setting up your environment](../getting-started/environment.md#2-uv)
  describes. Delete `uv.exe`, `uvx.exe` and `uvw.exe` from the `.local\bin` folder in your
  user folder (on macOS or Linux, `uv` and `uvx` from `~/.local/bin`). These are
  [uv's own steps](https://docs.astral.sh/uv/getting-started/installation/#uninstallation).
- **IT installed it.** Ask IT to remove it.

[When uv itself is barred](../getting-started/installing-haute.md#when-uv-itself-is-barred)
says how to work on a computer without uv.

## On a computer without uv

The hook runs ruff through uv. Where it finds no uv, as on a laptop whose policy bars it,
it checks nothing and lets the commit through, and the editor says so after the commit:
"uv wasn't found on this computer, so ruff didn't check this commit. Check it where uv is
installed, such as CI, before merging." A `git commit` from a terminal prints the same in
one line. The project's CI, where it has one, runs ruff on every pull request, printing what
ruff would fix and format, so a problem shows there instead.

## Viewing an earlier version

The toolbar reads **Viewing an earlier version** when the project was moved to an earlier
version outside Haute, for example with `git checkout` in a terminal. Click it to choose a
branch. The chooser starts on a new branch, because only a new branch keeps the version
that is open now. Choosing an existing branch opens that branch's latest save instead.

## Another tab or a terminal changes branch

When another tab switches the project's branch, or you check out a branch in a terminal, every
open tab follows: its toolbar shows the new branch without a reload. A project moved off its
working branch, as by `git checkout` in a terminal, opens the dialog that asks whether to go
back to your working branch or make the new one your working branch.

A save made from a tab before it has followed is refused, naming both branches. Nothing is
written, and your changes stay in the tab. Look at the branch the toolbar now shows, then save
again.

## An action that stopped part-way

Restoring a version, switching branch, catching up and the other version actions each take
several steps: a restore records the version, then writes its files. If one stops before it
finishes, the toolbar reads **Unfinished**, and its tooltip names the action and its files:
"Restoring a version stopped part-way: rating/main.py." That happens when the server stops
in the middle of one, or on Windows when another program holds one of the files open, such
as a CSV open in Excel.

Close any of the files another program has open, then choose **Retry**. Haute finishes the
action, or puts everything back as it was before it. Until then, saving, committing a
milestone, restoring a version and switching branch are refused.

If you changed one of the files after the action stopped, Retry leaves it alone and names
it. Move your changes aside, then choose **Retry** again.

## When git refuses the repository

Sometimes git itself will not work in a project, for a reason outside Haute. Saving still
writes your work to disk: the save's warning gives the reason, and the files are captured
at the next save once git works again.

Two causes show in the toolbar, which reads **Git refused**. Its tooltip says why and what
to do:

- **A folder git does not trust.** Git refuses a folder another account owns, as on a
  network share. The tooltip gives the command that trusts it, `git config --global --add
  safe.directory` and the folder. Run it, then reload the page.
- **Damaged settings.** A line of git's settings file, usually `.git/config`, cannot be
  read, or a setting that must be true or false is neither. The message names the line or
  the setting. Correct or remove it.

Two more causes are named when a save or a milestone meets them:

- **A lock file.** Another git program is using the repository, or one that stopped left its
  lock file behind. Wait for it to finish. If no git program is running, delete the file the
  message names, usually `.git/index.lock`.
- **Signing.** Git is set to sign every commit, and the signature could not be made. Check
  that your signing key is available and signs without asking for a passphrase.

---

The last section is something you set up once.

## Signed commits

A signed commit carries a signature made with the key of the person who recorded it, so
anyone can check who made each save and milestone, and that no one has changed it since.
Where pricing work is audited, signing every commit makes version history a record you can
show. Git checks the signatures; a hosting service such as GitHub or GitLab shows each
commit as verified.

Haute signs only when git is set to sign every commit. It then signs:

- each save, milestone and restore;
- the first milestone of a branch made from a save;
- the saves **Create & Move** copies to a new branch.

It uses the key and the format git is set to use.

To sign with an SSH key, run in the project's folder:

```
git config gpg.format ssh
git config user.signingkey ~/.ssh/id_ed25519.pub
git config commit.gpgsign true
```

Add `--global` to each to sign in every project. The key must sign without asking for a
passphrase while Haute runs: load it into your SSH agent, or use a key without one. A GPG key
works the same way, without the first line.

- When a commit cannot be signed, nothing is recorded and Haute says so (see **Signing**
  under [When git refuses the repository](#when-git-refuses-the-repository)).
- A mistyped `commit.gpgsign` is refused the same way, never read as "don't sign".
- The saves **Create & Move** copies are signed by whoever moves them. The copies keep each
  save's original author.
- Version labels are not signed. The milestone each one names is.
