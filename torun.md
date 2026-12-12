# Run Revolution Agent Space on this Mac

Run the commands below from the project folder:

```bash
cd "/Users/raam./Desktop/projects/revolution agent space"
```

## One-time setup

### 1. Create `.env` if it does not exist

This command preserves an existing `.env`:

```bash
test -f .env || cp .env.example .env
```

Open `.env` in an editor and replace `APP_SECRET_KEY=replace-with-a-long-random-secret` with a private random value. You can leave model settings blank if you plan to enter your provider key when creating an agent.

### 2. Start Docker Desktop

Open Docker Desktop from Applications and wait until its engine is running. Add Docker Desktop's bundled CLI tools to this terminal's PATH. This makes both `docker` and its credential helper discoverable:

```bash
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
command -v docker
command -v docker-credential-desktop
```

Both `command -v` lines should print paths. Then start PostgreSQL and Redis:

```bash
docker compose up -d db redis
docker compose ps
```

Wait for PostgreSQL to report `healthy` in `docker compose ps` before running Alembic. If the credential-helper error remains, check that `/Applications/Docker.app/Contents/Resources/bin/docker-credential-desktop` exists and restart Docker Desktop.

### 3. Create the Python environment and install the project

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

Run the database migrations:

```bash
alembic upgrade head
```

## Start the app

Keep each process running in its own Terminal tab/window. Activate `.venv` in each terminal.

### Terminal 1: Web app

```bash
cd "/Users/raam./Desktop/projects/revolution agent space"
source .venv/bin/activate
uvicorn revolution_agent_space.main:app --app-dir src --reload
```

### Terminal 2: Background worker

```bash
cd "/Users/raam./Desktop/projects/revolution agent space"
source .venv/bin/activate
celery -A revolution_agent_space.core.queue.celery worker --loglevel=info
```

### Open the website

Visit [http://localhost:8000](http://localhost:8000) and create an account. Keep both Terminal 1 and Terminal 2 running while using the app. To stop either process, press **Ctrl+C** in its terminal.

## Optional: pgAdmin

If you want the PostgreSQL visual interface, start it with:

```bash
/Applications/Docker.app/Contents/Resources/bin/docker compose up -d pgadmin
```

Then visit [http://localhost:5050](http://localhost:5050). Sign in with `admin@local.test` and password `admin`. In pgAdmin, register a server with host `db`, port `5432`, database `revolution`, username `revolution`, and password `localdev`.

## Common checks

- If Docker reports it cannot connect, open Docker Desktop and wait for the engine to finish starting.
- In a new terminal, export Docker's CLI path again: `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"`.
- Check the containers with `docker compose ps`.
- If Celery cannot connect to Redis, make sure the `redis` container is running and `.env` has `REDIS_URL=redis://localhost:6379/0`.
- If the web app cannot connect to PostgreSQL, make sure the `db` container is running and `.env` has `DATABASE_URL=postgresql+psycopg://revolution:localdev@localhost:5432/revolution`.
