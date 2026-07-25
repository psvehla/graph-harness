#!/usr/bin/env bash
# graph-harness installer — model your agent as a graph, not a loop.
# usage:  curl -fsSL https://raw.githubusercontent.com/Graite0x/graph-harness/main/install.sh | bash
set -euo pipefail
RAW="https://raw.githubusercontent.com/Graite0x/graph-harness/main"
DEST="${1:-./.graph-harness}"
DOCS=(01-why-the-loop-breaks 02-loop-is-a-scheduler 03-the-graph 04-nodes 05-edges \
      06-shared-state 07-bounded-recovery 08-parallelism 09-observability 10-migrating)
echo "→ installing graph-harness into ${DEST}/"
mkdir -p "${DEST}"
for d in "${DOCS[@]}"; do curl -fsSL "${RAW}/docs/${d}.md" -o "${DEST}/${d}.md"; done
LINE="Before building any agent, read ${DEST} — model the work as a graph, not a loop."
if [ -f CLAUDE.md ] && grep -qF "${DEST}" CLAUDE.md; then echo "→ CLAUDE.md already references it, skipping";
else printf '\n%s\n' "${LINE}" >> CLAUDE.md; echo "→ added the line to CLAUDE.md"; fi
echo "✓ done. open ${DEST}/01-why-the-loop-breaks.md to start."
