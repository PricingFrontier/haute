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

`uv run` runs Haute from the project's environment, which you have not activated yet. `--target` names where you will deploy: `databricks` (the default), `container`, `azure-container-apps`, `aws-ecs` or `gcp-run`. `--ci` names where your CI/CD runs: `github` (the default), `gitlab`, `azure-devops` or `none`.

This fills the project folder with everything Haute needs: the starter pipeline `rating/main.py` (the pipeline the editor opens), a `rating/utility/` folder for your own helper functions, a `files/` folder for your local data and run outputs, a `haute.toml` configuration file, a starter test with an example test quote in `tests/`, CI/CD workflow files, and a `.env.example` credential template. It also removes the `main.py` that `uv init` created, because Haute uses `rating/main.py`.

Copy the credential template to `.env` and fill in the values you have: the editor reads them when it starts, for example to reach your Databricks data and MLflow ([Credentials](../deployment/index.md#credentials) says which reads what). `.env` is gitignored, so your credentials are never committed:

```powershell
cp .env.example .env
```

---

## Activate the environment and run

`uv add` already created the project's virtual environment, `.venv`, and installed Haute into it. Activate it and start the editor:

```powershell
.venv\Scripts\activate
haute serve
```

You'll see `(.venv)` appear in your terminal prompt after the activate step - that means the virtual environment is active. `haute serve` opens the Haute visual editor in your browser. If you see it, you're all set.

!!! info "What is a virtual environment?"
    A virtual environment is a private space for your project's packages. Without one, installing packages would change your whole computer's Python setup. With a virtual environment, each project gets its own isolated set of packages. You activate it each time you open a new terminal.

---

## Installing extras

Depending on your deploy target, you may need additional packages:

```powershell
uv add "haute[databricks]"         # Adds SQL support and pins Databricks clients
```

### XGBoost GPU training

Haute installs XGBoost's CPU-only build (`xgboost-cpu`). To train XGBoost models on an
NVIDIA GPU on Windows or Linux, swap in the full CUDA build once, then restart
`haute serve`:

```powershell
haute gpu-setup            # installs xgboost (CUDA) at the same version
haute gpu-setup --check    # reports the build, the GPU and whether GPU training works
haute gpu-setup --cpu      # switches back to xgboost-cpu
```

The command needs the NVIDIA driver (`nvidia-smi` must list the GPU) and checks the
result in a fresh Python process. The CUDA build is a larger download (about 140 MB on
Windows). Re-syncing the project (`uv sync`) restores `xgboost-cpu`; run
`haute gpu-setup` again afterwards. macOS has no CUDA build.

---

## Troubleshooting

### Managed Windows computers

Some Windows Application Control policies allow an organisation-approved Python interpreter but block generated console launchers such as `.venv\Scripts\haute.exe`. Haute exposes the same CLI directly through Python, so the console launcher is optional.

If the project already has a blocked `.venv`, recreate that dependency environment from the approved Python path supplied by your IT team. `--clear` replaces only `.venv`; `uv sync` restores the project's declared packages. The two policy flags prevent uv from substituting a managed download:

```powershell
uv venv --clear --python "C:\Path\To\Approved\python.exe" --no-managed-python --no-python-downloads
uv sync --no-managed-python --no-python-downloads
.\.venv\Scripts\python.exe -m haute serve
```

Calling the environment's Python explicitly means activation is optional. Once it is activated, the shorter `python -m haute serve` is equivalent. Both module forms and `haute serve` invoke the same command implementation and accept the same options. The module form works for `haute init` too: `python -m haute init`. If the approved Python interpreter itself is blocked, IT must permit or provision that runtime; Haute does not bypass operating-system policy.

#### When uv itself is barred

Some organisations bar uv (and ruff) altogether. Haute runs without them: each laptop installs with pip from `requirements.lock.txt`, a copy of the project's `uv.lock` that lists every package with its hash. Whoever maintains the project makes it on a computer where uv is installed.

**The maintainer, once.** Set `requirements_lock = true` under `[ci]` in `haute.toml` and run `uv run haute ci update`, which adds a check of the file to CI. Then export the file and commit it:

```powershell
uv export --locked --no-dev --no-emit-project --no-header --format requirements-txt -o requirements.lock.txt
```

Export it again, and commit it, whenever the project's dependencies change: CI fails while it doesn't match `uv.lock`. The project must depend on a released Haute from PyPI, because pip refuses a path or editable dependency when it checks hashes.

**Each laptop.** From the project folder, with the approved Python's path from IT. The same three lines set a laptop up and bring it up to date after `requirements.lock.txt` changes:

```powershell
& "C:\Path\To\Approved\python.exe" -m venv --clear .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements.lock.txt
.\.venv\Scripts\python.exe -m haute serve
```

- `--clear` empties `.venv` first, so a package the lock dropped goes too. Stop `haute serve` before running it: Windows won't delete files in use.
- `python -m pip` and `python -m haute` avoid the generated `pip.exe` and `haute.exe` launchers, which application control often blocks.
- `--require-hashes` checks every download against the hash in the file, and `--only-binary=:all:` makes a package with no ready-built wheel fail clearly instead of being built from source, which needs a compiler.

To add or change a dependency, ask whoever maintains the project: they change it where uv is, then lock, export and commit. `pip install` on a laptop changes that laptop, not the project.

When something you do in the editor's Git panel brings in a changed `requirements.lock.txt` (Bring in, switching branch, a restore, opening a teammate's branch), a banner at the top of the editor says so until you dismiss it or restart `haute serve`: stop `haute serve`, run the first two lines again, and start it again. A `git pull` in a terminal lists the files it changed; when `requirements.lock.txt` is among them, do the same.

The project's pre-commit hook runs ruff through uv, so on a laptop without uv it leaves ruff to CI and says so ([Versions](../building-models/versions.md#on-a-computer-without-uv)). A copy you clone gets the hook when you open it in Haute and choose your working branch; if you only commit from a terminal, copy it in first with `cp .githooks/pre-commit .git/hooks/`. The project's tests, type checks and ruff run in CI: its `dev` group holds ruff, whose wheel is `ruff.exe`, so the lock leaves it out.

To try the underwriter app on the laptop, `.\.venv\Scripts\python.exe -m haute app serve` works without uv ([Trying the app on your machine](../workbench-deployment/index.md#trying-the-app-on-your-machine)), and `.\.venv\Scripts\python.exe -m haute app test` runs your test quotes through the release it leaves. `haute app build`, which makes the image's build context, needs uv: CI runs it.

**"Access is denied" when running the first line again**

`python -m venv --clear .venv` stops with `[WinError 5] Access is denied`, naming a file under `.venv` (often a `.pyd`), when a Python process still holds files in that `.venv`: `haute serve` or `haute app serve`, or one of their worker processes. By then it has removed part of `.venv`. Stop every terminal running `haute serve` or `haute app serve` (and check Task Manager for a `python.exe` from that `.venv`), then run the first two lines again: they rebuild `.venv` whole.

### macOS: XGBoost or LightGBM will not load

The macOS wheels of XGBoost and LightGBM use the system's OpenMP runtime, which macOS does not ship. If training or scoring an XGBoost or LightGBM model fails with an error mentioning `libomp.dylib`, install it with [Homebrew](https://brew.sh) and restart `haute serve`:

```bash
brew install libomp
```

Windows and Linux installs need no extra step.

### macOS: memory limits are watched, not enforced

Previews, imports, training and other heavy work run in separate worker processes, each with a memory limit. On Windows and Linux the operating system enforces that limit. macOS has no way for an ordinary program to do that, so there Haute watches each worker's memory and stops it once it passes its limit. A worker that allocates very quickly can briefly go past the limit before it is stopped, and macOS may slow down by swapping in that time, but Haute itself keeps running.

To refuse that work on macOS instead of watching it, set `HAUTE_WORKER_MEMORY_ENFORCEMENT=required` before `haute serve`.

**`haute serve` doesn't open anything in my browser**

Look at the terminal output for a line like `Uvicorn running on http://localhost:8000`. Copy that address and paste it into your browser. If you see an error, make sure your virtual environment is active (`(.venv)` in your prompt).

**`(.venv)` isn't showing in my terminal prompt**

Run `.venv\Scripts\activate`. You need to do this every time you open a new terminal window.

---

## What's next?

You've got Haute running locally. From here:

- **Build a pipeline** - see the [Building the Pipeline](../building-models/index.md) guide to create your pricing pipeline
- **Deploy it** - when you're ready to go live, head to [API Deployment](../deployment/index.md), or for a workbench project [Workbench Deployment](../workbench-deployment/index.md). If you're new to Git, CI/CD, and other deployment concepts, read [Before You Start](../deployment/before-you-start.md) first - it explains everything in plain English.
