import asyncio
import json
from datetime import datetime, timezone
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit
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


def _is_inference_endpoint(base_url: str) -> bool:
    """Recognize the configured inference service, including localhost aliases."""
    if not base_url:
        return False
    configured = urlsplit(base_url)
    inference = urlsplit(settings.inference_base_url)
    if not configured.hostname or not inference.hostname:
        return False

    def effective_port(parsed) -> int | None:
        try:
            return parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            return None

    same_origin = (
        configured.scheme == inference.scheme
        and effective_port(configured) == effective_port(inference)
        and configured.hostname.lower() == inference.hostname.lower()
    )
    loopback_hosts = {"localhost", "127.0.0.1", "::1"}
    both_loopback = configured.hostname.lower() in loopback_hosts and inference.hostname.lower() in loopback_hosts
    if not both_loopback:
        try:
            both_loopback = ip_address(configured.hostname).is_loopback and ip_address(inference.hostname).is_loopback
        except ValueError:
            pass
    return same_origin or (
        both_loopback
        and configured.scheme == inference.scheme
        and effective_port(configured) == effective_port(inference)
    )


async def _local_inference(agent: dict, todo: dict, run_dir: Path, system_prompt: str) -> str:
    """Stream a chat completion from the local inference API and journal each token."""
    base_url = settings.inference_base_url.rstrip("/")
    headers = {}
    if settings.inference_api_key:
        headers["Authorization"] = f"Bearer {settings.inference_api_key}"
    elif settings.inference_auth_cookie:
        headers["Cookie"] = settings.inference_auth_cookie
    timeout = httpx.Timeout(connect=10, read=None, write=10, pool=10)
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=timeout) as client:
        request = {
            "model": settings.inference_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Work on this task: {todo['text']}\nAgent context: {agent.get('instruction', '')}"},
            ],
            "max_tokens": settings.inference_max_tokens,
            "stream": True,
        }
        chunks: list[str] = []
        data_lines: list[str] = []

        def consume_sse_data(data: str) -> bool:
            if data == "[DONE]":
                return True
            payload = json.loads(data)
            if error := payload.get("error"):
                raise RuntimeError(error.get("message", str(error)) if isinstance(error, dict) else str(error))
            choices = payload.get("choices") or []
            if choices:
                token = (choices[0].get("delta") or {}).get("content")
                if token:
                    chunks.append(token)
                    append_event(run_dir, "inference_token", {"todo_id": todo["id"], "text": token})
            return False

        try:
            async with asyncio.timeout(settings.inference_job_timeout_seconds):
                async with client.stream("POST", "/v1/chat/completions", json=request) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if line.startswith("data:"):
                            data_lines.append(line[5:].lstrip())
                        elif not line and data_lines:
                            if consume_sse_data("\n".join(data_lines)):
                                break
                            data_lines.clear()
                    if data_lines:
                        consume_sse_data("\n".join(data_lines))
        except TimeoutError as exc:
            raise TimeoutError(f"Inference stream exceeded the {settings.inference_job_timeout_seconds}s timeout") from exc
        if not chunks:
            raise RuntimeError("Inference service completed without any response text")
        return "".join(chunks)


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
    ) or (provider == "custom" and _is_inference_endpoint(base_url))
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
