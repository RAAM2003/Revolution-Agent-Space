# Revolution Agent Space

Local-first agent workspace. PostgreSQL stores structured accounts, sessions, agent metadata, and run indexes. Each agent's instructions, graph, todos, event log, and artifacts are kept as files under `.data/users/<user-id>/agents/<agent-id>/`. Celery workers consume long-running executions from Redis so multiple agents can run at once.

## Start the full stack with Docker

1. Copy `env.example` to `.env` if needed. Set a private `APP_SECRET_KEY`.
2. Start the inference stack first so its shared Docker network exists. See [the inference Docker instructions](../localinference1.0/inference-engine-/README.md#run-the-api-worker-and-redis-in-docker). Set inference `APP_ENV=production`, sign in to it, create a service key in the account menu, and put that key in Revolution's `INFERENCE_API_KEY` setting.
3. From this project directory, run:

   ```sh
   docker compose up -d --build
   docker compose ps
   ```

Compose starts PostgreSQL, Redis, runs Alembic migrations, then starts the web app and Celery worker. Open http://localhost:8001 in your browser. Follow logs with `docker compose logs -f web worker`. pgAdmin is optional: start it with `docker compose --profile tools up -d pgadmin` (http://localhost:5050, login `admin@local.test` / `admin`).

This local setup publishes the web app on port 8001 and Redis on port 6380. Set `APP_PORT` in `.env` if port 8001 is occupied. PostgreSQL stores accounts, sessions, agent metadata, and run indexes; agent files and event logs persist in `.data`, and Compose Redis has an append-only volume. Keep provider API keys private; they are stored with the local agent and are never returned by the API.

New agents use the local inference service by default. The Revolution worker reaches it as `http://inference-api:8000` over the shared `local-inference` Docker network. Agent execution streams `POST /v1/chat/completions` tokens into the run activity feed. The inference service's own Celery worker is used for its `/v1/jobs` endpoint, but Revolution agent runs do not depend on it.

## Run the app on the host for development

For host-based development, follow [to_run/README.md](to_run/README.md). That workflow starts the web app and worker in separate terminals and connects them to the Docker PostgreSQL and Redis services.

Custom tools are reusable prompt instructions you define and attach to an agent. The selected instructions are added to each model request. They do not execute code, call arbitrary URLs, or cause external side effects; executable tools should be added later behind explicit permissions and sandboxing.

Prisma schema is included for compatible tooling and schema inspection. Alembic is the migration runner used by the Python app.

## Application layout

```text
src/revolution_agent_space/
├── main.py
├── core/             # Settings, security, database, storage and Celery config
├── middleware/       # Reserved for app-wide middleware
├── routes/           # FastAPI routers and request dependencies
├── controllers/      # HTTP-facing auth controller
├── services/         # Auth, execution graph and agent execution services
├── repositories/     # Database access, including user repository
├── models/           # Pydantic API models and SQLAlchemy records
└── static/           # Browser UI
```
