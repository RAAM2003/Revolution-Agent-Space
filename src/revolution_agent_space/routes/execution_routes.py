import asyncio
import json
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from revolution_agent_space.core import storage
from revolution_agent_space.core.database import SessionLocal
from revolution_agent_space.core.queue import execute_agent
from revolution_agent_space.core.security import decode_access_token
from revolution_agent_space.models.db import Execution
from revolution_agent_space.models.schemas import PlanUpdate
from revolution_agent_space.routes.deps import get_current_user

router = APIRouter(prefix="/api/agents/{agent_id}/runs", tags=["executions"])


def build_todos(instruction: str) -> list[dict]:
    parts = [line.strip(" -*\t") for line in instruction.splitlines() if line.strip()]
    if len(parts) == 1:
        sentence = parts[0].rstrip(".!?")
        parts = [f"Understand the goal: {sentence}", f"Carry out the requested work for: {sentence}",
                 "Review the result and save a concise summary artifact"]
    return [{"id": str(uuid.uuid4()), "text": text, "done": False} for text in parts[:20]]


@router.post("/plan")
def plan_run(agent_id: str, user_id: str = Depends(get_current_user)):
    directory = storage.agent_dir(user_id, agent_id)
    agent = storage.read(directory / "agent.json")
    if not agent:
        raise HTTPException(404, "Agent not found")
    run_id = str(uuid.uuid4())
    run_dir = directory / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    todos = build_todos(agent.get("instruction", ""))
    storage.write(run_dir / "plan.json", {"todos": todos})
    storage.write(run_dir / "run.json", {"id": run_id, "status": "awaiting_approval", "created_at": datetime.now(timezone.utc).isoformat()})
    with SessionLocal() as db:
        db.add(Execution(id=run_id, agent_id=agent_id, status="awaiting_approval", run_path=str(run_dir)))
        db.commit()
    (run_dir / "events.jsonl").write_text(json.dumps({"event": "plan_created", "data": {"todos": todos}}) + "\n", encoding="utf-8")
    return {"run_id": run_id, "status": "awaiting_approval", "todos": todos}


@router.put("/{run_id}/plan")
def update_plan(agent_id: str, run_id: str, body: PlanUpdate, user_id: str = Depends(get_current_user)):
    run_dir = storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id)
    if not (run_dir / "run.json").exists():
        raise HTTPException(404, "Run not found")
    storage.write(run_dir / "plan.json", {"todos": body.todos})
    return {"ok": True, "todos": body.todos}


@router.post("/{run_id}/start", status_code=202)
def start_run(agent_id: str, run_id: str, user_id: str = Depends(get_current_user)):
    run_dir = storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id)
    run = storage.read(run_dir / "run.json")
    if not run:
        raise HTTPException(404, "Run not found")
    if run["status"] != "awaiting_approval":
        raise HTTPException(409, "Run already started")
    if not storage.read(run_dir / "plan.json", {}).get("todos"):
        raise HTTPException(400, "Add at least one todo")
    run["status"] = "queued"
    storage.write(run_dir / "run.json", run)
    with SessionLocal() as db:
        record = db.get(Execution, run_id)
        if record:
            record.status = "queued"
            db.commit()
    execute_agent.delay(user_id, agent_id, run_id)
    return {"run_id": run_id, "status": "queued"}


@router.get("")
def list_runs(agent_id: str, user_id: str = Depends(get_current_user)):
    root = storage.agent_dir(user_id, agent_id) / "runs"
    return [storage.read(p / "run.json", {}) for p in root.iterdir() if p.is_dir() and (p / "run.json").exists()] if root.exists() else []


@router.get("/{run_id}/plan")
def get_plan(agent_id: str, run_id: str, user_id: str = Depends(get_current_user)):
    run_dir = storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id)
    plan = storage.read(run_dir / "plan.json")
    if plan is None:
        raise HTTPException(404, "Plan not found")
    return plan


@router.get("/{run_id}/events")
async def events(agent_id: str, run_id: str, access_token: str | None = None,
                 authorization: str | None = Header(default=None)):
    token = authorization.removeprefix("Bearer ") if authorization and authorization.startswith("Bearer ") else (access_token or "")
    user_id = decode_access_token(token)
    if not user_id:
        raise HTTPException(401, "Sign in to continue")
    run_dir = storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id)
    if not (run_dir / "run.json").exists():
        raise HTTPException(404, "Run not found")

    async def stream():
        path, position = run_dir / "events.jsonl", 0
        while True:
            if path.exists():
                with path.open(encoding="utf-8") as event_file:
                    event_file.seek(position)
                    while line := event_file.readline():
                        position = event_file.tell()
                        yield f"data: {line.strip()}\n\n"
            status = storage.read(run_dir / "run.json", {}).get("status")
            if status in {"completed", "failed"}:
                break
            await asyncio.sleep(0.7)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/{run_id}/artifacts/{artifact_path:path}")
def artifact(agent_id: str, run_id: str, artifact_path: str, user_id: str = Depends(get_current_user)):
    root = (storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id) / "artifacts").resolve()
    path = (root / artifact_path).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(404, "Artifact not found")
    return {"name": path.name, "content": path.read_text(encoding="utf-8")}
