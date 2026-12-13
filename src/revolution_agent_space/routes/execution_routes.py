import asyncio
import json
import re
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from revolution_agent_space.core import storage
from revolution_agent_space.core.database import SessionLocal
from revolution_agent_space.core.queue import execute_agent
from revolution_agent_space.core.security import decode_access_token
from revolution_agent_space.models.db import Execution
from revolution_agent_space.models.schemas import FollowupInput, PlanUpdate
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
async def plan_run(agent_id: str, prompt: str = Form(...), files: list[UploadFile] = File(default=[]), user_id: str = Depends(get_current_user)):
    directory = storage.agent_dir(user_id, agent_id)
    agent = storage.read(directory / "agent.json")
    if not agent:
        raise HTTPException(404, "Agent not found")
    prompt = prompt.strip()
    prepared_files = []
    total_size = 0
    allowed_suffixes = {".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".py", ".js", ".ts", ".html", ".css", ".xml", ".toml", ".sh", ".sql", ".diff", ".patch", ".pdf"}
    for upload in files:
        raw_name = (upload.filename or "context.txt").replace("\\", "/")
        components = [re.sub(r"[^a-zA-Z0-9_.-]", "_", part) for part in raw_name.split("/") if part not in {"", ".", ".."}]
        if not components:
            continue
        if components[-1] in {".DS_Store", "Thumbs.db"} or components[-1].startswith("._"):
            continue
        suffix = "." + components[-1].rsplit(".", 1)[-1].lower() if "." in components[-1] else ""
        if suffix not in allowed_suffixes and components[-1].lower() not in {"readme", "dockerfile", "makefile", "license", ".gitignore"}:
            raise HTTPException(415, f"Unsupported context file type: {components[-1]}")
        content = await upload.read()
        total_size += len(content)
        if len(content) > 8 * 1024 * 1024 or total_size > 24 * 1024 * 1024:
            raise HTTPException(413, "Context uploads are limited to 8 MB per file and 24 MB total")
        prepared_files.append((components, content))
    if not prompt and not prepared_files:
        raise HTTPException(400, "Add a task or context file before creating an execution")

    run_id = str(uuid.uuid4())
    run_dir = directory / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    todos = build_todos(prompt or "Review the provided context and summarize its key information")
    manifest = []
    context_root = run_dir / "context"
    for components, content in prepared_files:
        target = context_root.joinpath(*components)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        manifest.append({"name": "/".join(components), "size": len(content)})
    created_at = datetime.now(timezone.utc).isoformat()
    storage.write(run_dir / "plan.json", {"todos": todos})
    storage.write(run_dir / "input.json", {"prompt": prompt})
    storage.write(run_dir / "context.json", {"files": manifest})
    storage.write(run_dir / "run.json", {"id": run_id, "status": "awaiting_approval", "created_at": created_at, "prompt": prompt, "context_files": [item["name"] for item in manifest], "attempt": 1})
    with SessionLocal() as db:
        db.add(Execution(id=run_id, agent_id=agent_id, status="awaiting_approval", run_path=str(run_dir)))
        db.commit()
    (run_dir / "events.jsonl").write_text(json.dumps({"event": "plan_created", "data": {"todos": todos}, "attempt": 1}) + "\n", encoding="utf-8")
    return {"run_id": run_id, "status": "awaiting_approval", "todos": todos}

@router.post("/{run_id}/followup")
def followup(agent_id: str, run_id: str, body: FollowupInput, user_id: str = Depends(get_current_user)):
    run_dir = storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id)
    run = storage.read(run_dir / "run.json")
    if not run:
        raise HTTPException(404, "Execution not found")
    if run.get("status") not in {"completed", "failed", "stopped"}:
        raise HTTPException(409, "Follow-up is available after this execution finishes")
    plan = storage.read(run_dir / "plan.json", {"todos": []})
    todo = {"id": str(uuid.uuid4()), "text": f"Follow-up request: {body.message.strip()}", "done": False}
    plan.setdefault("todos", []).append(todo)
    storage.write(run_dir / "plan.json", plan)
    storage.write(run_dir / "control.json", {"action": "continue"})
    storage.write(run_dir / "run.json", {**run, "status": "queued", "attempt": run.get("attempt", 1) + 1})
    with (run_dir / "events.jsonl").open("a", encoding="utf-8") as event_file:
        event_file.write(json.dumps({"event": "followup_submitted", "data": {"message": body.message.strip()}, "time": datetime.now(timezone.utc).isoformat(), "attempt": run.get("attempt", 1) + 1}) + "\n")
    with SessionLocal() as db:
        record = db.get(Execution, run_id)
        if record:
            record.status = "queued"
            db.commit()
    execute_agent.delay(user_id, agent_id, run_id)
    return {"run_id": run_id, "status": "queued"}


@router.post("/{run_id}/steer")
def steer_run(agent_id: str, run_id: str, body: FollowupInput, user_id: str = Depends(get_current_user)):
    run_dir = storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id)
    run = storage.read(run_dir / "run.json")
    if not run:
        raise HTTPException(404, "Execution not found")
    if run.get("status") not in {"queued", "running"}:
        raise HTTPException(409, "Steering is available while an execution is running")
    steering = storage.read(run_dir / "steering.json", {"messages": []})
    message = body.message.strip()
    steering["messages"].append({"message": message, "time": datetime.now(timezone.utc).isoformat()})
    storage.write(run_dir / "steering.json", steering)
    attempt = run.get("attempt", 1)
    with (run_dir / "events.jsonl").open("a", encoding="utf-8") as event_file:
        event_file.write(json.dumps({"event": "steering_received", "data": {"message": message}, "time": datetime.now(timezone.utc).isoformat(), "attempt": attempt}) + "\n")
    return {"ok": True, "applies": "next task"}


@router.post("/{run_id}/stop")
def stop_run(agent_id: str, run_id: str, user_id: str = Depends(get_current_user)):
    run_dir = storage.agent_dir(user_id, agent_id) / "runs" / storage.safe(run_id)
    run = storage.read(run_dir / "run.json")
    if not run:
        raise HTTPException(404, "Execution not found")
    if run.get("status") not in {"queued", "running"}:
        raise HTTPException(409, "Only an active execution can be stopped")
    storage.write(run_dir / "control.json", {"action": "stop"})
    run["status"] = "stopping"
    storage.write(run_dir / "run.json", run)
    with SessionLocal() as db:
        record = db.get(Execution, run_id)
        if record:
            record.status = "stopping"
            db.commit()
    with (run_dir / "events.jsonl").open("a", encoding="utf-8") as event_file:
        event_file.write(json.dumps({"event": "stop_requested", "data": {"message": "Stop requested; finishing safely"}, "time": datetime.now(timezone.utc).isoformat(), "attempt": run.get("attempt", 1)}) + "\n")
    return {"run_id": run_id, "status": "stopping"}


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
            if status in {"completed", "failed", "stopped"}:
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
