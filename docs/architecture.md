# Jarvis architecture

Jarvis uses a layered, dependency-inward design. The CLI is an adapter, not part of the agent core.

```text
UI (CLI and local FastAPI/web UI)
  -> Application composition / event bus
    -> Agent runtime
      -> Planner -> Model provider
      -> Tool registry -> Tools
      -> Permission manager
      -> Conversation + working memory
      -> SQLite storage (persistent memory + task snapshots + schedules)
```

- **UI:** `jarvis.ui` contains the CLI and a loopback-only FastAPI/static-web adapter. Browser-native voice is strictly a UI capability.
- **Application:** `factory` composes concrete implementations; `EventBus` publishes internal lifecycle events.
- **Agent:** `AgentRuntime` owns task context, transitions, observation, and error reporting. `AgentRouter` selects a bounded specialist profile before planning; the central permission boundary remains shared.
- **Planning/model:** `Planner` depends only on `ModelProvider`. A no-key `RuleBasedProvider` makes the CLI usable offline; `OpenAICompatibleProvider` is a real Chat Completions adapter.
- **Tools/security:** each tool declares a Pydantic input model, permission level, and structured result. File tools reject paths outside the workspace. Permission decisions happen centrally before execution.
- **Memory/storage:** short-term memory is in process. SQLite implements replaceable persistent key/value memory (including search and deletion), queryable durable task snapshots, and persisted recurring-job definitions.
- **Background service:** `BackgroundTaskService` runs local commands in bounded worker threads and polls persisted schedules. Scheduled jobs never receive implicit confirmation.

The next UI should call the same runtime through a local API adapter. Voice, scheduling, background jobs, and specialist agents belong in separate adapters/services rather than the runtime loop.
# API contract

The local server exposes `GET /health`, `POST /chat`, `GET /tools`, `GET|POST /memory`, and `WebSocket /ws` for a future desktop UI. `POST /chat` accepts `{ "command": "...", "confirmation_granted": false }`. The WebSocket accepts the same payload and emits upper-case lifecycle events, followed by `RESULT`. All tool calls are planned first, permission checked centrally, executed by the backend, and independently verified by the tool before completion is reported.
