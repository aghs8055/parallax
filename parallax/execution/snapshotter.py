"""Capture object state by replaying read-only GET-by-id requests, resumably.

The analyzer (Step 6) judges whether one user reached another user's object; to do that it needs
*evidence* — the object's state seen from three vantage points: the victim before the attack
(`snap_before`), the attacker (`snap_hacker`), and the victim again after (`snap_after`). This
module captures one such vantage point. The run manager (Step 7) calls it three times with the
right `AuthSession` and `FieldRepo` for each phase.

A "snapshot" is the set of GET responses over the tracked objects at one point, taken as one user.
An *object* is a GET-by-id endpoint bound to harvested ids: for every `GET` operation whose path
parameters can all be filled from the id pool (via the detected relations), each combination of
ids seen together is one object, addressed by a stable `object_key` so the three phases line up.
A `GET` collection with no path params (e.g. "my addresses") is tracked as one object too.

Capture is **append-only and resumable** (the relation-runner pattern): each object is checkpointed
as a `SnapshotRecord` the moment it is taken, so a crash, an error (`on_error: stop`), or a Ctrl-C
leaves progress on disk and a rerun skips the objects already captured. Read-only GETs make
re-capture harmless. HTTP goes through the `ApiExecutor`, so unit tests inject a fake transport and
never touch the network.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from tqdm import tqdm

from parallax.db.store import Store
from parallax.execution.api_executor import ApiExecutor, ApiRequest, AuthSession
from parallax.execution.field_repo import FieldRepo, candidates_for_parameter, linked_combinations
from parallax.spec import views
from parallax.spec.model import Spec
from parallax.spec.views import OperationRef

logger = logging.getLogger("parallax.execution.snapshotter")

# The three vantage points; the run manager picks the AuthSession/FieldRepo for each.
SNAP_BEFORE = "snap_before"
SNAP_HACKER = "snap_hacker"
SNAP_AFTER = "snap_after"

Relations = list[dict]


@dataclass
class SnapshotTarget:
    """One object to capture: a GET operation bound to a concrete set of harvested ids."""

    op_key: str
    object_key: str
    request: ApiRequest


@dataclass
class SnapshotResult:
    """Outcome counts of one snapshot-capture phase (targets total / captured / skipped / failed)."""

    targets_total: int = 0
    captured: int = 0
    skipped: int = 0
    failed: int = 0
    completed: bool = False


def object_key(op_key: str, path_params: dict, query: dict | None = None) -> str:
    """A stable identity for an object across phases: its op, its bound ids, and any probe query."""
    bound = "|".join(f"{name}={path_params[name]}" for name in sorted(path_params))
    if query:
        bound += "|?" + "&".join(f"{k}={query[k]}" for k in sorted(query))
    return f"{op_key}|{bound}"


def _query_probe(params: list) -> dict:
    """A generic probe value for each optional query param of a GET op (empty if none).

    Some endpoints widen what they return — and skip an ownership check — when an optional query
    parameter (e.g. an `expand`/`include`/filter) is present. Snapshotting a variant with those set
    surfaces that bypass. Values are generic: a declared `enum`'s first value, else a neutral
    truthy token — never anything target-specific.
    """
    probe: dict = {}
    for p in params:
        if p.location != "query" or p.required:
            continue
        enum = (p.constraints or {}).get("enum")
        if enum:
            probe[p.name] = enum[0]
        elif p.type == "boolean":
            probe[p.name] = True
        elif p.type in ("integer", "number"):
            probe[p.name] = 1
        else:
            probe[p.name] = "1"
    return probe


def snapshot_targets(
    spec: Spec,
    operations: list[OperationRef],
    relations: Relations,
    repo: FieldRepo,
    *,
    fallback_cap: int = 2,
) -> list[SnapshotTarget]:
    """Every GET object the pool can address, plus every GET collection that needs no id.

    For each `GET` operation, each path parameter is bound from the harvested ids a relation says
    can fill it; any path param the pool cannot supply yields no object (we only snapshot objects we
    actually discovered ids for). An op with several path params is bound only with ids seen together
    (`linked_combinations`, falling back to a capped cross product), so a nested resource is read as
    parent + one of its own children, not every parent x every child.

    A `GET` with no path params (a list such as "my addresses") is one object of its own, unless it
    has a required query param we cannot fill. Snapshotting it lets the before/after diff catch an
    object the attacker created in the victim's name, which has no id of its own in the baseline.
    """
    out: list[SnapshotTarget] = []
    seen: set[str] = set()
    for op in operations:
        if op.method != "GET":
            continue
        params = views.parameters(spec, op)
        path_params = [p for p in params if p.location == "path"]
        if path_params:
            candidate_lists = [
                candidates_for_parameter(repo, relations, op.key, p.name, "path")
                for p in path_params
            ]
            combos = linked_combinations(repo, candidate_lists, fallback_cap)
        elif any(p.required and p.location == "query" for p in params):
            continue  # a required query value we have no source for
        else:
            combos = [()]
        probe = _query_probe(params)
        for combo in combos:
            bound = {p.name: value for p, value in zip(path_params, combo, strict=False)}
            # the plain object, then (if the op has optional query params) a probed variant that may
            # take a different, looser authorization path
            for query in ([{}, probe] if probe else [{}]):
                key = object_key(op.key, bound, query or None)
                if key in seen:
                    continue
                seen.add(key)
                out.append(
                    SnapshotTarget(
                        op_key=op.key,
                        object_key=key,
                        request=ApiRequest(
                            method="GET", path=op.path, path_params=bound, query=dict(query)
                        ),
                    )
                )
    return out


def capture_snapshots(
    phase: str,
    run_id: str,
    spec: Spec,
    operations: list[OperationRef],
    relations: Relations,
    repo: FieldRepo,
    executor: ApiExecutor,
    store: Store,
    *,
    auth: AuthSession | None = None,
    on_error: str = "stop",
    show_progress: bool = True,
    reraise_interrupt: bool = True,
    fallback_cap: int = 2,
) -> SnapshotResult:
    """Capture one phase's snapshots over `repo`'s objects, resumably, into `store`.

    On Ctrl-C the progress is checkpointed first, then by default the interrupt is **re-raised** so
    the caller (the run manager, a CLI) halts cleanly — every captured object is already on disk, so
    a rerun resumes. Pass `reraise_interrupt=False` to instead swallow it and return a `SnapshotResult`
    with `completed=False` (for a caller that prefers to inspect the result and continue).
    """
    targets = snapshot_targets(spec, operations, relations, repo, fallback_cap=fallback_cap)
    done = {
        snap["object_key"]
        for snap in store.get_snapshots(run_id)
        if snap["phase"] == phase and snap["status"] == "done"
    }
    pending = [t for t in targets if t.object_key not in done]
    result = SnapshotResult(targets_total=len(targets), skipped=len(targets) - len(pending))

    bar = tqdm(
        total=len(targets),
        initial=result.skipped,
        desc=f"Snapshot {phase}",
        unit="obj",
        disable=not show_progress,
    )
    stopped = False
    interrupted = False
    try:
        for target in pending:
            exec_result = executor.execute(target.request, auth)
            if exec_result.error is not None:
                store.save_snapshot(
                    run_id,
                    phase,
                    target.op_key,
                    target.object_key,
                    "failed",
                    request=target.request.path_params,
                    error=exec_result.error,
                )
                result.failed += 1
                logger.error(
                    "snapshot %s %s failed: %s", phase, target.object_key, exec_result.error
                )
                if on_error == "stop":
                    stopped = True
            else:
                store.save_snapshot(
                    run_id,
                    phase,
                    target.op_key,
                    target.object_key,
                    "done",
                    request=target.request.path_params,
                    status_code=exec_result.status_code,
                    response=exec_result.response,
                )
                result.captured += 1
            bar.update(1)
            if stopped:
                break
    except KeyboardInterrupt:
        logger.warning("interrupted — snapshot progress saved, rerun to resume")
        stopped = True
        interrupted = True
    bar.close()

    if interrupted and reraise_interrupt:
        raise KeyboardInterrupt
    result.completed = not stopped and len(done) + result.captured == len(targets)
    return result
