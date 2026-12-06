"""Shared test fixtures and helpers for the haute test suite."""

from __future__ import annotations

# Haute's Polars settings go into the environment before Polars is imported.
import tests._polars_settings  # noqa: F401

# isort: split

import hashlib
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from click.testing import CliRunner
from hypothesis import settings as hypothesis_settings

from haute._config_io import config_path_for_node
from haute._execution_context import ExecutionProfile
from haute._pipeline_settings import PipelineSettings
from haute._polars_utils import STREAMING_CHUNK_SIZE_ENV
from haute._project_context import _CURRENT_PROJECT, ProjectContext, current_project
from haute._ram_estimate import RamEstimate
from haute.executor import _preview_cache
from haute.graph_utils import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute.trace import _cache as _trace_cache
from tests import _ci_shards
from tests import _write_sandbox as _ws
from tests._source_files import REPO_ROOT, SourceTreeGuard

_TEST_LOCAL_SESSION_TOKEN = "pytest-haute-local-session-token"


# Hypothesis' 200ms per-example deadline measures wall clock, so a property
# that touches the filesystem can miss it on a loaded machine and pass on the
# retry, which Hypothesis reports as FlakyFailure ("Unreliable test timings!").
# Every deliberate budget in this suite already sets deadline=None (see
# tests/_property_budget.pr_budget); making that the default means a property
# need not restate it. A test that wants a deadline still gets one by passing
# it to its own @settings.
hypothesis_settings.register_profile("haute", deadline=None)
hypothesis_settings.load_profile("haute")


@pytest.fixture(autouse=True, scope="session")
def _verified_price_contour() -> None:
    """Verify the real ``price_contour`` once, before any test patches it.

    The guard caches its verdict per process. Warming it here means a test
    that patches ``price_contour.X`` with a stub never becomes the build the
    guard inspects, and an incompatible install fails the session up front.
    """
    from haute._price_contour import price_contour

    price_contour()


@pytest.fixture
def released_price_contour(monkeypatch: pytest.MonkeyPatch) -> None:
    """Present the verified price-contour to the container build as a released wheel.

    A container build refuses an editable or direct-URL price-contour, the
    usual developer install. Tests of everything else a build does opt into
    this fixture so they do not depend on how the developer installed it;
    ``tests/test_price_contour_guard.py`` covers the refusal itself.
    """
    from importlib.metadata import version

    from haute._price_contour import PriceContourInstall

    released = PriceContourInstall(version("price-contour"), "wheel", None)
    monkeypatch.setattr("haute.deploy._container.price_contour_install", lambda: released)


@pytest.fixture(autouse=True, scope="session")
def _isolate_repository_source_cache(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Path]:
    """Keep the suite's source snapshots out of the working tree.

    A test that never sets its own project root inherits the repository root,
    so ``SourceCacheStore`` publishes its snapshots into
    ``<repo>/.haute_cache/inputs``. That store is shared by every xdist
    worker and is never cleaned between runs. Isolating it prevents tests from
    accumulating cached data in the working tree or reading an earlier run's
    snapshots.

    Stores opened against the repository root are redirected to a per-session
    directory — the same redirect ``_widen_sandbox_root`` applies to the
    widened root. A store opened against a test's own tmp_path is untouched.
    The session also owns its coordination table so process-owner files close
    before an embedded mutation runner removes the temporary directory.
    """
    from haute._source_cache import SourceCacheStore

    repository_root = Path(__file__).resolve().parents[1]
    session_cache_root = tmp_path_factory.mktemp("source-cache")
    original_init = SourceCacheStore.__init__

    def init_off_the_working_tree(
        self: SourceCacheStore,
        root: str | Path,
        **kwargs: Any,
    ) -> None:
        resolved = Path(root).resolve()
        original_init(
            self,
            session_cache_root if resolved == repository_root else resolved,
            **kwargs,
        )

    patch = pytest.MonkeyPatch()
    patch.setattr(SourceCacheStore, "__init__", init_off_the_working_tree)
    coordination_by_root: dict[Any, Any] = {}
    patch.setattr(SourceCacheStore, "_coordination_by_root", coordination_by_root)
    try:
        yield session_cache_root
    finally:
        try:
            for coordination in coordination_by_root.values():
                handle = coordination.token_handle
                if handle is not None:
                    handle.close()
                coordination.token = None
                coordination.token_handle = None
            coordination_by_root.clear()
        finally:
            patch.undo()


@pytest.fixture(autouse=True, scope="session")
def _isolate_repository_source_proofs(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Path]:
    """Keep durable source-proof records out of the working tree between tests too.

    ``source_proof_records`` gives each test its own record directory, but only
    while that test runs. A background thread an earlier test left running (an
    optimiser setup, a training preparation) can still sign a source after its
    test ends, when the module's own root, ``<repo>/.haute_cache/source_proofs``,
    is back in force; whether it does depends on timing, so the write-sandbox
    census would see the repository written by some runs and not others.
    Records made outside any test go to a per-session directory instead.
    """
    from haute._json_shred import _source_proof

    root = tmp_path_factory.mktemp("source-proofs-between-tests")
    patch = pytest.MonkeyPatch()
    patch.setattr(_source_proof, "_proof_record_root", lambda: root)
    try:
        yield root
    finally:
        patch.undo()


@pytest.fixture(autouse=True, scope="session")
def _isolate_repository_mlflow_store(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Path]:
    """Keep the suite's local MLflow runs out of the working tree.

    A test that never sets its own project root inherits the repository root, so
    the local destination's default store is ``<repo>/mlruns``: created by
    whichever test first resolves it, and found already there by the tests that
    follow on any worker. Resolved against the repository root, the store moves
    to one directory for the session instead, as ``_widen_sandbox_root`` moves
    it for the widened root; the write sandbox lets every test write there.
    """
    from haute.modelling import _mlflow_settings

    repository_root = Path(__file__).resolve().parents[1]
    session_root = tmp_path_factory.mktemp("mlflow-root")
    resolve_local = _mlflow_settings._resolve_local

    def resolve_local_off_the_working_tree(stored: Any, root: Path) -> Any:
        moved = Path(root).resolve() == repository_root
        return resolve_local(stored, session_root if moved else root)

    patch = pytest.MonkeyPatch()
    patch.setattr(_mlflow_settings, "_resolve_local", resolve_local_off_the_working_tree)
    try:
        yield session_root
    finally:
        patch.undo()


@pytest.fixture(autouse=True)
def _restore_mlflow_databricks_binding() -> Iterator[None]:
    """Undo the process-global MLflow Databricks credential binding after each test.

    Any Databricks destination resolution binds MLflow's credential provider and
    artifact repository globals for the rest of the process; restoring them keeps
    every test independent of execution order.
    """
    yield
    from haute._mlflow_utils import _restore_mlflow_databricks_credentials

    _restore_mlflow_databricks_credentials()


@pytest.fixture(autouse=True)
def _restore_streaming_chunk_size() -> Iterator[None]:
    """Put back the process-wide Polars streaming chunk size after each test.

    ``set_streaming_chunk_size`` (directly or through ``PATCH
    /api/pipeline-settings``) sets it for the whole process, so a test's tiny
    chunk size would otherwise reach whichever test runs next on the same
    worker. Polars caches the value and rereads ``STREAMING_CHUNK_SIZE_ENV``
    only through its ``Config`` API, so editing the environment (as
    ``monkeypatch.delenv`` does) cannot restore it.
    """
    before = os.environ.get(STREAMING_CHUNK_SIZE_ENV)
    yield
    pl.Config.set_streaming_chunk_size(None if before is None else int(before))


@pytest.fixture()
def pipeline_settings(monkeypatch: pytest.MonkeyPatch) -> Callable[..., PipelineSettings]:
    """Set the pipeline settings ``project_pipeline_settings()`` returns in this test.

    For a test about something the settings drive (a preview's memory budget,
    a route's time limit) rather than the settings file: whichever project an
    execution runs in, admission and the time limits read these. A test of the
    file itself, of caching off, or of the cache size writes a real file into
    its own project root instead, because those read the store's project.
    """
    from haute import _pipeline_settings

    def apply(**values: object) -> PipelineSettings:
        settings = _pipeline_settings.validated_pipeline_settings(values)
        monkeypatch.setattr(_pipeline_settings, "read_pipeline_settings", lambda _root: settings)
        return settings

    return apply


@pytest.fixture(autouse=True)
def _open_dedicated_workers() -> Iterator[None]:
    """Start every test with the dedicated-worker registry open, as a fresh server is.

    A test that runs the server lifespan fences the process-wide registry at
    shutdown (a real server exits then); without this, every later test in the
    same process would find new solver sessions refused.
    """
    from haute._dedicated_workers import open_dedicated_workers

    open_dedicated_workers()
    yield


@pytest.fixture(autouse=True)
def _watcher_unpaused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with the file watcher unpaused, as a fresh server is.

    A git route pauses the process-wide watcher and, once released, keeps it paused
    for a one-second settle window; without this, a test that drives the watcher
    within that second of a git route test on the same worker sees its batch
    dropped.
    """
    from haute.routes import _helpers

    monkeypatch.setattr(_helpers, "_watcher_pause_depth", 0)
    monkeypatch.setattr(_helpers, "_watcher_pause_deadline", 0.0)
    monkeypatch.setattr(_helpers, "_watcher_pause_released_at", 0.0)


@pytest.fixture(autouse=True)
def _no_installed_askpass(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no askpass of Haute's installed, as a local server has none.

    Hosted storage's ``configure_git_credentials`` installs its token helper process-wide
    (``use_askpass``); without this, a test that calls it would hand that helper to every
    later remote command on the same worker.
    """
    import haute._git_core as git_core

    monkeypatch.setattr(git_core, "_own_askpass", "")


@pytest.fixture(autouse=True)
def _offline_dependency_resolver(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lock deployments with ``tests/_fake_uv.py``, which never reaches a package index.

    Every deploy and app build locks its runtime through ``uv pip compile``
    (``haute.deploy._lock``). The fake runs through the same subprocess path, pinning each
    root as given, so the suite stays offline and quick; a test marked ``index`` resolves
    against the real index with the real uv and is run by the dependencies workflow.
    """
    if request.node.get_closest_marker("index") is not None:
        return
    from haute.deploy import _lock

    fake = [sys.executable, str(Path(__file__).with_name("_fake_uv.py"))]
    monkeypatch.setattr(_lock, "uv_command", lambda: fake)


@pytest.fixture(autouse=True)
def _isolate_mlflow_fluent_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give every test fresh MLflow fluent globals.

    ``set_tracking_uri``, ``set_registry_uri`` and ``set_experiment`` write
    process-global state, so a test that resolves a destination or starts a run
    would otherwise hand its URI or experiment ID to whichever test runs next on
    the worker (seen as "Could not find experiment with ID ..." against a fresh
    local store). monkeypatch restores the originals after the test.

    ``set_tracking_uri`` also exports ``MLFLOW_TRACKING_URI``, so a test that
    restores MLflow's default URI in a ``finally`` leaves that default in the
    environment, where a fresh checkout's ``sqlite:///mlflow.db`` fails the next
    destination resolution on the worker ("Unsupported MLflow tracking URI
    scheme 'sqlite'"). The URI variables are restored exactly after the test.
    """
    monkeypatch.setattr("mlflow.tracking._tracking_service.utils._tracking_uri", None)
    monkeypatch.setattr("mlflow.tracking._model_registry.utils._registry_uri", None)
    monkeypatch.setattr("mlflow.tracking.fluent._active_experiment_id", None)
    # set_experiment also exports the ID; monkeypatch unsets it again afterwards.
    monkeypatch.delenv("MLFLOW_EXPERIMENT_ID", raising=False)
    exported = {
        name: os.environ.get(name) for name in ("MLFLOW_TRACKING_URI", "MLFLOW_REGISTRY_URI")
    }
    yield
    for name, value in exported.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@pytest.fixture(autouse=True)
def _required_worker_memory_enforcement(monkeypatch: pytest.MonkeyPatch) -> None:
    """Require a native worker memory cap on every host, unless a test says otherwise.

    Unset, the policy follows the host: ``required`` where a native cap exists,
    ``best_effort`` where none does (macOS). Pinning the stricter one makes a
    test mean the same on every CI platform; a test of supervision sets
    ``best_effort``, and a test of the host-dependent default removes the variable.
    """
    monkeypatch.setenv("HAUTE_WORKER_MEMORY_ENFORCEMENT", "required")


@pytest.fixture(autouse=True)
def _no_mlflow_telemetry(monkeypatch: pytest.MonkeyPatch):
    """Keep the suite hermetic: MLflow must not phone home from a test.

    MLflow 3 posts usage telemetry to its own endpoint the first time a client
    is created in a process. That is an outbound request the suite never asked
    for, and it lands in whichever test happens to be recording requests at the
    time — which is how `test_tracking_requests_reach_only_the_mlflow_host_with
    _the_mlflow_token` saw a telemetry POST ahead of its own.
    """
    monkeypatch.setenv("MLFLOW_DISABLE_TELEMETRY", "true")


@pytest.fixture(autouse=True)
def _no_background_git_maintenance() -> Iterator[None]:
    """Keep git from writing into a test's repository after the command that wrote it.

    Git ends a commit, merge or fetch by starting ``git maintenance run --auto`` as a
    detached process, which takes ``.git/objects/maintenance.lock`` after the command has
    returned. A test that copies or removes the repository then races it: a save-record
    snapshot listed the lock and found it gone mid-copy. Command-scope config reaches
    every git process a test starts, its own and haute's, which inherit the environment.
    Git clears it for the receiving side of a local push, so a bare remote still runs its
    own maintenance after a push.

    The fixture owns its patcher: a test that undoes its own ``monkeypatch`` part-way
    and goes on running git keeps the setting.
    """
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setenv("GIT_CONFIG_COUNT", "1")
        patcher.setenv("GIT_CONFIG_KEY_0", "maintenance.auto")
        patcher.setenv("GIT_CONFIG_VALUE_0", "false")
        yield


# The CI lane that runs a route slice the way production runs it sets this.
_LANE_INTERACTIVE_MODE_ENV = "HAUTE_TEST_INTERACTIVE_EXECUTION_MODE"


@pytest.fixture(autouse=True)
def _interactive_execution_test_mode(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Run previews, traces and estimates in threads unless a lane asks for processes.

    Production runs them in warm worker processes (``process``, the default);
    the suite defaults to ``thread`` because most tests patch in-process seams
    a worker process would not see, and the isolation tests opt into processes
    themselves. ``HAUTE_TEST_INTERACTIVE_EXECUTION_MODE=process`` keeps
    production's mode for a whole run (the CI process-mode lane): one warm
    worker per test process, shut down after each test so every test starts it
    with its own environment. A test marked ``in_process`` patches such a seam
    and stays in threads.
    """
    from haute._interactive_workers import shutdown_interactive_worker_pool

    mode = os.environ.get(_LANE_INTERACTIVE_MODE_ENV, "thread")
    if mode not in {"thread", "process"}:
        raise RuntimeError(f"{_LANE_INTERACTIVE_MODE_ENV} must be 'thread' or 'process'")
    if request.node.get_closest_marker("in_process") is not None:
        mode = "thread"
    monkeypatch.setenv("HAUTE_INTERACTIVE_EXECUTION_MODE", mode)
    if mode == "thread":
        yield
        return
    monkeypatch.setenv("HAUTE_INTERACTIVE_WORKER_COUNT", "1")
    shutdown_interactive_worker_pool()
    try:
        yield
    finally:
        shutdown_interactive_worker_pool()


@pytest.fixture(autouse=True)
def _one_training_thread_per_test(monkeypatch: pytest.MonkeyPatch):
    """Give each training job one engine thread, so parallel test workers don't oversubscribe.

    A training job's allotment defaults to every logical CPU. CI runs four xdist
    workers on a four-vCPU runner, so concurrent training tests each started
    XGBoost/CatBoost/LightGBM with all cores, and OpenMP's spinning threads
    slowed a five-trial XGBoost study past the 60-second timeout. Tests that
    exercise the allotment set ``HAUTE_TRAINING_THREADS`` themselves.
    """
    monkeypatch.setenv("HAUTE_TRAINING_THREADS", "1")


@pytest.fixture(autouse=True)
def _no_lock_notices() -> Iterator[None]:
    """Forget the server's lock notices (``haute._lock_notice``) between tests: they live in
    the process, keyed by project root, as a running server keeps them."""
    from haute import _lock_notice

    _lock_notice.clear()
    yield
    _lock_notice.clear()


@pytest.fixture(autouse=True)
def _clear_trace_caches():
    """Invalidate global trace, preview and inference caches between tests.

    The preview and trace caches are module-level singletons. Without clearing them,
    a prior test's cached DataFrames can bleed into the next test if they
    happen to share the same fingerprint (e.g., same node ids, same code).
    """
    from haute._json_shred._inference_cache import _INFERENCE_CACHE

    _INFERENCE_CACHE.clear()
    _trace_cache.clear()
    _preview_cache.clear()
    yield
    _INFERENCE_CACHE.clear()
    _trace_cache.clear()
    _preview_cache.clear()


@pytest.fixture(autouse=True)
def _local_session_auth_for_route_clients(monkeypatch: pytest.MonkeyPatch):
    """Make test HTTP clients use Haute's real local-session token path."""
    import httpx
    from starlette.testclient import TestClient as StarletteTestClient

    from haute._local_security import (
        SESSION_TOKEN_COOKIE,
        SESSION_TOKEN_ENV,
        local_session_token,
    )

    monkeypatch.setenv(SESSION_TOKEN_ENV, _TEST_LOCAL_SESSION_TOKEN)

    def headers_with_session_cookie(headers) -> httpx.Headers:
        merged = httpx.Headers(headers or {})
        if "host" not in merged:
            merged["host"] = "localhost"
        cookie = merged.get("cookie", "")
        if f"{SESSION_TOKEN_COOKIE}=" not in cookie:
            session_cookie = f"{SESSION_TOKEN_COOKIE}={local_session_token()}"
            merged["cookie"] = f"{cookie}; {session_cookie}" if cookie else session_cookie
        return merged

    original_test_client_init = StarletteTestClient.__init__

    def test_client_init_with_session_token(self, *args, **kwargs):
        kwargs.setdefault("base_url", "http://localhost")
        kwargs["headers"] = headers_with_session_cookie(kwargs.get("headers"))
        return original_test_client_init(self, *args, **kwargs)

    monkeypatch.setattr(StarletteTestClient, "__init__", test_client_init_with_session_token)

    original_async_client_init = httpx.AsyncClient.__init__

    def async_client_init_with_session_token(self, *args, **kwargs):
        if isinstance(kwargs.get("transport"), httpx.ASGITransport):
            if str(kwargs.get("base_url", "")).rstrip("/") == "http://testserver":
                kwargs["base_url"] = "http://localhost"
            kwargs["headers"] = headers_with_session_cookie(kwargs.get("headers"))
        return original_async_client_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", async_client_init_with_session_token)


#: How long a test's own work may take to release its memory reservation after the test
#: body returns (work still stopping after a cancel, or a job the test did not wait for)
#: before the reservation counts as left.
_RESERVATION_RELEASE_GRACE_S = 5.0

#: The outcomes recorded while the work may still be running: a route's cancel or timeout,
#: or a later job's supersession. The work releases its memory when it has stopped.
_STOP_REASONS = frozenset({"cancelled", "timed_out", "superseded"})


@pytest.fixture(autouse=True)
def _outcomes_follow_their_release():
    """A job records a completed or failed outcome only once its memory reservation is free.

    A client that sees the outcome may start new work at once, which a reservation the
    finished job still held would count against (background-jobs, "An outcome follows
    its release"). Any outcome the store records for a running job while the job still
    holds one fails the test that drove it, whichever job type wrote it. A stop is exempt,
    and so is a correction of a completed record, which is not the work's outcome (later
    work under the job's id, a point apply, may hold its own grant then). The reservation
    fixture requests this one, so the check also covers work that ends while it waits.
    It patches with its own ``MonkeyPatch``: taking the test's ``monkeypatch`` would set
    that up first and so undo the test's patches only after that wait.
    """
    from haute.routes._job_store import JobStore
    from tests._process_state import execution_admission_reservations_of

    early: list[str] = []
    real_transition = JobStore.transition_terminal
    real_publish = JobStore.compare_and_publish_completion

    def transition_terminal(
        self: JobStore,
        job_id: str,
        *,
        to: str,
        expected_status: str = "running",
        **kwargs: Any,
    ) -> Any:
        outcome = to not in _STOP_REASONS and expected_status == "running"
        held = execution_admission_reservations_of(job_id) if outcome else ()
        written = real_transition(self, job_id, to=to, expected_status=expected_status, **kwargs)
        if written is not None and held:
            early.append(f"{to!r} for job {job_id} while it held {', '.join(held)}")
        return written

    def compare_and_publish_completion(self: JobStore, job_id: str, **kwargs: Any) -> Any:
        held = execution_admission_reservations_of(job_id)
        published = real_publish(self, job_id, **kwargs)
        if published is not None and held:
            early.append(f"'completed' for job {job_id} while it held {', '.join(held)}")
        return published

    with pytest.MonkeyPatch.context() as patches:
        patches.setattr(JobStore, "transition_terminal", transition_terminal)
        patches.setattr(JobStore, "compare_and_publish_completion", compare_and_publish_completion)
        yield
    if early:
        pytest.fail(
            "A job recorded its outcome before releasing its memory: "
            + "; ".join(early)
            + ". Release the work's execution context first (JobLifecycle releasing=).",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _clear_execution_admission_reservations(_outcomes_follow_their_release: None):
    """Each test starts with no in-flight memory reservation and must end with none.

    A reservation a test leaves holds the process's memory budget into the tests after
    it, which are then refused as memory-limited; clearing it silently would hide that,
    so the test that left it fails, naming it. It waits for the test's work with the
    outcome check still in place, which it requests for that reason.
    """
    from tests._process_state import (
        clear_execution_admission_reservations,
        held_execution_admission_reservations,
    )

    clear_execution_admission_reservations()
    yield
    held = held_execution_admission_reservations(within_seconds=_RESERVATION_RELEASE_GRACE_S)
    clear_execution_admission_reservations()
    if held:
        pytest.fail(
            "The test left memory reserved by work it started: "
            + ", ".join(held)
            + ". Wait for that work to finish, or free the grant a stand-in takes over.",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _clear_materialisation_calibration():
    """Keep process-local estimate learning deterministic between tests."""
    from haute._estimate_calibration import _forget_calibration

    _forget_calibration()
    yield
    _forget_calibration()


@pytest.fixture(scope="session")
def _default_bus_baseline() -> dict:
    """Capture default_bus' import-time subscribers once per session.

    The file-watcher's WS translators in :mod:`haute.server` register
    themselves at module import.  We must import ``haute.server`` here
    so those subscribers exist before the snapshot — otherwise the
    per-test restore in :func:`_default_bus_test_isolation` resets
    ``default_bus`` to an empty registry, breaking every subsequent
    test that expects a broadcast.
    """
    import haute.server  # noqa: F401 — side effect: register subscribers
    from haute._event_bus import default_bus
    from tests._process_state import event_bus_handlers

    return event_bus_handlers(default_bus)


@pytest.fixture(autouse=True)
def _default_bus_test_isolation(_default_bus_baseline: dict):
    """Restore ``default_bus`` to its session baseline after every test.

    Without this, a test that calls ``default_bus.subscribe(...)`` and
    forgets to unsubscribe leaks its handler into every subsequent
    test in the session — the bus is a module-level singleton.  The
    baseline is the set of handlers registered at module-import time
    (server.py's WS subscribers), so production wiring persists while
    any test-added handlers are evicted.

    Prefer instantiating a fresh ``EventBus()`` inside a test for full
    isolation; this fixture is a safety net for tests that reach for
    ``default_bus`` by accident.
    """
    from haute._event_bus import default_bus
    from tests._process_state import restore_event_bus_handlers

    yield
    restore_event_bus_handlers(default_bus, _default_bus_baseline)


@pytest.fixture(autouse=True)
def _clear_git_content_caches():
    """Reset the SHA-keyed git content caches between tests.

    The caches in ``haute._git`` (_is_ancestor/_merge_base/_commit_parents/
    _first_parent_spine/_graph_log) are keyed by (full SHA, str(cwd)) and are
    process-global. tmp_path directories recycle across tests, so without a
    clear a cached entry from one test's repo could be consulted by another
    test's repo at the same path. Content-addressing makes a wrong answer
    nearly impossible (same SHA ⇒ same history), but the isolation is
    belt-and-braces and keeps per-test subprocess-count assertions honest.
    """
    from haute._git import _clear_content_caches

    _clear_content_caches()
    yield
    _clear_content_caches()


@pytest.fixture(autouse=True)
def _clear_source_signatures():
    """Forget memoised source content proofs between tests.

    The memo is process-wide and keyed by a file's freshness token, which a
    reused temporary path can repeat across tests.
    """
    from tests._process_state import clear_source_signatures

    clear_source_signatures()
    yield
    clear_source_signatures()


@pytest.fixture(autouse=True)
def source_proof_records(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    _isolate_repository_source_proofs: Path,
) -> Path:
    """Keep durable source-proof records in this test's own directory.

    Records otherwise land under the project root, which for many tests is the
    repository. The directory sits outside ``tmp_path`` (a test may list that)
    and is created only when a record is written.
    """
    from haute._json_shred import _source_proof

    test_key = hashlib.sha256(request.node.nodeid.encode("utf-8")).hexdigest()[:16]
    root = tmp_path_factory.getbasetemp() / "source-proofs" / test_key
    monkeypatch.setattr(_source_proof, "_proof_record_root", lambda: root)
    return root


@pytest.fixture()
def _widen_sandbox_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _haute_write_sandbox: _ws.Guard | None,
) -> Iterator[Path]:
    """Allow tests to load files from temp directories.

    Sets the sandbox project root to ``/`` for the duration of each test
    so that ``validate_project_path`` accepts paths in ``/tmp``.
    Source snapshots still need writable project-local storage, so stores
    opened against that synthetic filesystem root are redirected to this
    test's temp directory, and so is the local MLflow destination's default
    runs folder, which would otherwise be the drive's own ``/mlruns``
    (refused on Linux, created at ``C:\\mlruns`` on Windows).
    Restores the original root afterwards, and yields the redirected directory,
    which the write sandbox lets the test write to.
    """
    from haute._source_cache import SourceCacheStore
    from haute.modelling import _mlflow_settings

    widened_root = Path("/").resolve()
    # Keep this root short enough for the generation + atomic-write suffixes
    # to remain below Windows' traditional path limit.
    cache_root = Path(tempfile.mkdtemp(prefix="sc-", dir=tmp_path.parent))
    if _haute_write_sandbox is not None:
        _haute_write_sandbox.allow(cache_root)
    original_store_init = SourceCacheStore.__init__

    def init_with_writable_cache(
        self: SourceCacheStore,
        root: str | Path,
        **kwargs: object,
    ) -> None:
        # Every keyword the store takes is forwarded, so a subclass that passes
        # its own options (a node-output store's retirement grace, for example)
        # still constructs under the widened root.
        resolved_root = Path(root).resolve()
        original_store_init(
            self,
            cache_root if resolved_root == widened_root else resolved_root,
            **kwargs,
        )

    monkeypatch.setattr(SourceCacheStore, "__init__", init_with_writable_cache)
    resolve_local = _mlflow_settings._resolve_local

    def resolve_local_under_writable_root(stored: Any, root: Path) -> Any:
        return resolve_local(stored, cache_root if Path(root).resolve() == widened_root else root)

    monkeypatch.setattr(_mlflow_settings, "_resolve_local", resolve_local_under_writable_root)
    token = _CURRENT_PROJECT.set(ProjectContext(widened_root))
    yield cache_root
    _CURRENT_PROJECT.reset(token)


@pytest.fixture()
def training_artifact_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep job-owned training artifact directories in this test's scratch space."""
    from haute.routes import _training_artifacts

    root = (tmp_path / "training-artifacts").resolve()
    monkeypatch.setattr(_training_artifacts, "training_artifact_root", lambda: root)
    return root


@pytest.fixture(autouse=True, scope="session")
def _session_project(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """The project a module- or session-scoped fixture works in: this run's temporary
    base folder, which holds every folder ``tmp_path_factory`` makes. Each test then
    installs its own (``_installed_project``)."""
    token = _CURRENT_PROJECT.set(ProjectContext.at(tmp_path_factory.getbasetemp()))
    try:
        yield
    finally:
        _CURRENT_PROJECT.reset(token)


@pytest.fixture(scope="session")
def _session_working_dir() -> str:
    """The directory this test process started in, which every test ends in."""
    return os.getcwd()


@pytest.fixture(autouse=True)
def _installed_project(
    request: pytest.FixtureRequest, tmp_path: Path, _session_working_dir: str
) -> Iterator[None]:
    """Run every test in its ``tmp_path`` project, as an entry point installs one.

    ``@pytest.mark.no_project`` runs a test with no project installed, so it
    proves an entry point installs its own. Teardown restores what was
    installed before the test, whatever it installed since
    (``tests._project.use_project``), and returns to the directory the process
    started in: not the one the test started in, which a strict test's sandbox
    has already made its ``tmp_path`` and which an explicit ``monkeypatch.undo()``
    would otherwise leave for the next test.
    """
    no_project = request.node.get_closest_marker("no_project") is not None
    token = _CURRENT_PROJECT.set(None if no_project else ProjectContext.at(tmp_path))
    try:
        yield
    finally:
        _CURRENT_PROJECT.reset(token)
        os.chdir(_session_working_dir)


@pytest.fixture()
def project() -> ProjectContext:
    """The project the test runs in."""
    return current_project()


# ---------------------------------------------------------------------------
# Graph builder helpers — used across test_executor, test_trace, etc.
# ---------------------------------------------------------------------------


def flat_quote_table(**types: str | tuple[str, str]) -> dict[str, Any]:
    """A flat Quote Input's ``tables``, declaring each named column's type (and a date's
    format): the types a CSV sample is read with (``haute._io``)."""
    columns = []
    for name, declared in types.items():
        kind, date_format = declared if isinstance(declared, tuple) else (declared, None)
        column: dict[str, Any] = {"name": name, "path": f"$[:].{name}", "type": kind}
        if date_format is not None:
            column["format"] = date_format
        columns.append(column)
    return {"tables": [{"label": "quotes", "path": "$[:]", "emit": True, "columns": columns}]}


def make_file_input_config(path: object, **extra: object) -> dict[str, object]:
    """Build a persisted canonical file ``dataInput`` config for tests."""
    path_text = str(path)
    format_name, mode = {
        ".csv": ("csv", "scan"),
        ".json": ("json", "read"),
        ".jsonl": ("ndjson", "scan"),
        ".ndjson": ("ndjson", "scan"),
        ".parquet": ("parquet", "scan"),
        ".arrow": ("ipc", "scan"),
        ".feather": ("ipc", "scan"),
        ".ipc": ("ipc", "scan"),
        ".avro": ("avro", "read"),
        ".xlsx": ("excel", "read"),
        ".ods": ("ods", "read"),
        ".txt": ("lines", "scan"),
        ".log": ("lines", "scan"),
    }.get(Path(path_text).suffix.lower(), ("parquet", "scan"))
    return {
        "input_type": "file",
        "format": format_name,
        "mode": mode,
        "path": path_text,
        "arguments": {},
        **extra,
    }


def build_test_input_snapshot(
    config: dict[str, object],
    *,
    base_dir: str | Path | None = None,
    profile: ExecutionProfile = ExecutionProfile.PREVIEW_EAGER,
) -> None:
    """Prepare a runtime test input, building only snapshot-backed sources."""
    from haute._input_providers import build_input_snapshot
    from haute._polars_io_registry import data_input_is_direct
    from haute._source_cache import SourceCacheStore

    if data_input_is_direct(config):
        return
    build_input_snapshot(
        config,
        store=SourceCacheStore(current_project().root),
        base_dir=base_dir if base_dir is not None else current_project().pipeline_dir,
        profile=profile,
    )


def build_test_api_input_snapshots(
    data_path: str | Path,
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """Build every emitting table of a structured API Input into the project store.

    *data_path* is the source file exactly as execution anchors it. Returns
    the published generations keyed by table identity digest.
    """
    from haute._json_shred._snapshots import api_input_snapshot_source, build_api_input_tables
    from haute._source_cache import SourceCacheStore

    source = api_input_snapshot_source(config, data_path)
    return build_api_input_tables(
        source,
        [table.label for table in source.tables],
        store=SourceCacheStore(current_project().root),
        profile=ExecutionProfile.LAZY_SINK,
    )


def make_ready_file_input_config(path: object, **extra: object) -> dict[str, object]:
    """Build and return a canonical file input config ready for runtime use."""
    from haute._polars_io_registry import data_input_is_direct

    config = make_file_input_config(path, **extra)
    if not data_input_is_direct(config):
        build_test_input_snapshot(config)
    return config


def make_file_output_config(
    path: object,
    *,
    format_name: str | None = None,
    mode: str | None = None,
    **extra: object,
) -> dict[str, object]:
    """Build a persisted canonical file ``dataOutput`` config for tests."""
    path_text = str(path)
    resolved_format = format_name or {
        ".csv": "csv",
        ".json": "json",
        ".jsonl": "ndjson",
        ".ndjson": "ndjson",
        ".parquet": "parquet",
        ".arrow": "ipc",
        ".feather": "ipc",
        ".ipc": "ipc",
        ".avro": "avro",
        ".xlsx": "excel",
        ".ods": "ods",
    }.get(Path(path_text).suffix.lower(), "parquet")
    resolved_mode = mode or ("sink" if resolved_format in {"csv", "ndjson", "parquet"} else "write")
    return {
        "output_type": "file",
        "format": resolved_format,
        "mode": resolved_mode,
        "path": path_text,
        "arguments": {},
        **extra,
    }


def make_source_node(nid: str, path: str = "data.parquet") -> GraphNode:
    """Build a minimal canonical file ``dataInput`` node."""
    return GraphNode(
        id=nid,
        data=NodeData(
            label=nid,
            nodeType="dataInput",
            config=make_file_input_config(path),
        ),
    )


@pytest.fixture
def submodel_imports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """*tmp_path* first on ``sys.path``, and no ``modules`` package imported before or after.

    A pipeline file imports its submodel modules from its own folder (``from modules
    import x``), so a test running one from *tmp_path* imports that folder's
    ``modules``, never the package an earlier test imported.
    """

    def forget() -> None:
        for name in [n for n in sys.modules if n == "modules" or n.startswith("modules.")]:
            del sys.modules[name]

    monkeypatch.syspath_prepend(str(tmp_path))
    forget()
    yield tmp_path
    forget()


def write_node_config(
    base_dir: Path,
    node_type: NodeType,
    func_name: str,
    config: dict,
) -> str:
    """Write *config*, already in its sidecar form, as the node's JSON sidecar; its path."""
    rel_path = config_path_for_node(node_type, func_name)
    abs_path = base_dir / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    import json

    abs_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return rel_path.as_posix()


def write_data_input_config(
    base_dir: Path,
    func_name: str,
    path: str,
) -> str:
    """Write the canonical sidecar for a ``dataInput`` node."""
    suffix = Path(path).suffix.lower()
    format_name, mode = {
        ".csv": ("csv", "scan"),
        ".json": ("json", "read"),
        ".jsonl": ("ndjson", "scan"),
        ".ndjson": ("ndjson", "scan"),
        ".parquet": ("parquet", "scan"),
        ".arrow": ("ipc", "scan"),
        ".feather": ("ipc", "scan"),
        ".ipc": ("ipc", "scan"),
        ".avro": ("avro", "read"),
        ".xlsx": ("excel", "read"),
        ".ods": ("ods", "read"),
        ".txt": ("lines", "scan"),
        ".log": ("lines", "scan"),
    }.get(suffix, ("parquet", "scan"))
    return write_node_config(
        base_dir,
        NodeType.DATA_INPUT,
        func_name,
        {
            "input_type": "file",
            "format": format_name,
            "mode": mode,
            "path": path,
            "arguments": {},
        },
    )


def make_transform_node(nid: str, code: str = "") -> GraphNode:
    """Build a minimal transform node."""
    return GraphNode(
        id=nid,
        data=NodeData(label=nid, nodeType="polars", config={"code": code}),
    )


def make_output_config(fields: list[str], *, source_port: str = "in") -> dict:
    """Build an OUTPUT node config from a flat field list.

    Each field maps to a top-level array-element path (``$[:].<field>``), so the
    assembled document is a flat array of rows. ``source_port`` defaults to the
    placeholder used by single-parent test graphs.
    """
    return {
        "output_mapping": [
            {
                "source_port": source_port,
                "source_column": f,
                "output_path": f"$[:].{f}",
                "enabled": True,
            }
            for f in fields
        ],
    }


def make_output_node(nid: str, fields: list[str] | None = None) -> GraphNode:
    """Build a minimal output node."""
    return GraphNode(
        id=nid,
        data=NodeData(label=nid, nodeType="output", config=make_output_config(fields or [])),
    )


def current_source_revision(path: str | Path, project_root: str | Path) -> str | None:
    """Return the on-disk document revision a save must name, or None when the file is absent."""
    from haute._pipeline_recovery import load_pipeline_editor_document

    target = Path(path)
    if not target.is_file():
        return None
    return load_pipeline_editor_document(target, project_root=Path(project_root)).source_revision


def head_frame_resolver(
    frames: dict[str, Any],
    parents_of: Mapping[str, list[str]],
    target_node_id: str,
    node_map: Mapping[str, Any],
    edge_metadata: Mapping[tuple[str, str], list[tuple[str | None, str | None]]] | None = None,
) -> Any:
    """A correlation resolver that matches every parent in the frame given for it.

    Every edge is aligned and every node head-framed, so each port is matched by
    ``_match_parent_row`` in its frame (a multi-frame parent's, in each frame its
    edges name) and no uncapped plan is read: correlation over materialised frames.
    Without *edge_metadata* each parent feeds its child through one unnamed edge.
    """
    from haute._trace_correlation import RowScopeResolver, TraceEdgeAlignment

    edges = (
        dict(edge_metadata)
        if edge_metadata is not None
        else {
            (parent, child): [(None, None)]
            for child, parents in parents_of.items()
            for parent in parents
        }
    )
    return RowScopeResolver(
        node_map=node_map,
        prefixes={
            node_id: frame.height if isinstance(frame, pl.DataFrame) else 0
            for node_id, frame in frames.items()
        },
        alignments={
            (parent, child, handle, role): TraceEdgeAlignment(True)
            for (parent, child), pairs in edges.items()
            for handle, role in pairs
        },
        edge_metadata=edges,
        input_names={},
        child_input_names={},
        plans=dict,
        frames=frames,
        head_resolved={target_node_id},
    )


def make_edge(
    src: str,
    tgt: str,
    *,
    source_handle: str | None = None,
    target_handle: str | None = None,
) -> GraphEdge:
    """Build an edge with optional explicit port identity."""
    return GraphEdge(
        id=f"e_{src}_{tgt}",
        source=src,
        target=tgt,
        sourceHandle=source_handle,
        targetHandle=target_handle,
    )


def make_node(d: dict) -> GraphNode:
    """Build a GraphNode from a raw dict (model_validate shorthand)."""
    return GraphNode.model_validate(d)


def make_ram_estimate(
    *, total_rows: int = 100, probe_columns: int = 3, safe_row_limit: int | None = None
) -> RamEstimate:
    """A sized training RAM estimate, for tests that stub ``TrainService._estimate_ram``."""
    return RamEstimate(
        safe_row_limit=safe_row_limit,
        total_rows=total_rows,
        estimated_bytes=total_rows * 10,
        available_bytes=10**12,
        bytes_per_row=10.0,
        fixed_bytes=0,
        row_width_bytes=10.0,
        was_downsampled=False,
        warning=None,
        probe_columns=probe_columns,
    )


def make_graph(d: dict) -> PipelineGraph:
    """Build a PipelineGraph from a raw dict (model_validate shorthand)."""
    return PipelineGraph.model_validate(d)


def compile_node_code(code: str) -> None:
    """Verify generated node code compiles inside a pipeline context.

    Shared by test_codegen.py and test_codegen_builders.py.
    """
    wrapper = f"import polars as pl\nimport haute\npipeline = haute.Pipeline('test')\n\n{code}\n"
    compile(wrapper, "<test>", "exec")


# ---------------------------------------------------------------------------
# CLI runner fixture — shared across all test_cli_*.py files
# ---------------------------------------------------------------------------


@pytest.fixture()
def runner() -> CliRunner:
    """Provide a Click CLI test runner."""
    return CliRunner()


# ---------------------------------------------------------------------------
# FastAPI TestClient fixtures — shared across route test files
# ---------------------------------------------------------------------------


@pytest.fixture()
def client():
    """TestClient with ``raise_server_exceptions=False``.

    Most route tests assert on HTTP status codes, so server exceptions are
    translated to responses rather than raised.
    """
    from fastapi.testclient import TestClient

    from tests._project import FirstRequestProjectApp

    return TestClient(FirstRequestProjectApp(), raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# Route job-store isolation — shared across route test files
# ---------------------------------------------------------------------------


def _clear_job_store_jobs(store) -> None:
    """Empty a route JobStore through its public cleanup path."""
    store.clear_all()


def _clear_loaded_route_job_store(module_name: str) -> None:
    module = sys.modules.get(module_name)
    if module is None:
        return
    store = getattr(module, "_store", None)
    if store is None:
        return
    _clear_job_store_jobs(store)


def _clear_cached_route_job_store(prefix: str) -> None:
    module = sys.modules.get("haute.routes._job_store")
    if module is None:
        return
    get_job_store = getattr(module, "get_job_store", None)
    if get_job_store is None:
        return
    _clear_job_store_jobs(get_job_store(prefix))


def _clear_training_route_job_store_for_tests() -> None:
    _clear_loaded_route_job_store("haute.routes.modelling")
    _clear_cached_route_job_store("training")


@pytest.fixture(autouse=True)
def _clear_loaded_training_route_jobs():
    """Prevent training route jobs leaking between tests in the same worker."""
    _clear_training_route_job_store_for_tests()
    yield
    _clear_training_route_job_store_for_tests()


@pytest.fixture()
def clean_training_job_store():
    """Provide a fresh training route job store for tests that mutate it."""
    from haute.routes.modelling import _store

    _clear_job_store_jobs(_store)
    yield _store
    _clear_job_store_jobs(_store)


# ---------------------------------------------------------------------------
# Optimiser job-store isolation — shared across all optimiser test files
# ---------------------------------------------------------------------------


@pytest.fixture()
def clean_job_store():
    """Provide an empty optimiser job store for one test.

    The store is cleared through its public cleanup operation on both sides
    of the test, so timers and owned artifacts cannot leak between cases.

    Every optimiser test module uses this one fixture rather than its own copy.
    """
    from haute.routes.optimiser import _store

    _store.clear_all()
    yield _store
    _store.clear_all()


# ---------------------------------------------------------------------------
# Test write-sandbox (layers 1 + 3) — logic in tests/_write_sandbox.py
# ---------------------------------------------------------------------------

_TESTS_DIR = Path(__file__).resolve().parent
_WS_REPO_ROOT = _TESTS_DIR.parent


@pytest.fixture(autouse=True)
def _haute_write_sandbox(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source_proof_records: Path,
    _isolate_repository_source_cache: Path,
    _isolate_repository_mlflow_store: Path,
) -> Iterator[_ws.Guard | None]:
    """Layer-3 runtime guard: containment env + open() interception.

    Strict for the converted modules (``strict`` in tests/write_sandbox.toml, or
    the ``sandbox_strict`` marker), observe-and-record for everything else,
    off for perf-marked tests and under ``HAUTE_TEST_WRITE_SANDBOX=off``.
    """
    mode = _ws.resolve_mode(
        os.environ.get(_ws.ENV_MODE),
        is_perf=request.node.get_closest_marker("perf") is not None,
        filename=request.path.name,
        marked_strict=request.node.get_closest_marker("sandbox_strict") is not None,
    )
    if mode == "off":
        yield None
        return
    monkeypatch.setenv(_ws.ENV_ROOT, str(tmp_path))
    if mode == "strict":
        sandbox_tmp = tmp_path / "_tmp"
        sandbox_home = tmp_path / "_home"
        sandbox_tmp.mkdir(exist_ok=True)
        sandbox_home.mkdir(exist_ok=True)
        # The test's project root, as `haute serve` runs in its project's: a library
        # that writes to the working directory (CatBoost's catboost_info) writes inside
        # the sandbox.
        monkeypatch.chdir(tmp_path)
        for var in ("TMPDIR", "TEMP", "TMP"):
            monkeypatch.setenv(var, str(sandbox_tmp))
        monkeypatch.setattr(tempfile, "tempdir", str(sandbox_tmp))
        monkeypatch.setenv("HOME", str(sandbox_home))
        monkeypatch.setenv("USERPROFILE", str(sandbox_home))
        # The stores the harness keeps for the test outside its tmp_path, which
        # a test may list: its source-proof records and the session's source
        # cache and MLflow store. The widened-root fixture adds its own.
        # Hypothesis's own storage (its example database and the character-map
        # cache a text strategy writes once) is harness infrastructure too: a
        # refused write there is a PermissionError, which tempfile.mkstemp on
        # Windows retries without end, so a strict test drawing text would hang.
        allowed = (
            os.path.realpath(str(tmp_path)),
            os.path.realpath(str(source_proof_records)),
            os.path.realpath(str(_isolate_repository_source_cache)),
            os.path.realpath(str(_isolate_repository_mlflow_store)),
            os.path.realpath(str(_WS_REPO_ROOT / ".hypothesis")),
        )
    else:
        allowed = (
            os.path.realpath(str(tmp_path.parent)),  # this run's basetemp
            os.path.realpath(tempfile.gettempdir()),
            os.path.realpath(str(_WS_REPO_ROOT / ".hypothesis")),  # example DB, harness infra
        )
    guard = _ws.Guard(mode=mode, nodeid=request.node.nodeid, allowed_roots=allowed)
    guard.install()
    try:
        yield guard
    finally:
        guard.uninstall()


@pytest.fixture()
def haute_scratch(tmp_path: Path) -> Path:
    """Layer-1 convention: the per-test scratch directory all writes derive from.

    Same substrate as ``tmp_path`` (unique per test, platform-appropriate,
    auto-pruned) plus the sandbox semantics: it is exactly the root the
    layer-3 guard confines strict tests to and exports as
    ``HAUTE_TEST_SANDBOX_ROOT``. It is also the project every test runs in.
    """
    return tmp_path


def pytest_addoption(parser: pytest.Parser) -> None:
    _ci_shards.add_options(parser)


#: How long a repository scan (a ``meta`` test) may run. A scan reads the whole
#: repository, so its time grows with the repository and the runner: under coverage
#: tracing, with four workers sharing a slow CI runner, the heaviest took 50-85 s, past
#: the 60 s per-test timeout CI passes (``--timeout=60``), which stays for every other
#: test, where it catches a hang.
REPOSITORY_SCAN_TIMEOUT_SECONDS = 180


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Give every repository scan the scan budget, unless it names its own timeout."""
    for item in items:
        if item.get_closest_marker("meta") and not item.get_closest_marker("timeout"):
            item.add_marker(pytest.mark.timeout(REPOSITORY_SCAN_TIMEOUT_SECONDS))


#: The folder in the system's temporary folder that holds a Windows run's temporary
#: folders (``_short_windows_basetemp``): short, since it is part of every test's paths.
_WINDOWS_TEMP_FOLDER = "ht"


def _short_windows_basetemp(config: pytest.Config) -> None:
    """On Windows, give the run a base temporary folder some twenty characters shorter
    than pytest's ``pytest-of-<user>\\pytest-<n>``.

    Windows refuses a path past 259 characters while its long paths are off, as they are
    by default, and a project's input cache reaches some 155 characters past the project's
    folder (``.haute_cache\\inputs\\<identity>\\generations\\<id>\\meta.<n>.tmp``). Under
    pytest's folders and an xdist worker's, a test with a long name went past the limit.
    The run's folder is numbered, locked while the run lasts, and the three newest are
    kept, as pytest keeps its own; the base is a folder inside it, since pytest empties a
    base folder it is given, lock and all. A ``--basetemp`` given is kept, and an xdist
    worker is handed its own.
    """
    if sys.platform != "win32" or config.option.basetemp:
        return
    from _pytest.pathlib import LOCK_TIMEOUT, make_numbered_dir_with_cleanup

    root = Path(tempfile.gettempdir()) / _WINDOWS_TEMP_FOLDER
    root.mkdir(exist_ok=True)  # write-sandbox: deliberate
    run = make_numbered_dir_with_cleanup(
        root=root, prefix="r", keep=3, lock_timeout=LOCK_TIMEOUT, mode=0o700
    )
    config.option.basetemp = str(run / "t")


# First, so the base temporary folder is chosen before pytest reads it.
@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    _short_windows_basetemp(config)
    # Every process registers the shard selection, xdist workers included:
    # workers are the processes that collect.
    _ci_shards.register(config)
    # A test that leaves a file under src/ fails the session (the guard
    # compares the controller's snapshots; see tests/_source_files.py).
    config.pluginmanager.register(
        SourceTreeGuard(REPO_ROOT / "src", label="src"), "haute-source-tree-guard"
    )
    # Aggregate the write-sandbox census across xdist workers: the controller
    # allocates a shared spool dir before workers spawn; workers inherit it via
    # the environment and dump their in-process records at session finish. The
    # controller merges, reports, and removes the spool in the summary hook.
    if os.environ.get(_ws.ENV_CENSUS_DIR) or hasattr(config, "workerinput"):
        return
    spool = tempfile.mkdtemp(prefix="haute-write-sandbox-census-")  # write-sandbox: deliberate
    os.environ[_ws.ENV_CENSUS_DIR] = spool
    config._ws_census_spool = spool


def pytest_sessionfinish(session: pytest.Session) -> None:
    census_dir = os.environ.get(_ws.ENV_CENSUS_DIR)
    if census_dir and _ws.VIOLATIONS:
        worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
        _ws.dump_census(census_dir, worker)


def pytest_terminal_summary(terminalreporter) -> None:
    violations = list(_ws.VIOLATIONS)
    census_dir = os.environ.get(_ws.ENV_CENSUS_DIR)
    if census_dir:
        merged = _ws.load_census(census_dir)
        if merged:
            violations = merged
    spool = getattr(terminalreporter.config, "_ws_census_spool", None)
    if spool:
        shutil.rmtree(spool, ignore_errors=True)  # write-sandbox: deliberate
        os.environ.pop(_ws.ENV_CENSUS_DIR, None)
    census_out = os.environ.get(_ws.ENV_CENSUS_OUT)
    if census_out and not hasattr(terminalreporter.config, "workerinput"):
        _ws.write_census(census_out, violations, _ws.census_roots(_WS_REPO_ROOT))
    if violations:
        terminalreporter.section("write-sandbox census (observe mode)")
        for line in _ws.summarize(violations):
            terminalreporter.line(line)
        terminalreporter.line(
            f"{len(violations)} out-of-sandbox write(s) recorded; "
            "see tests/_write_sandbox.py (conversion ratchet)."
        )
