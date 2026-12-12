# Revolution Agent Space

Local-first agent workspace. PostgreSQL stores structured accounts, sessions, agent metadata, and run indexes. Each agent's instructions, graph, todos, event log, and artifacts are kept as files under `.data/users/<user-id>/agents/<agent-id>/`. Celery workers consume long-running executions from Redis so multiple agents can run at once.

## Start locally

1. `cp env.example .env` and set `APP_SECRET_KEY` plus any model provider settings.
2. `docker compose up -d db redis pgadmin` (pgAdmin: http://localhost:5050, login `admin@local.test` / `admin`).
3. `pip install -e .`
4. `alembic upgrade head`
5. In separate terminals run `./to_run/web.sh` and `./to_run/worker.sh`.

Open http://localhost:8001. This local setup uses port 8001 for the web app and host port 6380 for its Redis container. Register, create an agent, review and edit its proposed todo list, then start its run. Keep provider API keys private; they are stored in the local agent JSON file and are never returned by the API.

New agents use the local inference service by default: `INFERENCE_BASE_URL=http://127.0.0.1:8000` and `INFERENCE_MODEL=llama-3.2-3b-instruct`. Agent execution submits `POST /v1/jobs` and polls the job status, so the inference service's own Celery worker runs its `inference.chat` task. Keep that service API and its Celery worker running; the inference service uses its Redis on 6379, while this app's worker queue uses Redis on 6380.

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
