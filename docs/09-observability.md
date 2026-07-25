# Replay, Not Archaeology

**A graph run is a recording you can scrub; a loop transcript is a crime scene you have to excavate.**

When a single-loop agent fails, you get a wall of text and a guess. You grep the transcript, reconstruct what the model "must have been thinking," and hope you found the real cause. A graph gives you something better: every node has a typed input and output, every edge carries a reason it fired, and the whole run is a DAG you can diff, snapshot, and replay from any point.

### Type the boundaries, not the vibes
Debuggability comes from typed edges, not verbose logs. If a node's output must satisfy `PlanV2`, a malformed plan fails *at the node boundary* with a decodable error, not three steps later as mysterious downstream nonsense. The type is the assertion, and it fires exactly where the fault is.

### Record the edge, not just the node
Log *why* routing happened: which edge was taken, which predicate matched, what state it carried. "Chose edge `retry→escalate` because `attempts >= 3`" tells you more than a hundred lines of chain-of-thought. Reasons make the graph auditable; prose makes it re-litigable.

### Replay from a node, not from zero
Because state flows along edges as immutable snapshots, you can re-run node 7 with node 6's exact output — no re-execution of the whole run, no nondeterministic drift upstream. Bug reports become "replay this snapshot," not "it happened once, good luck."

### Ground the evaluator on structure
Judge on graph facts, not tone. "Edge not found from node `verify`" or "output failed `InvoiceV1`" are objective, reproducible verdicts. An evaluator scoring "did this sound confident?" drifts toward leniency over a long run; one asserting on edges and types does not.

> **In practice:** In `CLAUDE.md`, require every subagent handoff to emit a typed result object plus a one-line reason, and log both to a `run/edges.jsonl` — so any failure is replayed from a snapshot, never reconstructed from a transcript.
