import asyncio
from datetime import datetime, timezone
from pathlib import Path
from openai import AsyncOpenAI
from revolution_agent_space.core import storage
from revolution_agent_space.core.database import SessionLocal
from revolution_agent_space.models.db import Execution


def append_event(run_dir: Path, event: str, data: dict) -> None:
    line = {"event": event, "data": data, "time": datetime.now(timezone.utc).isoformat()}
    with (run_dir / "events.jsonl").open("a", encoding="utf-8") as stream:
        import json
        stream.write(json.dumps(line, ensure_ascii=False) + "\n")


async def _run(user_id: str, agent_id: str, run_id: str) -> None:
    directory = storage.agent_dir(user_id, agent_id)
    agent = storage.read(directory / "agent.json", {})
    run_dir = directory / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    plan = storage.read(run_dir / "plan.json", {"todos": []})
    append_event(run_dir, "status", {"status": "running"})
    provider = agent.get("provider", "custom")
    model = agent.get("model", "")
    base_url = agent.get("base_url", "")
    api_key = agent.get("api_key", "")
    from revolution_agent_space.core.config import settings
    if provider.startswith("model-"):
        index = provider.split("-")[-1]
        base_url = getattr(settings, f"model_{index}_base_url")
        api_key = getattr(settings, f"model_{index}_api_key")
        model = model or getattr(settings, f"model_{index}_model")
    try:
        client = AsyncOpenAI(api_key=api_key or "not-configured", base_url=base_url or None)
        for todo in plan["todos"]:
            if todo.get("done"):
                continue
            append_event(run_dir, "todo_started", {"id": todo["id"], "text": todo["text"]})
            response = await client.chat.completions.create(model=model or "", messages=[
                {"role": "system", "content": agent.get("instruction", "")},
                {"role": "user", "content": f"Work on this task: {todo['text']}\nAgent context: {agent.get('instruction', '')}"}
            ])
            result = response.choices[0].message.content or ""
            artifact = run_dir / "artifacts" / f"{todo['id']}.md"
            artifact.parent.mkdir(parents=True, exist_ok=True)
            artifact.write_text(result, encoding="utf-8")
            todo["done"] = True
            todo["artifact"] = str(artifact.relative_to(directory))
            storage.write(run_dir / "plan.json", plan)
            append_event(run_dir, "todo_completed", {"id": todo["id"], "artifact": todo["artifact"]})
            append_event(run_dir, "artifact", {"path": todo["artifact"], "name": artifact.name})
        append_event(run_dir, "status", {"status": "completed"})
        storage.write(run_dir / "run.json", {"id": run_id, "status": "completed"})
        with SessionLocal() as db:
            record=db.get(Execution, run_id)
            if record: record.status="completed"; db.commit()
    except Exception as exc:
        append_event(run_dir, "error", {"message": str(exc)})
        append_event(run_dir, "status", {"status": "failed"})
        storage.write(run_dir / "run.json", {"id": run_id, "status": "failed", "error": str(exc)})
        with SessionLocal() as db:
            record=db.get(Execution, run_id)
            if record: record.status="failed"; db.commit()


def execute(user_id: str, agent_id: str, run_id: str) -> None:
    asyncio.run(_run(user_id, agent_id, run_id))
