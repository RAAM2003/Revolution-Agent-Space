# Run locally

## Start web and worker automatically in Docker

Start the inference-engine Compose stack first so the shared `local-inference`
network exists. Set the inference API to production mode, sign in, and create
an expiring key from its account menu. Put that key in Revolution's
`INFERENCE_API_KEY` setting. Then, from the Revolution project root:

```bash
test -f .env || cp env.example .env
docker compose up -d --build
docker compose ps
```

This starts PostgreSQL and Redis, applies migrations, and starts both the web
app and Celery worker. Open **http://localhost:8001**. View service output with
`docker compose logs -f web worker`. pgAdmin is optional: run
`docker compose --profile tools up -d pgadmin` to start it on port 5050.

To stop the stack without deleting its databases or files, run
`docker compose down`. The app's worker joins the inference Docker network and
uses `http://inference-api:8000`.

## Run the web app and worker directly on the host

The steps below are for host-based development. They start web and worker in
separate terminals; use the Docker workflow above when you want them to start
together automatically.

This setup avoids the host ports you said are already occupied: the app listens
on **8001**, and the project's Redis container is published on **6380** (Redis
still listens on 6379 inside Docker). Celery uses database 0 on that separate
Redis endpoint.

## One-time setup

From the repository root:

```bash
test -f .env || cp env.example .env
```

In `.env`, set a private `APP_SECRET_KEY`, and make sure this line is present:

```dotenv
REDIS_URL=redis://localhost:6380/0
```

Configure the inference service connection and model as well. For a host-run
Revolution worker, use `http://127.0.0.1:8000`; for the Compose worker, Compose
sets `http://inference-api:8000`. Use the generated expiring key:

```dotenv
INFERENCE_BASE_URL=http://127.0.0.1:8000
INFERENCE_MODEL=llama-3.2-3b-instruct
INFERENCE_MAX_TOKENS=1024
INFERENCE_JOB_TIMEOUT_SECONDS=900
INFERENCE_API_KEY=your-generated-service-key
```

Start Docker Desktop, then run:

```bash
docker compose up -d db redis
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
alembic upgrade head
```

## Start the app

Open two terminals in the repository root, activate `.venv` in each, then run
one command per terminal:

```bash
./to_run/web.sh
```

```bash
./to_run/worker.sh
```

Open **http://localhost:8001**. Leave both processes and the Docker services
running while using the app. Stop a process with **Ctrl+C**.

## Inference service

Keep the inference service API available at `http://127.0.0.1:8000`.
Revolution agent runs stream directly from its
`/v1/chat/completions` endpoint. This app's worker uses Redis at
`localhost:6380` to queue agent runs. The inference service's own Celery worker
is needed only for clients that submit jobs to its separate `/v1/jobs` endpoint.
Set `INFERENCE_API_KEY` to the generated service key. `INFERENCE_AUTH_COOKIE`
remains supported for older setups, but the expiring key is preferred.

Custom tools created in this app are reusable prompt instructions. They shape
model responses but do not run uploaded code or make external API calls.

## Check services

```bash
docker compose ps
```

If Redis fails to start, verify the host port 6380 is free. If PostgreSQL fails,
verify port 5432 is free. You can override the web port by running
`APP_PORT=8002 ./to_run/web.sh`; set `REDIS_URL` in `.env` to another free host
port and update the Redis mapping in `docker-compose.yml` to match.
