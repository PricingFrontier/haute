"""What a message that suggests a uv command adds for a computer whose policy bars uv.

Such a computer installs the project with pip from ``requirements.lock.txt``, which whoever
maintains the project exports where uv is (``[ci] requirements_lock``), so a hint naming
``uv add`` or ``uv sync`` names the route without uv too, rather than a pip command that
would not do what the uv one does.
"""

from __future__ import annotations

from haute._scaffold_files import REQUIREMENTS_LOCK_FILE

#: After a suggested ``uv add``: dependencies change only where uv is.
ADD_WITHOUT_UV = "or, on a computer without uv, ask whoever maintains the project's dependencies"
#: After a suggested ``uv sync``: the environment is rebuilt from the export.
SYNC_WITHOUT_UV = f"or, without uv, reinstall from {REQUIREMENTS_LOCK_FILE}"
