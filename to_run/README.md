# Run locally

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

Configure the inference service connection and model as well:

```dotenv
INFERENCE_BASE_URL=http://127.0.0.1:8000
INFERENCE_MODEL=llama-3.2-3b-instruct
INFERENCE_MAX_TOKENS=1024
INFERENCE_JOB_TIMEOUT_SECONDS=900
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

Keep the inference service API available at `http://127.0.0.1:8000` and its
Celery worker running on its Redis at `localhost:6379`. From the inference
service's project directory (where `app.celery_app` is importable), start its
worker with:

```bash
celery -A app.celery_app:celery_app worker --loglevel=info --concurrency=1 -Q celery,mail
```

Its `/v1/jobs` endpoint queues each agent task to `inference.chat`. This app's
separate worker uses Redis at `localhost:6380` only to queue agent runs. The
inference service must be running in its local development mode for
unauthenticated localhost requests, or set `INFERENCE_AUTH_COOKIE` to a valid
session Cookie header value if its API requires authentication.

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
