import asyncio
import io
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
    attempt = storage.read(run_dir / "run.json", {}).get("attempt", 1)
    line = {"event": event, "data": data, "time": datetime.now(timezone.utc).isoformat(), "attempt": attempt}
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


def run_context(run_dir: Path) -> str:
    input_data = storage.read(run_dir / "input.json", {})
    prompt = input_data.get("prompt", "")
    sections = [f"User request for this execution:\n{prompt}" if prompt else ""]
    allowed = {".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".py", ".js", ".ts", ".html", ".css", ".xml", ".toml", ".sh", ".sql", ".diff", ".patch"}
    total = 0
    for path in sorted((run_dir / "context").rglob("*") if (run_dir / "context").exists() else []):
        if not path.is_file() or total >= 60_000:
            continue
        try:
            if path.suffix.lower() == ".pdf":
                from pypdf import PdfReader
                content = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(path.read_bytes())).pages)
            elif path.suffix.lower() in allowed:
                content = path.read_text(encoding="utf-8", errors="replace")
            else:
                continue
        except Exception:
            continue
        content = content[: max(0, 60_000 - total)]
        if content:
            sections.append(f"\nUploaded context file: {path.relative_to(run_dir / 'context')}\n{content}")
            total += len(content)
    return "\n\n".join(section for section in sections if section)


class ExecutionStopped(Exception):
    pass


def check_stop_requested(run_dir: Path) -> None:
    if storage.read(run_dir / "control.json", {}).get("action") == "stop":
        raise ExecutionStopped("Execution stopped at the user's request")


def steering_context(run_dir: Path) -> str:
    messages = storage.read(run_dir / "steering.json", {}).get("messages", [])
    recent = [str(item.get("message", "")).strip() for item in messages[-10:] if item.get("message")]
    return "\n".join(recent)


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
            check_stop_requested(run_dir)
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
    agent_context = "\n".join(part for part in [
        agent.get("instruction", ""),
        f"Purpose: {agent.get('purpose')}" if agent.get("purpose") else "",
        f"Audience: {agent.get('audience')}" if agent.get("audience") else "",
        f"Preferred output: {agent.get('output_format')}" if agent.get("output_format") else "",
        f"Constraints: {agent.get('constraints')}" if agent.get("constraints") else "",
    ] if part)
    context = run_context(run_dir)
    system_prompt = "\n\n".join(part for part in [agent_context, tool_context, context,
        "When asked to propose file changes, produce a unified git diff and clearly label it as a proposed change. Do not claim files were changed unless they were actually changed."] if part)
    try:
        client = None if use_local_inference else AsyncOpenAI(api_key=api_key or "not-configured", base_url=base_url or None)
        for todo in plan["todos"]:
            if todo.get("done"):
                continue
            check_stop_requested(run_dir)
            current_steering = steering_context(run_dir)
            task_prompt = system_prompt
            if current_steering:
                task_prompt = f"{task_prompt}\n\nUser steering for the next task:\n{current_steering}"
            append_event(run_dir, "todo_started", {"id": todo["id"], "text": todo["text"]})
            if use_local_inference:
                result = await _local_inference(agent, todo, run_dir, task_prompt)
            else:
                response = await client.chat.completions.create(model=model or "", messages=[
                    {"role": "system", "content": task_prompt},
                    {"role": "user", "content": f"Work on this task: {todo['text']}\nAgent context: {agent.get('instruction', '')}"}
                ])
                result = response.choices[0].message.content or ""
            check_stop_requested(run_dir)
            artifact = run_dir / "artifacts" / f"{todo['id']}.md"
            artifact.parent.mkdir(parents=True, exist_ok=True)
            artifact.write_text(result, encoding="utf-8")
            todo["done"] = True
            todo["artifact"] = str(artifact.relative_to(directory))
            storage.write(run_dir / "plan.json", plan)
            append_event(run_dir, "todo_completed", {"id": todo["id"], "artifact": todo["artifact"]})
            append_event(run_dir, "artifact", {"path": todo["artifact"], "name": artifact.name})
        append_event(run_dir, "status", {"status": "completed"})
        run_record = storage.read(run_dir / "run.json", {})
        storage.write(run_dir / "run.json", {**run_record, "id": run_id, "status": "completed"})
        with SessionLocal() as db:
            record=db.get(Execution, run_id)
            if record: record.status="completed"; db.commit()
    except ExecutionStopped as exc:
        append_event(run_dir, "status", {"status": "stopped", "message": str(exc)})
        run_record = storage.read(run_dir / "run.json", {})
        storage.write(run_dir / "run.json", {**run_record, "id": run_id, "status": "stopped"})
        with SessionLocal() as db:
            record = db.get(Execution, run_id)
            if record:
                record.status = "stopped"
                db.commit()
    except Exception as exc:
        message = (f"Cannot connect to the inference service at {settings.inference_base_url}. "
                   "Start its API server and confirm the configured URL.") if isinstance(exc, httpx.ConnectError) else str(exc)
        append_event(run_dir, "error", {"message": message})
        append_event(run_dir, "status", {"status": "failed"})
        run_record = storage.read(run_dir / "run.json", {})
        storage.write(run_dir / "run.json", {**run_record, "id": run_id, "status": "failed", "error": message})
        with SessionLocal() as db:
            record=db.get(Execution, run_id)
            if record: record.status="failed"; db.commit()


def execute(user_id: str, agent_id: str, run_id: str) -> None:
    asyncio.run(_run(user_id, agent_id, run_id))
