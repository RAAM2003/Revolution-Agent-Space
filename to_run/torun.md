Docker Desktop isn’t running, so the PostgreSQL container never started. That’s why `alembic upgrade head` can’t connect to `localhost:5432`.

1. Open **Docker Desktop** and wait until it says it’s running.
2. In the project terminal, run:

```bash
docker compose up -d db redis
docker compose ps
```

Wait for `db` to show **healthy**, then run:

```bash
alembic upgrade head
```

After that, use two terminals to start `./to_run/web.sh` and `./to_run/worker.sh`. Open **http://localhost:8001**.

If Docker Desktop isn’t installed, install and open it first; these project commands depend on Docker to provide PostgreSQL and Redis.