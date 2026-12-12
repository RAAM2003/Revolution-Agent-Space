import asyncio
from datetime import datetime, timezone
from pathlib import Path
import httpx
from openai import AsyncOpenAI
from revolution_agent_space.core import storage
from revolution_agent_space.core.database import SessionLocal
from revolution_agent_space.models.db import Execution
from revolution_agent_space.core.config import settings


def append_event(run_dir: Path, event: str, data: dict) -> None:
    line = {"event": event, "data": data, "time": datetime.now(timezone.utc).isoformat()}
    with (run_dir / "events.jsonl").open("a", encoding="utf-8") as stream:
        import json
        stream.write(json.dumps(line, ensure_ascii=False) + "\n")


def prompt_tool_context(user_id: str, agent: dict) -> str:
    """Load only this user's selected prompt tools; no uploaded code is executed."""
    builtin_ids = {"htn_planner", "documents"}
    selected = agent.get("tools", [])
    if not isinstance(selected, list):
        return ""
    root = storage.user_dir(user_id) / "tools"
    definitions = []
    for tool_id in selected:
        if not isinstance(tool_id, str) or tool_id in builtin_ids:
            continue
        tool = storage.read(root / f"{storage.safe(tool_id)}.json")
        if not tool or tool.get("id") != tool_id or tool.get("kind") != "prompt":
            continue
        definitions.append(tool)
        if len(definitions) >= 8:
            break
    if not definitions:
        return ""
    sections = ["Reusable custom tool guidance (prompt instructions; these tools do not execute external actions):"]
    for tool in definitions:
        sections.append(
            f"\nTool: {tool.get('name', 'Custom tool')}\n"
            f"Purpose: {tool.get('description', '')}\n"
            f"Instructions: {tool.get('instruction', '')}"
        )
    return "\n".join(sections)


async def _local_inference(agent: dict, todo: dict, run_dir: Path, system_prompt: str) -> str:
    """Submit a job to the local inference API; its Celery worker runs inference.chat."""
    base_url = settings.inference_base_url.rstrip("/")
    headers = {"Cookie": settings.inference_auth_cookie} if settings.inference_auth_cookie else {}
    timeout = httpx.Timeout(connect=10, read=30, write=10, pool=10)
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=timeout) as client:
        response = await client.post("/v1/jobs", json={
            "model": settings.inference_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Work on this task: {todo['text']}\nAgent context: {agent.get('instruction', '')}"},
            ],
            "max_tokens": settings.inference_max_tokens,
        })
        response.raise_for_status()
        job = response.json()
        job_id = job.get("id")
        if not job_id:
            raise RuntimeError("Inference service did not return a job ID")
        append_event(run_dir, "inference_job_submitted", {"id": job_id, "status": job.get("status", "queued"), "model": settings.inference_model})

        deadline = asyncio.get_running_loop().time() + settings.inference_job_timeout_seconds
        last_status = job.get("status")
        while asyncio.get_running_loop().time() < deadline:
            if last_status == "completed":
                result = job.get("result") or {}
                choices = result.get("choices") or []
                if not choices:
                    raise RuntimeError(f"Inference job {job_id} completed without a chat response")
                return choices[0].get("message", {}).get("content") or ""
            if last_status == "failed":
                error = job.get("error") or "Inference job failed without an error message"
                if isinstance(error, dict):
                    error = error.get("message") or str(error)
                raise RuntimeError(str(error))
            await asyncio.sleep(1)
            response = await client.get(f"/v1/jobs/{job_id}")
            response.raise_for_status()
            job = response.json()
            current_status = job.get("status", "unknown")
            if current_status != last_status:
                append_event(run_dir, "inference_job_status", {"id": job_id, "status": current_status})
                last_status = current_status
        raise TimeoutError(f"Inference job {job_id} exceeded the {settings.inference_job_timeout_seconds}s timeout")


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
    if provider.startswith("model-"):
        index = provider.split("-")[-1]
        base_url = getattr(settings, f"model_{index}_base_url")
        api_key = getattr(settings, f"model_{index}_api_key")
        model = model or getattr(settings, f"model_{index}_model")
    use_local_inference = provider == "local-inference" or (
        provider == "custom" and not base_url and not api_key and not model
    )
    tool_context = prompt_tool_context(user_id, agent)
    system_prompt = agent.get("instruction", "")
    if tool_context:
        system_prompt = f"{system_prompt}\n\n{tool_context}".strip()
    try:
        client = None if use_local_inference else AsyncOpenAI(api_key=api_key or "not-configured", base_url=base_url or None)
        for todo in plan["todos"]:
            if todo.get("done"):
                continue
            append_event(run_dir, "todo_started", {"id": todo["id"], "text": todo["text"]})
            if use_local_inference:
                result = await _local_inference(agent, todo, run_dir, system_prompt)
            else:
                response = await client.chat.completions.create(model=model or "", messages=[
                    {"role": "system", "content": system_prompt},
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
        message = (f"Cannot connect to the inference service at {settings.inference_base_url}. "
                   "Start its API server and confirm the configured URL.") if isinstance(exc, httpx.ConnectError) else str(exc)
        append_event(run_dir, "error", {"message": message})
        append_event(run_dir, "status", {"status": "failed"})
        storage.write(run_dir / "run.json", {"id": run_id, "status": "failed", "error": message})
        with SessionLocal() as db:
            record=db.get(Execution, run_id)
            if record: record.status="failed"; db.commit()


def execute(user_id: str, agent_id: str, run_id: str) -> None:
    asyncio.run(_run(user_id, agent_id, run_id))
