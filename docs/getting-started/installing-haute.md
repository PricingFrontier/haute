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

- **Build a pipeline** - see the [Building Models](../building-models/index.md) guide to create your pricing pipeline
- **Deploy it** - when you're ready to go live, head to [API Deployment](../deployment/index.md), or for a workbench project [Workbench Deployment](../workbench-deployment/index.md). If you're new to Git, CI/CD, and other deployment concepts, read [Before You Start](../deployment/before-you-start.md) first - it explains everything in plain English.
