# Parallelism by Construction

**A loop runs one node at a time because it can only hold one "next step"; a graph runs every independent node at once because independence is written into its edges.**

The Agent Loop is a single-ready-unit scheduler: no matter how many steps are actually independent, exactly one runs while an LLM picks the next. A graph makes independence explicit — nodes with no edge between them have no ordering constraint, so the harness can launch them together and join their typed outputs downstream. Parallelism stops being a clever trick and becomes a structural fact you get for free.

### Fan out on worktrees, not threads
Give each parallel node its own `git worktree` off the same repo — separate working directory, separate branch, shared object store. Three nodes editing three modules never touch each other's files, so there are no mid-run merge conflicts and no lock contention. The join node merges branches (or cherry-picks) when the fan-out completes, and conflicts surface once, at a defined boundary, instead of randomly during execution.

### Only fan out true independents
The win is real only when nodes share no mutable state. If two nodes both edit `schema.sql`, you don't have two nodes — you have one node with a hidden edge. Draw that edge and sequence them. The failure mode is silent write interleaving that corrupts state and can't be replayed; the fix is making the dependency a first-class edge instead of a coincidence of timing.

### Join deliberately, with a typed contract
A join node should declare what it expects from each upstream branch — tests green, a diff, a summary — and fail loudly if a branch returns garbage. Decide the policy up front: all-must-pass, first-to-finish, or quorum. Bound each branch with its own timeout so one hung node can't stall the barrier.

### Fan-out width is a budget
Every parallel node is a full context and real spend. Width multiplies cost and API-rate pressure, not just speed. Cap concurrency and let the scheduler drain a queue rather than launching forty nodes at once.

> **In practice:** In CLAUDE.md, add a rule: "For independent subtasks, spawn each in its own `git worktree` on a fresh branch, then merge at a single join step — never edit shared files in parallel."
