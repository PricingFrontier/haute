# Setting Up Your Environment

You need two things installed: **VS Code** and **uv**.

---

## 1. VS Code

**VS Code** (Visual Studio Code) is a free code editor from Microsoft. You'll use it for two things:

- **Its built-in terminal**, where you run the commands that install and start Haute.
- **Opening the project's files**, such as a pipeline file, when you need to view or edit one directly.

You don't build the pipeline in VS Code. You build it in Haute's own editor, which opens in your browser when you start Haute ([Installing Haute](installing-haute.md)).

To install VS Code:

1. **Download it** from [code.visualstudio.com](https://code.visualstudio.com/) and run the installer.
2. During installation, **tick "Add to PATH"** and **tick "Register Code as an editor for supported file types"**.
3. Once installed, open it from the Start menu by searching for **Visual Studio Code**.

---

## 2. uv

**uv** is a fast Python package manager. It handles Python installation, virtual environments, and dependencies for you. When you create your Haute project, uv downloads and manages the right version of Python automatically, so you don't need to install Python separately. The exception is a computer your IT team manages: see [Managed Windows computers](#managed-windows-computers) below.

To install uv:

1. Open the VS Code terminal (Ctrl + Shift + ') and run:

    ```powershell
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    ```

2. Close and reopen the terminal.
3. Type `uv --version` to check it worked.

See [uv installation docs](https://docs.astral.sh/uv/getting-started/installation/) if you run into trouble.

### Managed Windows computers

If your organisation uses Windows Application Control (a Windows policy that limits which programs may run), use a Python 3.11 or later installation approved by your IT team instead of allowing uv to download one. Ask IT for the full path to that `python.exe`. [Installing Haute](installing-haute.md#managed-windows-computers) shows how to create the project environment from it. Haute then runs as an ordinary package inside that approved Python runtime.

If uv itself is barred, you don't need it. You install with pip, from a file in the project called `requirements.lock.txt`. On GitHub, CI makes it and the editor's Push brings it into the project. On Azure DevOps and GitLab it is made where uv is allowed, such as on a build machine, and committed. [When uv itself is barred](installing-haute.md#when-uv-itself-is-barred) has the commands. Three things then work differently:

- **Dependencies** (the packages the project needs) are listed in `pyproject.toml`. When it changes, the lock has to be made again: on GitHub, CI does it and the next Push brings it in. `pip install` changes your laptop, not the project.
- **When `requirements.lock.txt` changes**, recreate the environment by running the first two lines of the laptop setup on that page again.
- **Commits** skip ruff, the tool that checks and formats the project's Python. Ruff runs through uv, so without uv it can't run. The commit says ruff was skipped, and the project's CI runs ruff instead ([What is CI/CD?](../deployment/before-you-start.md#what-is-cicd)).

---

## Troubleshooting

**`command not found` when I type `uv`**

The terminal can't find uv yet (it isn't on your system PATH). Close and reopen VS Code after installing. If it still doesn't work, re-run the installer.

---

Once both are installed, head to **[Installing Haute](installing-haute.md)**.
