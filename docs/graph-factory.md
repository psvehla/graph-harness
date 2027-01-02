# Graph Factory

Graph Factory turns a natural-language brief into a **local browser application**. It builds the HTML, styles and JavaScript for the requested features, runs acceptance scenarios in Chrome and publishes a self-contained HTML file and source ZIP. It works well for tools such as a reading list, an estimator or a personal planner. The target has local storage and no remote backend, authentication service, package installation or external APIs. A requirement that needs those facilities should stop at scope review.

## Start a build

Use Python 3.10 or newer, uv, Google Chrome and a signed-in Codex CLI on PATH. The implementation was tested with Python 3.12 and Codex CLI 0.180.0-alpha.5.1. The CLI must support ephemeral sessions, structured output, disabling shell tools and the web search flag.

```sh
codex login status
uv run --locked --extra factory python -m graph_factory
```

Open [Graph Factory](http://127.0.0.1:8787/). Select **New project**, describe the application and its success conditions, then select **Start build**. To try the sample, select **Use sample brief**. For example, ask for a reading list with title and author fields, read and unread filters, editable status, deletion, counts and persistence across reloads.

The server binds to 127.0.0.1. Pass `--port` to change the port and `--root` to change the project directory. Run one server per root. One project builds at a time, with up to four concurrent work assignments. Closing the dashboard leaves the server running. Stop it with Ctrl+C.

Each assignment starts a separate Codex CLI session. Builds use the signed-in account and can take several minutes. Requirements and generated code go to the model. Keep secrets out of briefs. The researcher uses model knowledge by default. Enable web research if necessary to let that session search public sources. Review its source links and uncertainties in the Research tab.

## Follow the work

The dashboard updates once a second. Select a node to inspect its assignment. The tabs show the brief, research, versioned plans, acceptance tests, failure details and review evidence. **Replay** and the slider reconstruct the recorded event sequence. They do not call the model or rerun code. The tabs continue to show saved artifacts during replay.

```mermaid
flowchart TD
    Start --> Analyst
    Start --> Research
    Analyst --> Scope
    Research --> Scope
    Scope -->|supported| Planner
    Scope -->|unsupported| Blocked
    Planner --> Dispatch
    Dispatch -->|ready files| Developers
    Dispatch -->|first wave| QA
    Developers --> Join
    QA --> Join
    Join -->|remaining tasks| Dispatch
    Join -->|all delivered| Integrate
    Integrate --> Chrome
    Chrome -->|success| Reviewer
    Chrome -->|failure| Verifier
    Reviewer --> Verifier
    Verifier -->|approved| Release
    Verifier -->|retry| Chrome
    Verifier -->|patch| Repair
    Repair --> Integrate
    Verifier -->|replan| Planner
    Verifier -->|exhausted| Blocked
```

- The analyst produces observable acceptance criteria. A separate researcher identifies design constraints and relevant APIs.
- The planner allocates one owner per file. The factory validates filenames, unique ownership, dependencies and acyclicity. Only dependency-ready files are sent to independent developers through LangGraph `Send`. They return code as data from separate temporary directories. They never edit a shared checkout.
- An independent QA session sees the brief and interface contract before implementation. It defines browser steps with coverage references to every criterion. These scenarios stay fixed across repairs and replanning.
- The integrator orders scripts by dependency. The verifier runs Playwright against the candidate in fresh Chrome contexts, checks JavaScript errors and tests horizontal overflow at 390 pixels. An independent session reviews source, requirements and test evidence. The release gate requires both browser success and reviewer approval. This evidence does not prove every possible input or interaction.
- An agent call has a five-minute timeout and one retry. A rejected candidate gets one clean verification retry, one repair, then a replacement plan. The second plan has the same local budget and no further replan. Failures remain visible. **Build again** starts a separate project with an editable copy of the brief.

## Artifacts and recovery

Use **Launch app** to open the release and **Download ZIP** for `index.html`, the implementation files and project evidence. The bundled HTML can run independently. For stable browser storage use the same URL and browser profile. The source files rely on the wrapper in `src/graph_factory/browser.py` for the storage bridge and script order. Application data is held in browser storage, separate from the factory's SQLite checkpoints.

Each project has a directory in `.graph-factory/` containing the request, artifacts, append-only event journal and SQLite checkpoints. This directory is Git-ignored. The dashboard serves released files and metadata, with no endpoint for unverified candidates. The generated app runs in a sandboxed frame. The factory never runs generated shell commands or Python. Use the service for trusted local projects and review generated code before distributing it.

After a process failure, restart with the same root and select **Resume build**. LangGraph continues from the last saved superstep. In-flight model calls may repeat. A blocked project needs a revised brief. A system error such as a missing Chrome installation can be corrected before resuming.

## Verification

```sh
uv run --locked --extra dev --extra factory python -m pytest -q
```

The automated graph tests use deterministic agent responses and require no paid calls. For a live test, submit the sample and inspect the acceptance checks, reviewer evidence and the launched app.

To include the Chrome submission and checkbox regression tests, run the following command on a machine with local browser and loopback access.

```sh
FACTORY_BROWSER_TESTS=1 uv run --locked --extra dev --extra factory python -m pytest -q
```
