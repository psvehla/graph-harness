"""Data-only checkpoints for the synchronous LangGraph harness."""
import json
from dataclasses import dataclass
from typing import Callable, Iterator, Optional

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command, Interrupt

from .executor import ExecContext, RunReport, _with_patched_node
from .langgraph_executor import _Live, _Workflow
from .plan import Plan
from .recovery import RecoveryLayer
from .states import NodeState, Outcome, RecoveryAction, RecoveryState
from .trace import Event, Trace


@dataclass(frozen=True)
class Checkpoint:
    report: RunReport
    checkpoint_id: str
    next: tuple[str, ...]
    interrupts: tuple[Interrupt, ...]

    @property
    def finished(self) -> bool:
        return not self.next and not self.interrupts


class _Context(ExecContext):
    """Each Send gets a snapshot. Only explicit put() writes cross the join."""

    def __init__(self, store, outputs):
        super().__init__()
        self._store = store
        self.outputs = outputs
        self.writes = {}

    def put(self, key, value):
        super().put(key, value)
        self.writes[key] = value


def _encode(data):
    # Reject silent conversions (e.g. integer dict keys and tuples).
    encoded = json.dumps(data, allow_nan=False)
    if json.loads(encoded) != data:
        raise TypeError("Durable runs require JSON data with string object keys")
    return encoded


def _signature(plan):
    return {"id": plan.id, "version": plan.version,
            "edges": [list(edge) for edge in plan.edges],
            "nodes": [[v, cfg.name, cfg.retry_limit, cfg.side_effect.name,
                       cfg.contract is not None, cfg.patch is not None]
                      for v, cfg in plan.nodes.items()]}


class _CheckpointWorkflow(_Workflow):
    def __init__(self, executor, plan, resolver, revision):
        super().__init__(executor)
        self.plans = {(plan.id, plan.version): plan}
        self.patched = {}
        self.resolver = resolver
        self.policy = [1, revision, executor.max_replans, executor.allow_parallel_external]

    def pack(self, live):
        run, recovery = live.report, live.recovery
        plan = run.plan
        key = (plan.id, plan.version)
        if key not in self.plans:
            self.plans[key] = plan
        base = self.plans[key]
        for v, stage in recovery.recovery_state.items():
            if stage is RecoveryState.PATCHED:
                self.patched[key, v] = plan.nodes[v]
        return _encode({
            "policy": self.policy, "plan": _signature(base),
            "state": {k: v.value for k, v in run.state.items()},
            "retries": recovery.retries,
            "recovery": {k: v.value for k, v in recovery.recovery_state.items()},
            "store": run.context._store, "outputs": run.context.outputs,
            "trace": run.trace.to_json(), "replans": run.replans,
        })

    def _resolve(self, signature):
        key = (signature["id"], signature["version"])
        if key not in self.plans:
            if not self.resolver:
                raise ValueError(f"Supply plan_resolver for saved plan {key!r}")
            self.plans[key] = self.resolver(*key)
        base = self.plans[key]
        if _signature(base) != signature:
            raise ValueError("Plan does not match checkpoint")
        return base

    def unpack(self, value):
        data = json.loads(value)
        if data["policy"] != self.policy:
            raise ValueError("Checkpoint format, revision or executor policy changed")
        base = self._resolve(data["plan"])
        recovery = RecoveryLayer(dict(base.nodes))
        recovery.retries = data["retries"]
        recovery.recovery_state = {k: RecoveryState(v) for k, v in data["recovery"].items()}
        plan = base
        for v, stage in recovery.recovery_state.items():
            if stage is RecoveryState.PATCHED and base.nodes[v].patch:
                key = ((base.id, base.version), v)
                if key not in self.patched:
                    self.patched[key] = recovery.patched_config(v)
                plan = _with_patched_node(plan, v, self.patched[key])
        trace = Trace()
        for e in data["trace"]:
            trace.record(plan_version=e["plan_version"], node=e["node"],
                         frm=NodeState(e["from"]), to=NodeState(e["to"]),
                         outcome=Outcome(e["outcome"]) if e["outcome"] else None,
                         recovery=RecoveryAction(e["recovery"]) if e["recovery"] else None,
                         reason=e["reason"])
        ctx = _Context(data["store"], data["outputs"])
        state = {k: NodeState(v) for k, v in data["state"].items()}
        return _Live(RunReport(plan, state, trace, ctx, data["replans"]), recovery)

    def worker_result(self, item, context):
        item["writes"] = context.writes
        _encode(item)
        return item


_MISSING = object()


class DurableThread:
    """One logical run. Use one active driver per thread ID and a persistent saver."""

    def __init__(self, executor, plan: Plan, thread_id: str, checkpointer: BaseCheckpointSaver,
                 *, revision: str = "1", plan_resolver: Optional[Callable[[str, int], Plan]] = None,
                 on_event: Optional[Callable[[Event], None]] = None,
                 callbacks=None, interrupt_before=(), interrupt_after=()):
        if not thread_id or not isinstance(thread_id, str) or not checkpointer:
            raise ValueError("A nonempty thread ID and checkpointer are required")
        self._plan = plan
        self._on_event = on_event
        self._saver = checkpointer
        self._workflow = _CheckpointWorkflow(executor, plan, plan_resolver, revision)
        self._graph = self._workflow.compile(checkpointer=checkpointer,
                                             interrupt_before=list(interrupt_before),
                                             interrupt_after=list(interrupt_after))
        self._config = {**self._workflow.config(), "configurable": {"thread_id": thread_id}}

        if callbacks is not None:
            self._config["callbacks"] = callbacks

    def _checkpoint(self, snapshot):
        report = self._workflow.unpack(snapshot.values["run"]).report
        # If the process died after task writes but before the superstep
        # checkpoint, LangGraph can have tasks to commit with an empty next.
        pending = snapshot.next or tuple(t.name for t in snapshot.tasks)
        return Checkpoint(report, snapshot.config["configurable"]["checkpoint_id"],
                          pending, snapshot.interrupts)

    def status(self) -> Checkpoint:
        snapshot = self._graph.get_state(self._config)
        if "run" not in snapshot.values:
            # A crash may leave only LangGraph's original input checkpoint.
            if snapshot.next == ("__start__",):
                saved = self._saver.get_tuple(self._config)
                initial = saved.checkpoint["channel_values"]["__start__"]
                report = self._workflow.unpack(initial["run"]).report
                return Checkpoint(report, saved.checkpoint["id"], snapshot.next, ())
            raise LookupError("No saved run for this thread")
        return self._checkpoint(snapshot)

    def history(self) -> Iterator[Checkpoint]:
        """Newest first, excluding the empty pre-input checkpoint."""
        for snapshot in self._graph.get_state_history(self._config):
            if "run" in snapshot.values:
                yield self._checkpoint(snapshot)

    def start(self, context: Optional[ExecContext] = None) -> Checkpoint:
        if self._saver.get_tuple(self._config) is not None:
            raise ValueError("Thread already exists. Resume it or choose another ID")
        initial = self._workflow.initial(self._plan, context)
        return self._drive(initial, 0)

    def _drive(self, command, seen):
        if self._on_event is None:
            self._graph.invoke(command, self._config, durability="sync")
        else:
            for update in self._graph.stream(command, self._config, stream_mode="updates",
                                             durability="sync"):
                for change in update.values():
                    if isinstance(change, dict) and "run" in change:
                        events = self._workflow.unpack(change["run"]).report.trace.events
                        for event in events[seen:]:
                            self._on_event(event)
                        seen = len(events)
        return self.status()

    def resume(self, value=_MISSING) -> Checkpoint:
        """Resume a crash/breakpoint with no argument, or answer interrupt() by ID."""
        current = self.status()
        if current.interrupts:
            if value is _MISSING or value is None:
                raise ValueError("Pending interrupts require a resume value")
            if len(current.interrupts) > 1:
                ids = {i.id for i in current.interrupts}
                if not isinstance(value, dict) or set(value) != ids:
                    raise ValueError("Provide one response per interrupt ID")
            command = Command(resume=value)
        elif value is not _MISSING:
            raise ValueError("No interrupt awaiting a response")
        elif current.finished:
            return current
        else:
            command = None
        return self._drive(command, len(current.report.trace.events))
