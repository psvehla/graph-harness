# Why the Loop Breaks

**The agent loop is a scheduler with exactly one ready unit and an opaque LLM picking it — and that design has three structural failure modes no context window can patch.**

The dominant agent architecture is a `while` loop: one model reads an ever-growing transcript and decides the next step. It works in demos and rots in production. The rot isn't a prompt problem or a model problem — it's baked into the shape. Here's where it cracks.

### Dependencies are implicit, so nothing enforces order
Step 7 needed the auth token from step 3, but the only thing linking them is that step 3 happened to appear earlier in the transcript. There's no edge, no contract, no typed handoff — just proximity and hope. When compaction drops step 3, or the model skims past it, step 7 silently runs on stale or missing state. You can't see the dependency because it was never written down; it lived in the model's attention for one turn and then evaporated.

### Recovery loops are unbounded
When a step fails, the loop's only move is to feed the error back and try again. Nothing counts the attempts. Nothing escalates to a different node with different authority. The agent retries the same doomed `npm install`, burns tokens re-reading its own failures, and either wedges or "recovers" by quietly redefining the goal. There's no structural budget because there's no structure — retry is just another turn.

### Execution history is mutable and opaque
The transcript is both your logs and your working memory, and it gets truncated, summarized, and rewritten as you go. So you can't replay a run, can't diff two runs, can't point at the frame where it went wrong. Debugging becomes archaeology on a document that edited itself.

A bigger context window makes each failure slower and more expensive to reach. It changes none of the three. The fix is structural: model the work as a graph — nodes do work, edges route with explicit authority, state is typed and flows along edges. Dependencies become edges you can inspect, retries become bounded transitions, history becomes a replayable DAG.

> **In practice:** In your CLAUDE.md, stop writing "do X, then Y, then Z" as one blob. Name each step's required inputs and its success check as an explicit precondition, so a fresh session can tell what must already be true before it runs — the first move from loop engineering to graph engineering.
