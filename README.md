# Revolution Agent Space

Local-first agent workspace. PostgreSQL stores structured accounts, sessions, agent metadata, and run indexes. Each agent's instructions, graph, todos, event log, and artifacts are kept as files under `.data/users/<user-id>/agents/<agent-id>/`. Celery workers consume long-running executions from Redis so multiple agents can run at once.

## Start locally

1. `cp .env.example .env` and set `APP_SECRET_KEY` plus any model provider settings.
2. `docker compose up -d db redis pgadmin` (pgAdmin: http://localhost:5050, login `admin@local.test` / `admin`).
3. `pip install -e .`
4. `alembic upgrade head`
5. In separate terminals run `uvicorn revolution_agent_space.main:app --app-dir src --reload` and `celery -A revolution_agent_space.core.queue.celery worker --loglevel=info`.

Open http://localhost:8000. Register, create an agent, review and edit its proposed todo list, then start its run. Keep provider API keys private; they are stored in the local agent JSON file and are never returned by the API.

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
