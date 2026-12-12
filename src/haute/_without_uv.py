"""What a message that suggests a uv command adds for a computer whose policy bars uv.

Such a computer installs the project with pip from ``requirements.lock.txt``, which CI makes
with ``uv.lock`` and the editor's Push brings in (``[ci] requirements_lock``), so a hint naming
``uv add`` or ``uv sync`` names the route without uv too, rather than a pip command that
would not do what the uv one does.
"""

from __future__ import annotations

from haute._scaffold_files import REQUIREMENTS_LOCK_FILE

#: After a suggested ``uv add``: without uv, a dependency is added to ``pyproject.toml`` and
#: CI locks it.
ADD_WITHOUT_UV = (
    "or, on a computer without uv, add it to dependencies in pyproject.toml: CI locks it at "
    "the next pull request, and Push in the editor brings the lock in"
)
#: After a suggested ``uv sync``: the environment is rebuilt from the export.
SYNC_WITHOUT_UV = f"or, without uv, reinstall from {REQUIREMENTS_LOCK_FILE}"
