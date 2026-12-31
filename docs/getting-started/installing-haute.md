# Installing Haute

Make sure you've [set up your environment](environment.md) first (VS Code and uv).

---

## Create a project and install Haute

Open the VS Code terminal and run these commands one at a time:

```powershell
uv init my-pricing-project
cd my-pricing-project
uv add haute
uv run haute init --target databricks
```

What each command does:

| Command | What it does |
|---|---|
| `uv init my-pricing-project` | Creates the project folder |
| `cd my-pricing-project` | Goes into that folder |
| `uv add haute` | Installs Haute into the project |
| `uv run haute init --target databricks` | Fills the project with Haute's starter files, listed below |

`uv run` runs Haute from the project's environment, which you have not activated yet (the next section does that).

`--target` names where you will deploy: `databricks` (the default), `container`, `azure-container-apps`, `aws-ecs` or `gcp-run`.

Before it writes anything, `haute init` asks two questions in the terminal, each as a numbered list. Press Enter at each to take the default:

- "How will this project price quotes?" The default is **Automated**, an API other systems call.
- "Where is the repository?" This is where your CI/CD runs, and the default is GitHub. `--ci` answers it in the command instead: `github` (the default), `gitlab`, `azure-devops` or `none`.

`haute init` then fills the project folder with everything Haute needs:

- `rating/main.py`: the starter pipeline, the one the editor opens
- `rating/utility/`: a folder for your own helper functions
- `files/`: a folder for your local data and run outputs
- `haute.toml`: a configuration file
- `tests/`: a starter test with an example test quote
- CI/CD workflow files
- `.env.example`: a credential template

It also removes the `main.py` that `uv init` created, because Haute uses `rating/main.py`.

Copy the credential template to `.env`:

```powershell
cp .env.example .env
```

Then open `.env` and fill in the values you have. The editor reads them when it starts, for example to reach your Databricks data and MLflow ([Step 3 of the Databricks guide](../deployment/targets/databricks.md#step-3-add-credentials-to-ci) says what reads each pair of variables). Git is told to ignore `.env`, so your credentials never leave your machine through Git.

---

## Activate the environment and run

`uv add` already created the project's virtual environment, `.venv`, and installed Haute into it.

!!! info "What is a virtual environment?"
    A virtual environment is a private space for your project's packages. Without one, installing packages would change your whole computer's Python setup. With a virtual environment, each project gets its own isolated set of packages. You activate it each time you open a new terminal.

Activate it and start the editor:

```powershell
.venv\Scripts\activate
haute serve
```

After the activate step, `(.venv)` appears in your terminal prompt: the virtual environment is active. `haute serve` then opens the Haute visual editor in your browser. If the editor opens, you're all set.

---

## Installing extras

If you use Databricks, for your data or as your deploy target, add the Databricks extra to the project:

```powershell
uv add "haute[databricks]"
```

It adds SQL access to Databricks tables and the Databricks SDK, at versions Haute supports. Haute needs them to browse the workspace and read or write its tables, and to check a deploy to Databricks.

The other extras are for a workbench project (its quote store's driver, and `azure`) and for a project that deploys to Azure Container Apps (`azure`). `haute init` adds the ones the project needs.

### XGBoost GPU training

Haute installs XGBoost's CPU-only build (`xgboost-cpu`). To train XGBoost models on an NVIDIA GPU on Windows or Linux, swap in the full CUDA build once with `haute gpu-setup`, then restart `haute serve`.

| Command | What it does |
|---|---|
| `haute gpu-setup` | Installs xgboost (CUDA) at the same version |
| `haute gpu-setup --check` | Reports the build, the GPU and whether GPU training works |
| `haute gpu-setup --cpu` | Switches back to `xgboost-cpu` |

- The command needs the NVIDIA driver: `nvidia-smi` must list the GPU.
- It checks the result in a fresh Python process.
- The CUDA build is a larger download (about 140 MB on Windows).
- Re-syncing the project (`uv sync`) restores `xgboost-cpu`. Run `haute gpu-setup` again afterwards.
- macOS has no CUDA build.

---

## Managed Windows computers

Some Windows Application Control policies allow a Python interpreter your organisation has approved, but block the small `.exe` files a Python environment generates to start its commands, such as `.venv\Scripts\haute.exe`. You don't need that file: every Haute command can also be run through Python, as `python -m haute`.

If the project already has a blocked `.venv`, recreate it from the approved Python path supplied by your IT team:

```powershell
uv venv --clear --python "C:\Path\To\Approved\python.exe" --no-managed-python --no-python-downloads
uv sync --no-managed-python --no-python-downloads
.\.venv\Scripts\python.exe -m haute serve
```

- `--clear` replaces only `.venv`.
- `uv sync` restores the project's declared packages.
- `--no-managed-python` stops uv using a Python it downloaded itself, and `--no-python-downloads` stops it downloading one. Together they keep the environment on the approved Python.

The third line starts the editor through the environment's own Python, so you don't need to activate the environment first.

- Once the environment is activated, the shorter `python -m haute serve` does the same.
- Both of these forms and plain `haute serve` are the same command and accept the same options.
- The `python -m haute` form works for `haute init` too: `python -m haute init`.

### Starting a new project on a managed computer

The `.venv` folder is the project's own environment, the same kind of folder `python -m venv` makes. To start a new project, make it from the approved Python in place of the three commands at the top of this page:

```powershell
uv init my-pricing-project --python "C:\Path\To\Approved\python.exe" --no-python-downloads
cd my-pricing-project
uv venv --python "C:\Path\To\Approved\python.exe" --no-managed-python --no-python-downloads
uv add haute --no-python-downloads
.\.venv\Scripts\python.exe -m haute init --target databricks
.\.venv\Scripts\python.exe -m haute serve
```

- `uv venv` makes `.venv` from the approved Python, and `uv add` installs Haute into it.
- The last two lines run Haute through that environment's own Python, since the `haute.exe` launcher is what the policy blocks.

If uv itself is barred, see [Starting a new project without uv](#starting-a-new-project-without-uv).

If the approved Python interpreter itself is blocked, IT must permit or provision it. Haute does not bypass operating-system policy.

### When uv itself is barred

Some organisations bar uv (and ruff) altogether. Haute runs without them: each laptop installs with pip from `requirements.lock.txt`, a copy of the project's `uv.lock` that lists every package with its hash. Both files are made where uv runs: by CI on GitHub and Azure DevOps, and on GitLab by someone with uv (**Making the lock without CI**, below).

**How the lock is made on GitHub.** When you push a change to `pyproject.toml`, or first push the CI files that set this up, CI's **Package lock** workflow makes `uv.lock` and `requirements.lock.txt` from the packages it lists, and keeps them with its run when the branch doesn't hold them as made. The pull request's check named **Lock file and ruff checks** fails and says so until the branch holds them. Press **Push** in the editor's Git panel once the Package lock run has finished: it reads the two files from the run, with the sign-in Git uses for github.com, brings them in, commits them on their own as "Lock the project's packages", and pushes them, and the checks then pass. The same happens each time `pyproject.toml` changes.

- **Push saved them but didn't commit them.** You had other saves waiting, or a new project file went into the same save, so the lock is a save too. Commit, and it goes with them.
- **Push says the lock CI made is for other files.** You changed `pyproject.toml` since your last push: Commit and Push, wait for the Package lock run, then Push again.
- **Push says it couldn't read the lock CI made.** It says why. Most often Git has no sign-in for github.com that can read the repository's workflow runs: use **Sign in** in the Git panel, then Push again.
- **Push brought nothing in.** The Package lock run hasn't finished, it found the branch's lock as it should be, or it failed before making one, as its log on GitHub says: fix what it names in `pyproject.toml` and push. When the failure wasn't the project's (a package index out of reach, say), use **Re-run jobs** on the run in GitHub; a run too old to re-run is replaced by your next push that changes `pyproject.toml`. Then Push again. If the pull request's **Lock file and ruff checks** still fails, the default branch's packages changed: use **Bring in** in the Git panel, Push, and once the Package lock run has finished, Push again.

**How the lock is made on Azure DevOps.** Azure DevOps starts no run when you push a working branch, so the editor's **Push** starts the pipeline's **Package lock** run itself, once your push has landed, and says so. The run makes `uv.lock` and `requirements.lock.txt` from the packages `pyproject.toml` lists, and keeps them when the branch doesn't hold them as made. Press **Push** again once it has finished, a few minutes later: it reads the two files from the run, brings them in, commits them on their own as "Lock the project's packages", and pushes them. The pull request's check named **Lock file and ruff checks** fails until the branch holds them. Push needs you signed in for this: where the Git panel says **Not signed in to Azure DevOps pipelines**, press **Sign in** first ([Signing in to Azure DevOps pipelines](../building-models/versions.md#signing-in-to-azure-devops-pipelines)). [Azure DevOps Pipelines](../deployment/ci/azure-devops.md#bringing-the-lock-in) has what Push says when it brings no lock in, and how to make the lock by hand.

A project you start on a computer without uv is set up for this already ([Starting a new project without uv](#starting-a-new-project-without-uv)).

**Setting up a project started where uv is installed.** Open a GitHub or Azure DevOps project in the editor on a computer without uv. A banner at the top says uv isn't on this computer and CI can make the project's package lock instead. Press **Have CI make it**:

- The editor sets the project up as CI needs: `haute.toml`, the CI files and `.env.example` change, as Haute writes them for the version you run.
- When the project's `uv.lock` holds an older Haute than the one you run, or `pyproject.toml` asks for a version that leaves yours out, `pyproject.toml` is changed to ask for at least yours, because the CI it sets up runs your Haute's commands. CI then locks it with everything else.
- The change is saved and goes with your next commit. Commit and Push, and CI makes the lock as above.

**Not now** hides the banner until you restart `haute serve`. On GitHub, CI needs no permission set up to keep the two files, and Push reads them from the repository itself, not a fork ([GitHub Actions](../deployment/ci/github-actions.md#computers-without-uv)).

**Making the lock without CI.** On GitLab, CI can't make the lock for the editor to bring in, because the sign-in Git holds for GitLab can't read a pipeline's files ([GitLab](../deployment/ci/gitlab.md#computers-without-uv)). Someone with uv, IT or a maintainer, makes the two files from the project folder and commits them, each time `pyproject.toml` changes:

```powershell
uv lock
uv export --locked --no-dev --no-emit-project --no-header --format requirements-txt -o requirements.lock.txt
```

The project must depend on a released Haute from a package index (PyPI, or one your company runs), because pip refuses a path or editable dependency when it checks hashes.

**Each laptop.** Run these three lines from the project folder, using the approved Python's path from IT. The same three lines set a laptop up and bring it up to date after `requirements.lock.txt` changes:

```powershell
& "C:\Path\To\Approved\python.exe" -m venv --clear .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements.lock.txt
.\.venv\Scripts\python.exe -m haute serve
```

- `--clear` empties `.venv` first, so a package the lock dropped goes too. Stop `haute serve` before running it: Windows won't delete files in use.
- `python -m pip` and `python -m haute` avoid the generated `pip.exe` and `haute.exe` launchers, which application control often blocks.
- `--require-hashes` checks every download against the hash in the file, and `--only-binary=:all:` makes a package with no ready-built wheel fail clearly instead of being built from source, which needs a compiler.

**What the laptop reaches.** Where your company limits which hosts its computers can reach, a laptop set up this way needs these, all on HTTPS port 443:

- `pypi.org` and `files.pythonhosted.org`, for the installs.
- For a repository on Azure DevOps, `dev.azure.com`, for Git and the editor's Push.
- For the lock CI made on Azure DevOps, a host whose name ends `.artifacts.visualstudio.com`, which Push downloads it from, and `login.microsoftonline.com`, for signing in to Azure DevOps pipelines.

pip, Git and Push go through the proxy that the `HTTPS_PROXY` environment variable names, where your company sets one. The editor's own page loads nothing from the internet.

**A project with no `requirements.lock.txt` yet.** Until it is made, install Haute on its own, so you can open the editor and set the project up ([Setting up a project started where uv is installed](#when-uv-itself-is-barred)):

```powershell
& "C:\Path\To\Approved\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install haute
.\.venv\Scripts\python.exe -m haute serve
```

Once Push has brought the lock in (or Bring in, where someone else made it), a banner says `requirements.lock.txt` changed: run the first two lines of the laptop setup above, so the laptop has the versions the lock names.

**Adding or changing a dependency.** Add it to `dependencies` in `pyproject.toml`, then commit and Push. On GitHub, CI makes the new lock when you push the change, and the next Push brings it in. On Azure DevOps, the Push that sends the change starts the run that makes the new lock, and a Push after that run has finished, a few minutes later, brings it in. On GitLab, whoever makes the lock makes it again. `pip install` on a laptop changes that laptop, not the project.

**When `requirements.lock.txt` changes.** Something you do in the editor's Git panel can bring in a changed `requirements.lock.txt`: Bring in, switching branch, a restore, or opening a teammate's branch. A banner at the top of the editor says so until you dismiss it or restart `haute serve`. When you see it:

1. Stop `haute serve`.
2. Run the first two lines of the laptop setup again.
3. Start `haute serve` again.

A `git pull` in a terminal lists the files it changed. When `requirements.lock.txt` is among them, do the same.

**Commits and checks.**

- The project's pre-commit hook runs ruff through uv, so on a laptop without uv it leaves ruff to CI and says so ([Versions](../building-models/versions.md#on-a-computer-without-uv)).
- A copy you clone gets the hook when you open it in Haute and choose your working branch. If you only commit from a terminal, copy it in first with `cp .githooks/pre-commit .git/hooks/`.
- The project's tests, type checks and ruff run in CI. The tools that run them (pytest, mypy and ruff) are in the project's `dev` dependency group. `requirements.lock.txt` leaves that group out, so a laptop set up this way doesn't have them. The group is left out because ruff installs as a program, `ruff.exe`, which these organisations bar.

**The underwriter app.** To try the underwriter app on the laptop, run `.\.venv\Scripts\python.exe -m haute app serve`, which works without uv ([Trying the app on your machine](../workbench-deployment/index.md#trying-the-app-on-your-machine)). It builds the app's release and leaves it in the project folder. `.\.venv\Scripts\python.exe -m haute app test` then runs your test quotes through that release. `haute app build`, which also makes the files the app's image is built from (the image's build context), needs uv, so leave it to CI, which runs it.

**"Access is denied" when running the first line again**

- **What you see.** `python -m venv --clear .venv` stops with `[WinError 5] Access is denied`, naming a file under `.venv` (often a `.pyd`).
- **Why.** A Python process still holds files in that `.venv`: `haute serve` or `haute app serve`, or one of their worker processes. By the time the command stops, it has removed part of `.venv`.
- **What to do.** Stop every terminal running `haute serve` or `haute app serve`, and check Task Manager for a `python.exe` from that `.venv`. Then run the first two lines again: they rebuild `.venv` whole.

#### Starting a new project without uv

A new project needs neither uv nor an existing project to copy. From the folder you keep projects in:

```powershell
mkdir my-pricing-project
cd my-pricing-project
git init
& "C:\Path\To\Approved\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install haute
.\.venv\Scripts\python.exe -m haute init --target databricks
.\.venv\Scripts\python.exe -m haute serve
```

- `git init` makes the folder a Git repository, which Haute needs before it will open a project. (`uv init` does this for you, which is why the commands at the top of this page have no such line.)
- `haute init` writes the version of the approved Python to `.python-version`. The project's CI jobs and its deployed model run that version too.
- `haute init` sees that uv is not installed. With GitHub, the default, or `--ci azure-devops`, it sets the project up so that CI makes `uv.lock` and `requirements.lock.txt` (`requirements_lock = true` under `[ci]` in `haute.toml`); with `--ci gitlab` it says to make them where uv is installed ([Making the lock without CI](#when-uv-itself-is-barred)). Its next steps start the editor as the last line above does.

The project has no lock yet. On GitHub, CI makes it at the first push, and the next Push brings it in ([How the lock is made on GitHub](#when-uv-itself-is-barred)). On Azure DevOps, Push starts the run that makes it once the project's pipeline exists, and a Push after that run has finished brings it in. A banner in the editor then says `requirements.lock.txt` changed: run the first two lines of the laptop setup above, so the laptop has the versions the lock names.

---

## Troubleshooting

### `haute serve` doesn't open anything in my browser

Look at the terminal output for a line like `Uvicorn running on http://localhost:8000`. Copy that address and paste it into your browser. If you see an error, make sure your virtual environment is active (`(.venv)` in your prompt).

### `(.venv)` isn't showing in my terminal prompt

Run `.venv\Scripts\activate`. You need to do this every time you open a new terminal window.

### macOS: XGBoost or LightGBM will not load

The macOS wheels of XGBoost and LightGBM use the system's OpenMP runtime, which macOS does not ship. If training or scoring an XGBoost or LightGBM model fails with an error mentioning `libomp.dylib`, install it with [Homebrew](https://brew.sh) and restart `haute serve`:

```bash
brew install libomp
```

Windows and Linux installs need no extra step.

### macOS: memory limits are watched, not enforced

Previews, imports, training and other heavy work run in separate worker processes, each with a memory limit. On Windows and Linux the operating system enforces that limit. macOS has no way for an ordinary program to do that, so there Haute watches each worker's memory and stops it once it passes its limit. A worker that allocates very quickly can briefly go past the limit before it is stopped, and macOS may slow down by swapping in that time, but Haute itself keeps running.

To refuse that work on macOS instead of watching it, set `HAUTE_WORKER_MEMORY_ENFORCEMENT=required` before `haute serve`.

---

## What's next?

You've got Haute running locally. From here:

- **Build a pipeline** - see the [Building the Pipeline](../building-models/index.md) guide to create your pricing pipeline
- **Build a workbench** - if underwriters will key quotes in, see [Building the Workbench](../building-the-workbench/index.md) to lay out the quote they fill in
- **Deploy it** - when you're ready to go live, head to [API Deployment](../deployment/index.md), or for a workbench project [Workbench Deployment](../workbench-deployment/index.md). If you're new to Git, CI/CD, and other deployment concepts, read [Before You Start](../deployment/before-you-start.md) first - it explains everything in plain English.
