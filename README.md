# Jarvis

Jarvis is a desktop-first personal AI assistant foundation. It provides a working safe text CLI and a local web UI: it receives a command, asks a model provider for a tool-grounded plan, authorizes each action, executes it, observes the result, records task state, and reports the outcome.

The desktop UI is a local FastAPI-backed web interface. It is Windows-friendly because it separates presentation from the local Python runtime and can later be packaged in a desktop shell without rewriting the agent core.

## What works now

- Text CLI with interactive and one-shot command modes.
- Phase 2 Playwright browser agent for web navigation, DOM element detection, clicking, typing, page reading, link extraction, tab management, and screenshots.
- Offline deterministic planning (`rule_based`) for calculator, file read/write, directory listing, terminal execution, browser operations, and web search selection.
- Configurable real OpenAI Chat-Completions-compatible model provider.
- Registry-based tools with Pydantic input validation and structured results.
- Workspace-constrained file access; overwrite, nontrivial shell commands, and dangerous shell patterns require explicit consent.
- In-memory conversation/working memory plus SQLite long-term memory, search/delete support, and queryable persisted task history.
- Local FastAPI API and responsive browser UI, bound to loopback by default.
- Browser-native speech input/output where supported by the user’s browser.
- Specialist-agent routing for filesystem, research, system, and general task policies.
- Persistent, interval-based safe background jobs with cancellation.
- Internal lifecycle events and no-secret structured logging foundation.

## Install

Requires Python 3.11+.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Configure a model

Copy `.env.example` to `.env`, then edit it. Never commit `.env`.

The default `JARVIS_MODEL_PROVIDER=rule_based` runs without a network or API key. It supports these direct commands:

```text
calculate 4 * (7 + 2)
list
read README.md
write notes/today.txt :: buy milk
search current weather in Delhi
```

To use a compatible remote or local model endpoint:

```dotenv
JARVIS_MODEL_PROVIDER=openai_compatible
JARVIS_MODEL_NAME=gpt-4.1-mini
JARVIS_OPENAI_BASE_URL=https://api.openai.com/v1
JARVIS_OPENAI_API_KEY=your_key_here
```

`openai_compatible` calls `POST /chat/completions` with JSON-mode planning. For a local compatible model, point `JARVIS_OPENAI_BASE_URL` at that service; its API key can be blank when that service does not require one.

Web search is deliberately disabled until a real JSON endpoint is configured. Set `JARVIS_WEB_SEARCH_ENDPOINT` and, when required, `JARVIS_WEB_SEARCH_API_KEY`; Jarvis sends `q` and `count` query parameters and optional bearer authentication. This avoids presenting an unconfigured external integration as working.

## Run

```powershell
jarvis "calculate 21 * 2"
jarvis
jarvis --tasks
jarvis-server
```

Within interactive mode, `exit` or `quit` closes Jarvis. Files are constrained to `JARVIS_WORKSPACE_ROOT` (the current directory by default). Commands such as `dir` are treated as safe; arbitrary shell commands prompt before running; deletion-like patterns prompt as dangerous actions.

## Persistent memory and task history

Phase 2 stores its SQLite database at `JARVIS_DATA_DIR/jarvis.sqlite3` (by default, `./data/jarvis.sqlite3`). It is local to this Jarvis installation and is never sent to a model provider automatically.

Interactive mode supports explicit long-term-memory commands:

```text
:remember profile.name :: Ada
:recall profile.name
:memories ada
:forget profile.name
:tasks
:task TASK_ID
```

Use `jarvis --tasks` to view the latest durable task records without entering interactive mode.

## Local web UI, voice, and API

Start the local application:

```powershell
jarvis-server
```

Then open `http://127.0.0.1:8765`. This server binds to loopback by default; configure `JARVIS_SERVER_HOST` and `JARVIS_SERVER_PORT` only if you deliberately need a different local binding.

The UI includes a confirmation checkbox. Checking it is an explicit approval for permission-required actions in that submitted command. Unchecked actions that need confirmation are cancelled. Voice input/output uses the browser’s Web Speech APIs; support is browser- and OS-dependent, and the UI reports unsupported recognition instead of faking it.

The API exposes `/api/runs`, `/api/tasks`, `/api/memories`, and `/api/schedules`. It is intended for the local UI; it has no authentication and must not be exposed on a network interface without adding an authentication layer.

## Specialist agents and scheduling

Specialist routing selects one bounded policy for each task: filesystem, research, system, or general. All specialists share the same tool registry and central permission manager, so routing never grants extra privileges.

The web UI can create recurring schedules with a 10-second minimum interval. Job definitions persist in SQLite and resume when the server restarts. Scheduled commands do not receive automatic confirmation, so a permission-required or dangerous scheduled action is cancelled and recorded rather than executed.

## Test and quality checks

```powershell
pytest
ruff check .
mypy src
```

## Architecture

See [architecture documentation](docs/architecture.md). The source follows the architectural boundaries directly:

```text
src/jarvis/
  ui/              CLI adapter
  application/     composition and internal events
  agents/          task runtime
  planning/        plan validation/orchestration
  tools/           registry and concrete tools
  models/          LLM provider interface/adapters
  memory/          short-term and persistent-memory interface
  storage/         SQLite implementation
  security/        permission policy
  domain/          task, plan, event, and state models
```

## Not implemented yet

Remaining future work: semantic/vector memory, native OS voice services, multi-agent delegation, richer replanning/recovery, calendar/email integrations, authenticated remote access, and desktop packaging. The planner supports multi-step plans from compatible models, while the offline provider intentionally creates one deterministic step per direct command.
# Running the core agent

Install with `python -m pip install -e ".[dev]"`, copy `.env.example` to `.env`, then run `jarvis-server`. The server defaults to `http://127.0.0.1:8765`; its future-desktop API is documented in `docs/architecture.md`.

For an offline first run keep `JARVIS_MODEL_PROVIDER=rule_based`. To use local Ollama, set `JARVIS_MODEL_PROVIDER=ollama`, choose `JARVIS_MODEL_NAME` (for example `qwen2.5:7b`), and ensure `JARVIS_OLLAMA_BASE_URL` points to the local Ollama service.
