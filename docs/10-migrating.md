# Migrating a Loop to a Graph

**You don't rewrite the loop — you promote it, one seam at a time, until the graph is all that's left.**

Migration scares people because they imagine a big-bang rewrite. It isn't. A loop is already a graph with one node and a self-edge; every step below just makes an implicit structure explicit. You can stop at any point and still have a working agent — each move buys inspectability on its own.

### Name the units of work

Before touching anything, read a few real transcripts and mark where the agent changes *jobs*: plan, fetch, write, verify, decide. Those boundaries are your nodes. If you can't name a unit in a short phrase, it's two units. Don't invent nodes the loop never actually performed — migrate observed behavior, not aspiration.

### Cut the self-edge into handoffs

Turn each "then the model decides what's next" into an explicit edge. The edge is where you encode routing: who is allowed to call whom, in what order, how often. The instant a handoff is a named edge instead of a prompt sentence, the dependency stops being implicit and starts being something you can log, assert, and replay.

### Move the context onto edges as typed state

The growing window is the disease. Replace it with a small typed payload that flows node-to-node: what this node needs, nothing it doesn't. Downstream nodes stop re-deriving intent from 40k tokens of history, and drift dies with the window.

### Add a bounded recovery edge and a verify node

Give failures a real edge with a retry cap and a fallback target — no more unbounded "try again" spirals. Then split checking out of doing: a dedicated verify node that reads state and routes pass/fail. That single split is where most premature-victory bugs go to die.

> **In practice:** In CLAUDE.md, list your loop's 4-5 recurring job types as named nodes and write the allowed handoffs between them as an explicit edge table — ship that before writing any orchestration code.
