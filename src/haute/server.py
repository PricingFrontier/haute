"""FastAPI backend for haute.

App factory, middleware, WebSocket sync, file watcher, and static serving.
Route handlers live in ``haute.routes.*`` — see:
  - ``routes/pipeline.py``  — pipeline CRUD, run, preview, trace, sink
  - ``routes/databricks.py``— Unity Catalog browsing only
  - ``routes/files.py``     — file browsing, schema inspection
  - ``routes/submodel.py``  — submodel create, get, dissolve
"""

import asyncio
import concurrent.futures
import hashlib
import json
import mimetypes
import os
import secrets
import threading
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from haute import __version__
from haute._artifact_paths import ordinary_path_problem
from haute._cpu_performance import configure_process_high_qos
from haute._dedicated_workers import open_dedicated_workers, shutdown_dedicated_workers
from haute._event_bus import DocumentUpdateExclusion, default_bus
from haute._execution_context import configure_execution_telemetry
from haute._failure_answers import answer_failure
from haute._file_ops import remove_dead_writers_stages, staging_files_under
from haute._interactive_workers import (
    shutdown_interactive_worker_pool,
    start_interactive_worker_pool,
)
from haute._json_shred._runtime_storage import recover_json_runtime_storage
from haute._local_security import (
    SESSION_TOKEN_COOKIE,
    TRUSTED_HOSTS_ENV,
    LocalSessionMiddleware,
    LocalTrustedHostMiddleware,
    local_session_auth_disabled,
    local_session_token,
    websocket_rejection_reason,
)
from haute._logging import configure_logging, get_logger
from haute._pipeline_recovery import pipeline_document_fingerprint
from haute._pipeline_settings import (
    PipelineSettingsError,
    follow_chunk_rows,
    stop_following_chunk_rows,
)
from haute._project_context import (
    ProjectContext,
    ProjectContextMiddleware,
    current_project,
    resolve_project,
)
from haute._project_settings import ProjectSettingsError
from haute._sandbox import contained_path
from haute._sign_in_waits import ends_with_the_server
from haute._temp_folder import haute_temp_root
from haute._workbench_config import read_workbench_config
from haute.errors import ConfigError, NotFoundError, PathOutsideProjectError
from haute.routes._background_jobs import stop_background_jobs
from haute.routes._error_handlers import install_failure_answers
from haute.routes._helpers import (
    _ensure_pipeline_index,
    broadcast,
    connection_owner,
    discover_pipelines,
    invalidate_pipeline_index,
    is_self_write,
    load_pipeline_editor_document,
    pipelines_importing_module,
    pipelines_naming_artifacts,
    watcher_is_paused,
    wire_source_file,
    ws_clients,
    ws_clients_add,
    ws_clients_discard,
    ws_clients_lock,
)
from haute.routes._optimiser_artifacts import (
    _artifact_stale_seconds,
    reap_stale_optimiser_artifacts,
)
from haute.routes._save_pipeline import settle_saves
from haute.routes._training_artifacts import reap_stale_training_artifacts
from haute.routes.assistant import router as assistant_router
from haute.routes.banding import router as banding_router
from haute.routes.cache import router as cache_router
from haute.routes.databricks import router as databricks_router
from haute.routes.explore import router as explore_router
from haute.routes.files import router as files_router
from haute.routes.git import router as git_router
from haute.routes.input_cache import router as input_cache_router
from haute.routes.io_capabilities import router as io_capabilities_router
from haute.routes.json_cache import router as json_cache_router
from haute.routes.mlflow import router as mlflow_router
from haute.routes.modelling import router as modelling_router
from haute.routes.node_data import router as node_data_router
from haute.routes.optimiser import router as optimiser_router
from haute.routes.output_assemble import router as output_assemble_router
from haute.routes.pipeline import router as pipeline_router
from haute.routes.project_files import router as project_files_router
from haute.routes.rating import router as rating_router
from haute.routes.submodel import router as submodel_router
from haute.routes.utility import router as utility_router
from haute.routes.workbench import router as workbench_router
from haute.routes.workbench_price import router as workbench_price_router
from haute.schemas import SessionStatusResponse

# Windows registry often maps .js to text/plain, causing browsers to reject
# the JS bundle.  Patch before StaticFiles or FileResponse uses mimetypes.
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")

STATIC_DIR = Path(__file__).parent / "static"


def static_build_ready(static_dir: Path) -> bool:
    """Return ``True`` iff *static_dir* holds a complete frontend build.

    A bare ``static_dir.exists()`` check is not enough: an empty or
    partial directory (interrupted ``npm run build``, hand-created dir)
    would pass it, then mounting ``assets/`` raises ``RuntimeError`` at
    import and ``index.html`` reads 500 at request time.  Requiring the
    two artefacts every Vite build produces keeps a broken tree on the
    dev-mode/fail-fast path instead.
    """
    return (static_dir / "index.html").is_file() and (static_dir / "assets").is_dir()


logger = get_logger(component="server")

_watcher_task: asyncio.Task | None = None
_artifact_reaper_task: asyncio.Task[None] | None = None
_WATCHER_RESTART_DELAY_SECONDS = 0.1
_WATCHER_FLUSH_MAX_RETRIES = 3
_WATCHER_FLUSH_RETRY_BASE_SECONDS = 0.1
# How long shutdown waits for cancelled jobs. A supervised worker sees its stop reason
# within 0.1 s and is terminated and joined within 2 s, or killed and joined within 2 s
# more; the rest is the job's own cleanup. Inside a host's usual 30 s grace period.
_JOB_SHUTDOWN_TIMEOUT_SECONDS = 10.0
WS_FRAME_PARSE_ERROR = "parse_error"
WS_FRAME_PIPELINE_DOCUMENT_UPDATE = "pipeline_document_update"
WS_FRAME_SYNC_CONNECTION = "sync_connection"
WS_FRAME_WORKBENCH_FORM_CHANGED = "workbench_form_changed"
WS_FRAME_GIT_BRANCH_CHANGED = "git_branch_changed"
PIPELINE_DOCUMENT_SCHEMA_VERSION = 1
# A git action took the pipeline away: the version now open does not have it.
PIPELINE_NOT_IN_VERSION = "This pipeline isn't in the version now open. Switch back to see it."


@dataclass(frozen=True)
class _WsDocumentResyncResult:
    source_file: str
    document: dict[str, Any] | None = None
    document_fingerprint: str | None = None
    error: str | None = None
    unchanged: bool = False


# ---------------------------------------------------------------------------
# Event-bus subscribers — translate domain events into WebSocket frames.
# Wired at import time so bare ``default_bus.publish(...)`` calls in the
# file-watcher reach every current WebSocket client without the watcher
# needing a reference to the broadcaster.  Unsubscribe handles are kept
# on the module so tests can tear them down if needed.
# ---------------------------------------------------------------------------


def _ws_message_frame(wire_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build the WebSocket envelope for an event-bus payload."""
    if "type" in payload:
        raise ValueError("payload uses reserved WebSocket frame key 'type'")
    return {"type": wire_type, **payload}


# The server's event loop for the app's lifetime (set by ``_lifespan``): a publisher
# on a worker thread, such as a git route's background task, has no loop of its own.
_server_loop: asyncio.AbstractEventLoop | None = None


def _broadcast_event_as_ws_message(
    wire_type: str,
    payload: dict[str, Any],
    *,
    exclude: DocumentUpdateExclusion | None = None,
) -> None:
    """Schedule ``broadcast`` of a WebSocket frame derived from *payload*.

    ``broadcast`` is async because ``websocket.send_text`` is; but the
    event bus is synchronous so a subscriber cannot ``await`` directly.
    We schedule the coroutine on the running event loop instead, as for
    the file-watcher, which runs on the server's loop. A publisher on a
    worker thread (a git route's ``git.tree.changed`` background task)
    hands it to the server's loop. A plain-sync call with neither (e.g.
    from a unit test) logs the missed broadcast and returns; the test can
    assert on the event-bus side directly in that case.
    """
    frame = _ws_message_frame(wire_type, payload)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        if _server_loop is not None and not _server_loop.is_closed():
            future = asyncio.run_coroutine_threadsafe(
                broadcast(frame, exclude=exclude), _server_loop
            )
            future.add_done_callback(_log_broadcast_task_result)
            return
        logger.debug(
            "event_bus_broadcast_skipped",
            wire_type=wire_type,
            reason="no_running_loop",
        )
        return
    task = loop.create_task(broadcast(frame, exclude=exclude))
    task.add_done_callback(_log_broadcast_task_result)


def _log_broadcast_task_result(
    task: asyncio.Future[None] | concurrent.futures.Future[None],
) -> None:
    """Log unexpected failures from fire-and-forget broadcast tasks."""
    try:
        exc = task.exception()
    except (asyncio.CancelledError, concurrent.futures.CancelledError):
        return
    if exc is None:
        return
    logger.error(
        "event_bus_broadcast_failed",
        error=str(exc),
        traceback="".join(traceback.format_exception(exc)),
    )


def _discovered_pipeline_paths() -> dict[str, Path]:
    """Return discovered Python pipelines keyed by resolved absolute path."""
    paths: dict[str, Path] = {}
    for path in discover_pipelines():
        if path.suffix != ".py" or path.name.startswith("__"):
            continue
        paths[str(path.resolve())] = path
    return paths


def _known_pipeline_paths() -> dict[str, Path]:
    """Return pipelines already known to the server before the latest edit."""
    try:
        index = _ensure_pipeline_index()
    except (OSError, ConfigError) as exc:
        # An index rebuilt after the edit sees what the edit left: haute.toml naming
        # a pipeline that is gone refuses it. The last broadcasts still know theirs.
        logger.warning("pipeline_index_unavailable", error=str(exc))
        index = {}
    paths = {str(path.resolve()): path for path in index.values()}
    paths.update({key: Path(key) for key in _last_broadcast_fp})
    return paths


def _resolve_client_source_file(source_file: Any) -> Path | None:
    """Resolve a client-provided source_file relative to the current project."""
    if not isinstance(source_file, str):
        return None
    raw = source_file.strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = current_project().root / path
    return path.resolve()


async def _send_ws_json(websocket: WebSocket, frame: dict[str, Any]) -> None:
    await websocket.send_text(json.dumps(frame))


async def _send_ws_parse_error(
    websocket: WebSocket,
    *,
    error: str,
    source_file: str,
) -> None:
    await _send_ws_json(
        websocket,
        _ws_message_frame(
            WS_FRAME_PARSE_ERROR,
            {
                "error": error,
                "source_file": source_file,
            },
        ),
    )


def _client_fingerprint(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    fingerprint = value.strip()
    return fingerprint or None


def _prepare_ws_document_resync(
    source_path: Path, client_document_fingerprint: str | None
) -> _WsDocumentResyncResult:
    """Discover and recover one v1 editor document off the event loop."""
    discovered = _discovered_pipeline_paths()
    pipeline_path = discovered.get(str(source_path))
    if pipeline_path is None:
        return _WsDocumentResyncResult(
            error="Resync source is not a discovered pipeline",
            source_file=wire_source_file(source_path),
        )
    source_file = wire_source_file(pipeline_path)
    try:
        document_payload = load_pipeline_editor_document(
            pipeline_path, project_root=current_project().root
        ).model_dump(mode="json", by_alias=True)
        document_fingerprint = pipeline_document_fingerprint(document_payload)
        if client_document_fingerprint == document_fingerprint:
            return _WsDocumentResyncResult(source_file=source_file, unchanged=True)
    except Exception as exc:
        return _WsDocumentResyncResult(
            error=answer_failure(exc, operation="pipeline_document_load").message,
            source_file=source_file,
        )
    return _WsDocumentResyncResult(
        source_file=source_file,
        document=document_payload,
        document_fingerprint=document_fingerprint,
    )


async def _handle_ws_sync_message(websocket: WebSocket, message_text: str) -> None:
    """Handle optional client commands sent over ``/ws/sync``.

    Plain keep-alive strings remain valid and are ignored.  A JSON resync
    request reparses exactly one discovered pipeline and sends the graph only
    to the requesting websocket.
    """
    try:
        message = json.loads(message_text)
    except json.JSONDecodeError:
        return
    if not isinstance(message, dict) or message.get("type") != "resync":
        return

    source_path = _resolve_client_source_file(message.get("source_file"))
    if source_path is None:
        await _send_ws_parse_error(
            websocket,
            error="Resync request requires a source_file",
            source_file="",
        )
        return

    # There is exactly one sync protocol: the versioned editor document.
    # A resync without the current schema version is a defective client,
    # not a legacy one to accommodate.
    if message.get("document_schema_version") != PIPELINE_DOCUMENT_SCHEMA_VERSION:
        await _send_ws_parse_error(
            websocket,
            error="Unsupported pipeline document schema version",
            source_file=wire_source_file(source_path),
        )
        return
    document_result = await run_in_threadpool(
        _prepare_ws_document_resync,
        source_path,
        _client_fingerprint(message.get("document_fingerprint")),
    )
    if document_result.unchanged:
        return
    if document_result.error is not None:
        await _send_ws_parse_error(
            websocket,
            error=document_result.error,
            source_file=document_result.source_file,
        )
        return
    await _send_ws_json(
        websocket,
        _ws_message_frame(
            WS_FRAME_PIPELINE_DOCUMENT_UPDATE,
            {
                "schema_version": PIPELINE_DOCUMENT_SCHEMA_VERSION,
                "document": document_result.document,
                "document_fingerprint": document_result.document_fingerprint,
                "source_file": document_result.source_file,
            },
        ),
    )


# Keep strong refs to the handlers so the bus cannot collect them, and
# retain the unsubscribe callables on the module for lifespan teardown
# / test isolation.
def _ws_parse_error_subscriber(payload: dict[str, Any]) -> None:
    """Forward ``parse.error`` bus events to every connected WebSocket."""
    _broadcast_event_as_ws_message(WS_FRAME_PARSE_ERROR, payload)


def _ws_pipeline_document_update_subscriber(payload: dict[str, Any]) -> None:
    """Forward ``pipeline.document.update`` events to WebSocket clients.

    A save's update names the saving tab's socket (``exclude_connection``): that one
    socket is left out, and the frame never carries the key.
    """
    frame = {key: value for key, value in payload.items() if key != "exclude_connection"}
    _broadcast_event_as_ws_message(
        WS_FRAME_PIPELINE_DOCUMENT_UPDATE,
        {**frame, "schema_version": PIPELINE_DOCUMENT_SCHEMA_VERSION},
        exclude=payload.get("exclude_connection"),
    )


def _ws_workbench_form_changed_subscriber(payload: dict[str, Any]) -> None:
    """Forward ``workbench.form.changed`` events to WebSocket clients."""
    _broadcast_event_as_ws_message(WS_FRAME_WORKBENCH_FORM_CHANGED, payload)


def _ws_git_branch_changed_subscriber(payload: dict[str, Any]) -> None:
    """Forward ``git.branch.changed`` events to WebSocket clients."""
    _broadcast_event_as_ws_message(WS_FRAME_GIT_BRANCH_CHANGED, payload)


_unsubscribe_git_branch_changed = default_bus.subscribe(
    "git.branch.changed", _ws_git_branch_changed_subscriber
)
_unsubscribe_parse_error = default_bus.subscribe("parse.error", _ws_parse_error_subscriber)
_unsubscribe_workbench_form_changed = default_bus.subscribe(
    "workbench.form.changed", _ws_workbench_form_changed_subscriber
)
_unsubscribe_pipeline_document_update = default_bus.subscribe(
    "pipeline.document.update", _ws_pipeline_document_update_subscriber
)


async def _reap_stale_job_artifacts_in_background(stale_after_seconds: int) -> None:
    """Reap optimiser and training artifacts off the event loop and surface failures."""
    try:
        await asyncio.to_thread(reap_stale_optimiser_artifacts, stale_after_seconds)
        await asyncio.to_thread(reap_stale_training_artifacts, stale_after_seconds)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.error(
            "job_artifact_reaper_failed",
            error=str(exc),
            exc_info=True,
        )
        raise


def _settle_saves() -> None:
    """Settle the saves a server stopped in, before any request or Commit meets them.

    A failure here must not stop the server: the next save of the pipeline settles its
    record again, and a save that never committed is reported on its document meanwhile.
    """
    try:
        settle_saves(current_project().root)
    except Exception as exc:
        logger.error("save_records_unsettled_at_startup", error=str(exc), exc_info=True)


def _remove_leftover_staging() -> None:
    """Remove the atomic writer's staging files under the project's ``.haute`` folder whose
    writer is gone: a settings write, an undelete or a branch-away killed at its rename
    leaves one, which nothing else would remove. A stage's name says whose it is, and it is
    removed only once that writer's lock can be taken (``remove_dead_writers_stages``), so
    another live server's stage is never touched, however long its write takes. A ``.haute``
    reached through a link or junction, or outside the project, is not searched. One that
    cannot be removed is logged, and tried again at the next start."""
    root = current_project().root
    _folder, problem = ordinary_path_problem(root, ".haute", private=True)
    if problem is not None:
        logger.warning("leftover_staging_not_searched", folder=".haute", problem=problem)
        return
    for path, exc in remove_dead_writers_stages(staging_files_under(root / ".haute")):
        logger.warning("leftover_staging_not_removed", file=str(path), error=str(exc))


def _follow_pipeline_settings_chunk_rows() -> None:
    """Apply the settings' chunk rows now and follow the file's changes.

    An invalid settings file must not stop the server: every admission reads
    the file and refuses with its message, which is how the person sees what
    to fix, and the next read after the fix applies its chunk rows.
    """
    try:
        follow_chunk_rows(current_project().root)
    except PipelineSettingsError as exc:
        logger.error("pipeline_settings_invalid_at_startup", error=str(exc))


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    from haute.deploy._config import _load_env

    configure_logging()
    # Haute's temporary folder must be the user's own before anything is put in it: a
    # folder another user made first stops the server here.
    haute_temp_root()
    configure_process_high_qos()
    _load_env(current_project().root)
    configure_execution_telemetry()
    recover_json_runtime_storage()
    stale_after_seconds = _artifact_stale_seconds()

    # Prime the pipeline-name → path index so the first HTTP request doesn't
    # synchronously pay for discovery + parse of every pipeline in the
    # project.  Startup is the *only* place besides the file-watcher
    # callback that is allowed to (re)build this index — see
    # ``haute.routes._helpers`` for the full contract.
    _ensure_pipeline_index()
    _settle_saves()
    _remove_leftover_staging()
    global _watcher_task, _artifact_reaper_task, _server_loop
    _watcher_task = None
    _artifact_reaper_task = None
    _server_loop = asyncio.get_running_loop()
    # The editor's streaming chunk size is process configuration: fix it from the
    # pipeline settings before any worker is spawned so every child inherits it,
    # and follow the settings file from here on.
    _follow_pipeline_settings_chunk_rows()
    try:
        open_dedicated_workers()
        start_interactive_worker_pool()
        _watcher_task = asyncio.create_task(_watcher_forever())
        _artifact_reaper_task = asyncio.create_task(
            _reap_stale_job_artifacts_in_background(stale_after_seconds)
        )
        with ends_with_the_server():
            yield
    finally:
        try:
            try:
                if _watcher_task:
                    _watcher_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await _watcher_task
            finally:
                _watcher_task = None
                if _artifact_reaper_task:
                    reaper_task = _artifact_reaper_task
                    _artifact_reaper_task = None
                    await reaper_task
        finally:
            try:
                try:
                    await _stop_background_jobs()
                finally:
                    shutdown_dedicated_workers()
            finally:
                try:
                    shutdown_interactive_worker_pool()
                finally:
                    stop_following_chunk_rows()
                    _server_loop = None


async def _stop_background_jobs() -> None:
    """Cancel every job and wait for each to stop, so no job's worker outlives the server.

    A one-shot or protocol worker is a non-daemon child that the interpreter's exit
    would otherwise join for as long as its job runs.
    """
    still_running = await asyncio.to_thread(
        stop_background_jobs, timeout_seconds=_JOB_SHUTDOWN_TIMEOUT_SECONDS
    )
    if still_running:
        logger.warning(
            "background_jobs_outlived_shutdown",
            threads=list(still_running),
            timeout_s=_JOB_SHUTDOWN_TIMEOUT_SECONDS,
        )


_TRUSTED_LOCAL_HOSTS = ["localhost", "127.0.0.1", "::1"]


def _trusted_hosts() -> list[str]:
    raw_hosts = os.environ.get(TRUSTED_HOSTS_ENV, "")
    configured = [host.strip() for host in raw_hosts.split(",") if host.strip()]
    return configured or list(_TRUSTED_LOCAL_HOSTS)


# ---------------------------------------------------------------------------
# Include route modules
# ---------------------------------------------------------------------------


async def get_session_status() -> SessionStatusResponse:
    """Protected no-op endpoint used by the frontend to verify its session token."""
    return SessionStatusResponse()


async def bootstrap_session(response: Response) -> SessionStatusResponse:
    """Establish the browser-only session cookie after Origin validation."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    if local_session_auth_disabled():
        response.delete_cookie(SESSION_TOKEN_COOKIE, path="/")
    else:
        response.set_cookie(
            SESSION_TOKEN_COOKIE,
            local_session_token(),
            httponly=True,
            samesite="strict",
            secure=False,
            path="/",
        )
    return SessionStatusResponse()


# ---------------------------------------------------------------------------
# API / WebSocket 404 guard — must be registered BEFORE serve_spa
# ---------------------------------------------------------------------------
# Starlette matches routes in registration order.  The SPA catch-all
# ``serve_spa`` (inside ``if static_build_ready(STATIC_DIR)``) returns index.html for
# every unmatched GET, including /api/* and /ws/* paths.  When those paths
# don't exist, the browser receives ``200 text/html <!doctype html>`` and
# ``res.json()`` throws ``Unexpected token '<'``.  Registering these guards
# here — before the STATIC_DIR block — ensures unmatched API and WS GET
# requests always return a clean JSON 404 regardless of whether a frontend
# build is present.
#
# These are plain Starlette ``Route``s, NOT typed FastAPI ``APIRoute``s: they
# only ever 404, so they carry no Pydantic response model by design and are
# therefore intentionally outside the typed-API response-model contract (see
# tests/test_infrastructure_contracts.py). Real API endpoints are registered
# via the routers above and still match first.


async def _api_ws_not_found(request: Request) -> JSONResponse:
    """Refuse any unmatched /api/* or /ws/* GET request with a JSON 404."""
    raise NotFoundError(f"No such route: {request.url.path}")


# ---------------------------------------------------------------------------
# WebSocket endpoint for live code ↔ GUI sync
# ---------------------------------------------------------------------------


async def ws_sync(websocket: WebSocket) -> None:
    """WebSocket endpoint for live code ↔ GUI sync."""
    try:
        rejection_reason = websocket_rejection_reason(
            websocket.headers,
            scope_scheme=str(websocket.scope.get("scheme", "ws")),
        )
    except AttributeError:
        rejection_reason = "Missing WebSocket request metadata"
    if rejection_reason is not None:
        await websocket.close(code=1008, reason=rejection_reason)
        return

    await websocket.accept()
    # The socket learns its connection id before it can receive any broadcast; a save
    # naming it leaves this socket out of its own document's broadcast.
    connection_id = secrets.token_urlsafe(16)
    await _send_ws_json(
        websocket,
        _ws_message_frame(WS_FRAME_SYNC_CONNECTION, {"connection_id": connection_id}),
    )
    ws_clients_add(websocket, connection_id=connection_id, owner=connection_owner(websocket.scope))
    with ws_clients_lock:
        total = len(ws_clients)
    logger.info("ws_connected", total_clients=total)
    try:
        while True:
            message_text = await websocket.receive_text()
            await _handle_ws_sync_message(websocket, message_text)
    except WebSocketDisconnect:
        pass
    finally:
        ws_clients_discard(websocket)
        with ws_clients_lock:
            remaining = len(ws_clients)
        logger.info("ws_disconnected", remaining_clients=remaining)


# ---------------------------------------------------------------------------
# File watcher - live sync from .py edits to GUI
# ---------------------------------------------------------------------------


_DEBOUNCE_SECONDS = 0.3
# Track last-broadcast file fingerprints per pipeline file to skip redundant direct-file broadcasts.
_last_broadcast_fp: dict[str, str] = {}


async def _watcher_forever() -> None:
    """Keep the live-sync watchers alive across unexpected watcher crashes: the project's
    files and the git directory's HEAD."""
    while True:
        try:
            # One group: a crash of either ends both before the restart starts them again.
            async with asyncio.TaskGroup() as watchers:
                watchers.create_task(_file_watcher())
                watchers.create_task(_branch_watcher())
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(
                "file_watcher_crashed",
                error=str(exc),
                traceback=traceback.format_exc(),
                restart_delay_s=_WATCHER_RESTART_DELAY_SECONDS,
            )
            await asyncio.sleep(_WATCHER_RESTART_DELAY_SECONDS)


def _workbench_form_file(project_root: Path) -> tuple[str, Path] | None:
    """The workbench's form folder as the status names it, with its resolved path, while
    the workbench is enabled: None while it is not, or while ``haute.toml`` cannot be read,
    which the workbench's own routes report."""
    try:
        config = read_workbench_config(project_root)
    except ConfigError:
        # The workbench's table refused, or the settings parse refused the whole file.
        return None
    return (config.form, config.form_folder.resolve()) if config.enabled else None


# A bus event as live sync publishes it: its topic and its payload.
_BusEvent = tuple[str, dict[str, Any]]


def _pipeline_document_event(path: Path, *, skip_unchanged: bool) -> _BusEvent | None:
    """*path*'s editor document as live sync's event, or its load failure.

    With *skip_unchanged*, a file byte-identical to the one last broadcast gives None.
    Raw bytes are hashed so ANY edit counts: the parser normalises code
    (strips whitespace, docstrings, return statements), which hides real edits
    from a graph-only fingerprint, and checking before the parse skips the
    expensive AST walk. Safe in a worker thread: it publishes nothing."""
    fp_key = str(path.resolve())
    try:
        fp = hashlib.sha256(path.read_bytes()).hexdigest()
        if skip_unchanged and _last_broadcast_fp.get(fp_key) == fp:
            logger.info("graph_unchanged", file=path.name)
            return None
        # The recovery document is the only live-sync payload.  It deliberately
        # remains available in degraded and source-only states, so an authored
        # error still reaches clients as an honest document rather than a parse
        # error.
        document = load_pipeline_editor_document(path, project_root=current_project().root)
        document_payload = document.model_dump(mode="json", by_alias=True)
        document_fingerprint = pipeline_document_fingerprint(document_payload)
        _last_broadcast_fp[fp_key] = fp
        logger.info(
            "document_loaded_for_broadcast",
            file=path.name,
            load_status=document.load_status,
            nodes=len(document.nodes),
        )
        return (
            "pipeline.document.update",
            {
                "document": document_payload,
                "document_fingerprint": document_fingerprint,
                "source_file": wire_source_file(path),
            },
        )
    except Exception as e:  # one unreadable pipeline must not silence the rest
        # Only a document-load or serialization defect lands here; authored
        # errors were already representable above.  Send its answer's words, never
        # the raw exception.
        _last_broadcast_fp.pop(fp_key, None)
        return (
            "parse.error",
            {
                "error": answer_failure(e, operation="pipeline_document_load").message,
                "source_file": wire_source_file(path),
            },
        )


def _publish_bus_events(events: list[_BusEvent]) -> None:
    for topic, payload in events:
        default_bus.publish(topic, payload)
    if events:
        with ws_clients_lock:
            client_count = len(ws_clients)
        logger.info("live_sync_published", events=len(events), clients=client_count)


def _publish_pipeline_document(path: Path, *, skip_unchanged: bool) -> None:
    """Publish *path*'s editor document as live sync's frame, or its load failure."""
    event = _pipeline_document_event(path, skip_unchanged=skip_unchanged)
    if event is not None:
        _publish_bus_events([event])


def _broadcast_tree_change(payload: dict[str, Any]) -> None:
    """Announce what is on disk after a git action that rewrote the files.

    The action ran with the watcher paused, so no watcher batch saw its changes:
    the name→path index is invalidated, then every discovered pipeline's document
    and the form's change are published, as the watcher does for an edit. A
    client already showing a document drops its frame; a dirty one gets the
    banner. A pipeline known before the action and gone after it is announced as
    a load failure, so a client showing it stops treating it as on disk, where a
    save would bring it back. The route sends the pipelines on disk before the
    action (``pipelines_before``); the server's own index and broadcasts add any
    it knew, since a save can have cleared those."""
    known = _known_pipeline_paths()
    before = payload.get("pipelines_before")
    if isinstance(before, list):
        known.update({key: Path(key) for key in before if isinstance(key, str)})
    invalidate_pipeline_index()
    try:
        discovered = _discovered_pipeline_paths()
    except (OSError, ConfigError) as exc:
        # haute.toml names a pipeline this version lacks, or cannot be read: none of
        # the known pipelines is on disk to open.
        logger.warning("git_tree_change_discovery_failed", error=str(exc))
        discovered = {}
    for pipeline_path in discovered.values():
        _publish_pipeline_document(pipeline_path, skip_unchanged=False)
    for key, pipeline_path in known.items():
        if key not in discovered:
            _last_broadcast_fp.pop(key, None)
            default_bus.publish(
                "parse.error",
                {"error": PIPELINE_NOT_IN_VERSION, "source_file": wire_source_file(pipeline_path)},
            )
    form_file = _workbench_form_file(current_project().root)
    if form_file is not None:
        default_bus.publish("workbench.form.changed", {"form": form_file[0]})
    # The route ran with the watcher paused, so the branch watcher said nothing of it.
    _tell_branch_change()


_unsubscribe_git_tree_changed = default_bus.subscribe("git.tree.changed", _broadcast_tree_change)

# The checkout and the recorded working branch as the open tabs were last told of them;
# None until the branch watcher reads them at startup.
_branch_told: tuple[str, str | None] | None = None
_branch_told_lock = threading.Lock()


def _branch_now(root: Path) -> tuple[str, str | None]:
    """The project's checkout, its branch or a detached HEAD's commit ("" outside a
    repository), and the working branch the clone records."""
    from haute._git_core import _is_git_repo, _rev_parse, _run_git_ok
    from haute._git_state import read_working_branch

    if not _is_git_repo(root):
        return "", None
    attached, branch = _run_git_ok("symbolic-ref", "-q", "HEAD", cwd=root)
    checkout = branch if attached else (_rev_parse("HEAD", cwd=root) or "")
    return checkout, read_working_branch(root)


def _tell_branch_change() -> None:
    """Tell every open tab when the project's checkout, or the working branch it records,
    differs from what they were last told, whoever moved it: a git route, another tab, or
    a terminal (``git.branch.changed``). Each tab reads its readiness again, as after its
    own git actions, so its toolbar and branch dialog follow without a reload. The first
    reading is the baseline, not a change."""
    from haute._git_core import GitError

    global _branch_told
    try:
        now = _branch_now(current_project().root)
    except (GitError, OSError) as exc:
        # A repository git refuses (its cause in readiness) or one going away: the next
        # reading tells what changed.
        logger.debug("git_branch_unreadable", error=str(exc))
        return
    with _branch_told_lock:
        before, _branch_told = _branch_told, now
    if before is not None and before != now:
        default_bus.publish("git.branch.changed", {"checkout": now[0], "working_branch": now[1]})


def _git_dir(root: Path) -> Path | None:
    """The project's git directory (a linked worktree's own), or None outside a repository."""
    from haute._git_core import GitError, _run_git_ok

    try:
        found, git_dir = _run_git_ok("rev-parse", "--absolute-git-dir", cwd=root)
    except GitError:
        return None
    return Path(git_dir) if found and git_dir else None


async def _branch_watcher() -> None:
    """Watch the git directory's HEAD, which every checkout rewrites, a terminal's included,
    and tell the open tabs when the branch changed (:func:`_tell_branch_change`). A checkout
    in a terminal can change no file the file watcher sees (``git switch -c``), and that
    watcher skips ``.git``. A change while a git route holds the watcher pause is told by
    the route once it has answered."""
    try:
        from watchfiles import awatch
    except ImportError:
        return
    git_dir = await asyncio.to_thread(_git_dir, current_project().root)
    if git_dir is None:
        return
    await asyncio.to_thread(_tell_branch_change)
    async for _changes in awatch(
        git_dir, recursive=False, watch_filter=lambda _change, path: Path(path).name == "HEAD"
    ):
        if watcher_is_paused():
            continue
        await asyncio.to_thread(_tell_branch_change)


def _watched_pipeline_dir(root: Path) -> Path:
    """The pipeline folder the watcher routes changes by: the project's, read now, or the root
    while the settings parse refuses ``haute.toml``. The editor's load shows that refusal as
    the document's issue; the root, which is watched recursively, holds whatever pipeline
    folder the file is fixed to name."""
    try:
        return current_project().pipeline_dir
    except ProjectSettingsError as exc:
        logger.warning("file_watcher_settings_refused", error=exc.message)
        return root


# Haute's own folders: their files are caches and staging, never what live sync reads.
_HAUTE_OWN_DIRS = (".haute_cache", ".haute")


class _LiveSyncFilter:
    """The watcher's filter: only what live sync reads reaches a batch.

    A ``.py`` or ``.json`` file (pipelines, modules, ``config/*.json``, ``.haute.json``
    sidecars), ``haute.toml``, and any file in the workbench's form folder; never a path
    under Haute's own folders or the library's default ignored ones (``.git``, ``.venv``,
    ``__pycache__``...). A cache write of thousands of part files, an output written as
    CSV or Parquet and a data folder's files start no batch. The form folder is read at
    the watcher's start and after each batch, as the batch's routing reads it."""

    def __init__(self, form_folder: Path | None) -> None:
        from watchfiles import DefaultFilter

        self._default = DefaultFilter(ignore_dirs=(*DefaultFilter.ignore_dirs, *_HAUTE_OWN_DIRS))
        self.form_folder = form_folder

    def __call__(self, change: Any, path: str) -> bool:
        if not self._default(change, path):
            return False
        p = Path(path)
        if p.suffix in (".py", ".json") or p.name == "haute.toml":
            return True
        # not contained_path: routes the change by its folder
        return self.form_folder is not None and p.is_relative_to(self.form_folder)


def _watcher_batch_events(changes: set[tuple[Any, str]], root: Path) -> list[_BusEvent]:
    """Route one watcher batch and load its documents: the bus events it publishes, in
    order. Runs in a worker thread; the event loop publishes what it returns."""
    from watchfiles import Change

    changed_files: dict[str, tuple[Path, bool]] = {}
    direct_py_changes: list[Path] = []
    direct_index_changed = False
    module_importers: list[Path] = []
    config_changed = False
    recovery_artifact_changes: list[Path] = []
    self_write_keys: set[str] = set()
    events: list[_BusEvent] = []
    form_file = _workbench_form_file(root)
    # Read for each batch, as the form's folder is: an edit to haute.toml, a repair
    # of one the settings parse refused included, moves the folders a change is
    # routed by.
    pipe_dir = _watched_pipeline_dir(root)
    config_dir = pipe_dir / "config"
    form_changed = False
    for change_type, changed_path in changes:
        p = Path(changed_path)
        key = str(p.resolve())
        # not contained_path: routes the change by its folder
        if form_file is not None and Path(key).is_relative_to(form_file[1]):
            # Every change to the form's files is announced, the server's own saves
            # included: another window learns of a save, and the view that made it
            # finds its own revision.
            is_self_write(p, consume=True)
            if change_type in (Change.modified, Change.added, Change.deleted):
                form_changed = True
            continue
        if key in self_write_keys or is_self_write(p, consume=True):
            self_write_keys.add(key)
            # The server's own write changed the bytes the last
            # broadcast described; forget that fingerprint so an
            # external restore of previously broadcast content is
            # broadcast again instead of being deduplicated.
            _last_broadcast_fp.pop(key, None)
            logger.debug("file_watcher_skipped_self_write", file=str(p))
            continue
        if change_type not in (Change.modified, Change.added, Change.deleted):
            continue
        # Recovery sidecars are dependencies of their owning document,
        # not global configuration changes.  This must precede the
        # config-directory branch because a parent pipeline may live
        # inside ``config/`` in a user project.
        if p.name.endswith(".haute.json"):
            recovery_artifact_changes.append(p)
            continue
        # JSON config files in config/ directory
        # not contained_path: routes the change by its folder
        if p.suffix == ".json" and config_dir.is_dir() and p.is_relative_to(config_dir):
            config_changed = True
            continue
        if p.suffix != ".py" or p.name.startswith("__"):
            continue
        # Skip utility/ directory — utility scripts don't affect graph structure
        utility_dir = pipe_dir / "utility"
        # not contained_path: routes the change by its folder
        if utility_dir.is_dir() and p.is_relative_to(utility_dir):
            continue
        # A submodel module a pipeline imports, found where that pipeline's own
        # ``modules/`` folder is, however deep the configured pipeline sits.
        importers = pipelines_importing_module(p)
        if importers:
            module_importers.extend(importers)
        else:
            # Deletions must invalidate the name→path index but must not
            # be reparsed. A rename is normally a deleted+added pair:
            # the added path below is the only one broadcast.
            direct_index_changed = True
            if change_type != Change.deleted:
                direct_py_changes.append(p)

    if form_file is not None and form_changed:
        events.append(("workbench.form.changed", {"form": form_file[0]}))

    known_pipelines: dict[str, Path] = {}
    if direct_py_changes:
        known_pipelines = _known_pipeline_paths()
    if direct_index_changed:
        # Direct pipeline-source additions, modifications, deletions,
        # and renames can change index membership or dependencies.
        invalidate_pipeline_index()

    discovered_pipelines: dict[str, Path] | None = None

    def _discovered() -> dict[str, Path]:
        nonlocal discovered_pipelines
        if discovered_pipelines is None:
            discovered_pipelines = _discovered_pipeline_paths()
        return discovered_pipelines

    for p in direct_py_changes:
        resolved_key = str(p.resolve())
        pipeline_path = _discovered().get(resolved_key) or known_pipelines.get(resolved_key)
        if pipeline_path is None:
            logger.debug("file_watcher_skipped_non_pipeline_python", file=str(p))
            continue
        changed_files[str(pipeline_path.resolve())] = (pipeline_path, False)

    # For changed modules, only re-parse pipelines that import them
    for pipeline_path in module_importers:
        key = str(pipeline_path.resolve())
        changed_files[key] = (pipeline_path, True)

    # If config JSON changed, re-parse all discovered pipelines
    if config_changed:
        for pipeline_path in _discovered().values():
            key = str(pipeline_path.resolve())
            changed_files[key] = (pipeline_path, True)

    # A sidecar (including a registered child sidecar) affects only
    # documents whose recovery manifest names that exact raw artifact.
    # Do not turn this into a global config invalidation.
    if recovery_artifact_changes:
        for pipeline_path in pipelines_naming_artifacts(
            recovery_artifact_changes,
            _discovered().values(),
            project_root=current_project().root,
        ):
            key = str(pipeline_path.resolve())
            changed_files[key] = (pipeline_path, True)

    # Deduplicate and parse
    for p, dependency_triggered in changed_files.values():
        logger.info("file_changed", file=p.name)
        event = _pipeline_document_event(p, skip_unchanged=not dependency_triggered)
        if event is not None:
            events.append(event)
    return events


async def _taken_batch(work: asyncio.Future[list[_BusEvent]]) -> list[_BusEvent]:
    """The events of a batch whose thread is running, waited for however often the
    waiting task is cancelled meanwhile: the thread cannot be stopped, and its batch is
    taken."""
    while True:
        try:
            return await asyncio.shield(work)
        except asyncio.CancelledError:
            if work.done():
                return work.result()


async def _file_watcher() -> None:
    """Watch pipeline directories for .py changes and broadcast to GUI.

    A change to the workbench's form file is announced once a batch
    (``workbench.form.changed``), the form's own saves included: the view that saved finds
    its own revision and reads nothing more, and every other view reads the file again.

    Uses a 300ms debounce window to batch rapid edits (e.g. IDE auto-save)
    into a single parse + broadcast cycle. A batch is routed, and its documents
    loaded, in a worker thread (:func:`_watcher_batch_events`), one batch at a
    time; the event loop publishes its events.
    """
    try:
        from watchfiles import Change, awatch
    except ImportError:
        logger.warning("watchfiles_missing", msg="live sync disabled")
        return

    root = current_project().root
    pipe_dir = _watched_pipeline_dir(root)
    watch_dirs = [root]
    if pipe_dir != root:
        watch_dirs.append(pipe_dir)
    config_dir = pipe_dir / "config"
    if config_dir.is_dir():
        watch_dirs.append(config_dir)
    form_file = await asyncio.to_thread(_workbench_form_file, root)
    watch_filter = _LiveSyncFilter(None if form_file is None else form_file[1])

    logger.info("file_watcher_started", watch_dirs=[str(d) for d in watch_dirs])

    pending_changes: set[tuple[Change, str]] = set()
    debounce_task: asyncio.Task[None] | None = None
    flushes: set[asyncio.Task[None]] = set()
    completed_normally = False
    # One batch at a time: a newer batch's thread never races an older one's.
    flush_lock = asyncio.Lock()

    class _FlushBatchError(Exception):
        """One watcher batch failed before it could be processed."""

        def __init__(
            self,
            cause: Exception,
            changes: set[tuple[Change, str]],
        ) -> None:
            super().__init__(str(cause))
            self.cause = cause
            self.changes = changes

    def _batch_events(batch: set[tuple[Change, str]]) -> list[_BusEvent]:
        events = _watcher_batch_events(batch, root)
        form = _workbench_form_file(root)
        watch_filter.form_folder = None if form is None else form[1]
        return events

    async def _flush_once(
        changes: set[tuple[Change, str]] | None = None,
        *,
        requeue_on_error: bool = True,
    ) -> None:
        """Route, load and publish one pending watcher batch."""
        to_process = set(pending_changes) if changes is None else set(changes)
        if changes is None:
            pending_changes.clear()
        taken = False
        try:
            # S30: drop everything that arrived while a haute-initiated git op
            # holds the watcher pause. A move/checkout replaces the tree
            # wholesale, so those events are not user edits and must not be
            # broadcast. The pause includes a watchdog (force-resume on overrun)
            # and a post-op settle window, so this can never wedge live-sync.
            if watcher_is_paused():
                logger.debug("file_watcher_skipped_paused", dropped=len(to_process))
                return
            work = asyncio.ensure_future(asyncio.to_thread(_batch_events, to_process))
            try:
                events = await asyncio.shield(work)
            except asyncio.CancelledError:
                # A newer event restarted the debounce, or the watcher is stopping, while
                # the thread ran. The thread has taken the batch (consumed its self-write
                # markers, recorded its fingerprints), so it is waited for through every
                # further cancellation, its events are published, and it is not requeued.
                taken = True
                _publish_bus_events(await _taken_batch(work))
                raise
            _publish_bus_events(events)
        except asyncio.CancelledError:
            if requeue_on_error and not taken:
                pending_changes.update(to_process)
            raise
        except Exception as exc:
            if requeue_on_error:
                pending_changes.update(to_process)
            raise _FlushBatchError(exc, to_process) from exc

    async def _flush() -> None:
        """Debounce, then retry one batch with a bounded exponential backoff."""
        await asyncio.sleep(_DEBOUNCE_SECONDS)
        async with flush_lock:
            await _flush_with_retries()

    async def _flush_with_retries() -> None:
        for attempt in range(_WATCHER_FLUSH_MAX_RETRIES + 1):
            try:
                await _flush_once()
                return
            except asyncio.CancelledError:
                raise
            except _FlushBatchError as exc:
                logger.error(
                    "file_watcher_flush_failed",
                    error=str(exc.cause),
                    traceback=traceback.format_exc(),
                    requeued_changes=len(exc.changes),
                    attempt=attempt + 1,
                )
                if attempt >= _WATCHER_FLUSH_MAX_RETRIES:
                    # Do not retain a poisoned batch forever. Isolate it once
                    # so healthy siblings still reach the canvas, then log and
                    # drop only the changes that remain broken. A later event
                    # for a dropped path is a fresh attempt.
                    pending_changes.difference_update(exc.changes)
                    ordered_changes = sorted(
                        exc.changes,
                        key=lambda item: (str(item[1]), str(item[0])),
                    )
                    recovered_changes = 0
                    quarantined_changes = 0
                    for index, change in enumerate(ordered_changes):
                        try:
                            await _flush_once({change}, requeue_on_error=False)
                        except asyncio.CancelledError:
                            pending_changes.update(ordered_changes[index:])
                            raise
                        except _FlushBatchError as isolated_exc:
                            quarantined_changes += 1
                            change_type, changed_path = change
                            logger.error(
                                "file_watcher_change_quarantined",
                                file=changed_path,
                                change_type=getattr(change_type, "name", str(change_type)),
                                error=str(isolated_exc.cause),
                                traceback=traceback.format_exc(),
                            )
                        else:
                            recovered_changes += 1
                    logger.error(
                        "file_watcher_flush_abandoned",
                        attempts=attempt + 1,
                        batch_changes=len(exc.changes),
                        recovered_changes=recovered_changes,
                        quarantined_changes=quarantined_changes,
                    )
                    return
                retry_delay = _WATCHER_FLUSH_RETRY_BASE_SECONDS * (2**attempt)
                logger.warning(
                    "file_watcher_flush_retry_scheduled",
                    retry=attempt + 1,
                    max_retries=_WATCHER_FLUSH_MAX_RETRIES,
                    retry_delay_s=retry_delay,
                )
                await asyncio.sleep(retry_delay)

    try:
        async for changes in awatch(*watch_dirs, recursive=True, watch_filter=watch_filter):
            # Accumulate changes and (re)start the debounce timer
            pending_changes.update(changes)
            if debounce_task and not debounce_task.done():
                debounce_task.cancel()
            debounce_task = asyncio.create_task(_flush())
            # A cancelled flush whose thread has taken its batch still runs until it has
            # published, so every flush is kept until done, not only the newest.
            flushes.add(debounce_task)
            debounce_task.add_done_callback(flushes.discard)
        completed_normally = True
    finally:
        # Nothing of this watcher outlives it: a restarted watcher has its own lock, so a
        # flush left running could overlap the next one's batch.
        if not completed_normally:
            for flush in flushes:
                flush.cancel()
        for outcome in await asyncio.gather(*flushes, return_exceptions=True):
            if isinstance(outcome, Exception):
                logger.error("file_watcher_flush_failed_at_exit", error=str(outcome))


# ---------------------------------------------------------------------------
# Static file serving (built React frontend)
# ---------------------------------------------------------------------------


def _spa_static_file(static_dir: Path, full_path: str) -> Path | None:
    """The built SPA's file at *full_path*, or ``None`` when it names none.

    A path that leaves *static_dir* (through ``..``, as an absolute path or through a
    link) names none, so the route serves the index page for it.
    """
    try:
        file_path = contained_path(static_dir, full_path)
    except PathOutsideProjectError:
        return None
    return file_path if file_path.is_file() else None


def _serve_index_html(static_dir: Path = STATIC_DIR) -> HTMLResponse:
    """Serve the SPA shell without placing session credentials in browser-readable data."""
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(
        html,
        media_type="text/html",
        headers={
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "Referrer-Policy": "no-referrer",
        },
    )


async def serve_spa(full_path: str) -> Response:
    """Serve the React SPA - all non-API routes return index.html."""
    file_path = _spa_static_file(STATIC_DIR, full_path)
    if file_path is not None and file_path.name != "index.html":
        media_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        return FileResponse(file_path, media_type=media_type)
    return _serve_index_html(STATIC_DIR)


def create_app(context: ProjectContext) -> FastAPI:
    """The editor server for *context*'s project.

    Every request, websocket and the lifespan run with *context* installed
    (:class:`~haute._project_context.ProjectContextMiddleware`), so the app
    serves its own project whatever the working directory or the caller's
    context.
    """
    app = FastAPI(title="Haute", version=__version__, lifespan=_lifespan)
    install_failure_answers(app)
    app.add_middleware(LocalSessionMiddleware)
    app.add_middleware(
        LocalTrustedHostMiddleware,
        allowed_hosts=_trusted_hosts(),
    )
    app.add_api_route(
        "/api/session", get_session_status, methods=["GET"], response_model=SessionStatusResponse
    )
    app.add_api_route(
        "/api/session/bootstrap",
        bootstrap_session,
        methods=["POST"],
        response_model=SessionStatusResponse,
    )
    app.include_router(pipeline_router)
    app.include_router(assistant_router)
    app.include_router(output_assemble_router)
    app.include_router(databricks_router)
    app.include_router(files_router)
    app.include_router(project_files_router)
    app.include_router(io_capabilities_router)
    app.include_router(input_cache_router)
    app.include_router(json_cache_router)
    app.include_router(submodel_router)
    app.include_router(explore_router)
    app.include_router(node_data_router)
    app.include_router(cache_router)
    app.include_router(banding_router)
    app.include_router(rating_router)
    app.include_router(modelling_router)
    app.include_router(optimiser_router)
    app.include_router(mlflow_router)
    app.include_router(utility_router)
    app.include_router(git_router)
    app.include_router(workbench_router)
    app.include_router(workbench_price_router)
    # The JSON 404 guards come after every router and before the SPA catch-all.
    app.router.routes.append(
        Route("/api/{rest:path}", _api_ws_not_found, methods=["GET"], include_in_schema=False)
    )
    app.router.routes.append(
        Route("/ws/{rest:path}", _api_ws_not_found, methods=["GET"], include_in_schema=False)
    )
    app.add_api_websocket_route("/ws/sync", ws_sync)
    if static_build_ready(STATIC_DIR):
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")
        app.add_api_route("/{full_path:path}", serve_spa, methods=["GET"], response_model=None)
    # Added last, so it is outermost: everything the app runs is in its project.
    app.add_middleware(ProjectContextMiddleware, context=context)
    return app


#: The project root ``haute serve`` resolved, passed to the process uvicorn imports
#: the app in.
PROJECT_ROOT_ENV = "HAUTE_PROJECT_ROOT"


def create_app_from_environment() -> FastAPI:
    """The app ``haute serve`` starts: for the project the CLI resolved.

    Uvicorn imports the app in its own process (the reloader's child), so the
    CLI passes the project root it resolved in ``HAUTE_PROJECT_ROOT``; the
    project is resolved again from it here, and its absence is an error.
    """
    root = os.environ.get(PROJECT_ROOT_ENV)
    if not root:
        raise ConfigError(
            f"{PROJECT_ROOT_ENV} is not set: start the server with 'haute serve' from inside a "
            "Haute project."
        )
    return create_app(resolve_project(Path(root)))
