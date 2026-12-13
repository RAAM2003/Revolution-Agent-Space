import shutil
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from revolution_agent_space.core import storage
from revolution_agent_space.core.database import SessionLocal
from revolution_agent_space.models.db import Agent as AgentRecord
from revolution_agent_space.models.db import Execution
from revolution_agent_space.models.schemas import AgentCreate, AgentUpdate
from revolution_agent_space.routes.deps import get_current_user
from revolution_agent_space.services.graph_service import compile_graph

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
def list_agents(user_id: str = Depends(get_current_user)):
    root = storage.user_dir(user_id) / "agents"
    if not root.exists():
        return []
    agents = []
    for path in root.iterdir():
        if path.is_dir() and (path / "agent.json").exists():
            agent = storage.read(path / "agent.json", {})
            agents.append({k: v for k, v in agent.items() if k != "api_key"} | {"has_api_key": bool(agent.get("api_key"))})
    return agents


@router.post("")
def create_agent(body: AgentCreate, user_id: str = Depends(get_current_user)):
    agent_id = str(uuid.uuid4())
    directory = storage.agent_dir(user_id, agent_id)
    agent = {"id": agent_id, **body.model_dump(), "created_at": datetime.now(timezone.utc).isoformat()}
    storage.write(directory / "agent.json", agent)
    storage.write(directory / "instruction.md", {"instruction": body.instruction})
    with SessionLocal() as db:
        db.add(AgentRecord(id=agent_id, user_id=user_id, name=body.name,
                           instruction_path=str(directory / "instruction.md"),
                           config={k: v for k, v in agent.items() if k not in {"api_key", "instruction"}}))
        db.commit()
    return {k: v for k, v in agent.items() if k != "api_key"} | {"has_api_key": bool(body.api_key)}


@router.get("/{agent_id}")
def get_agent(agent_id: str, user_id: str = Depends(get_current_user)):
    agent = storage.read(storage.agent_dir(user_id, agent_id) / "agent.json")
    if not agent:
        raise HTTPException(404, "Agent not found")
    return {k: v for k, v in agent.items() if k != "api_key"} | {"has_api_key": bool(agent.get("api_key"))}


@router.put("/{agent_id}")
def update_agent(agent_id: str, body: AgentUpdate, user_id: str = Depends(get_current_user)):
    path = storage.agent_dir(user_id, agent_id) / "agent.json"
    agent = storage.read(path)
    if not agent:
        raise HTTPException(404, "Agent not found")
    values = body.model_dump()
    if not values["api_key"]:
        values["api_key"] = agent.get("api_key", "")
    updated = {**agent, **values, "id": agent_id}
    storage.write(path, updated)
    storage.write(storage.agent_dir(user_id, agent_id) / "instruction.md", {"instruction": updated["instruction"]})
    with SessionLocal() as db:
        record = db.get(AgentRecord, agent_id)
        if record:
            record.name = updated["name"]
            record.config = {k: v for k, v in updated.items() if k not in {"api_key", "instruction"}}
            db.commit()
    return {k: v for k, v in updated.items() if k != "api_key"} | {"has_api_key": bool(updated.get("api_key"))}


@router.delete("/{agent_id}")
def delete_agent(agent_id: str, user_id: str = Depends(get_current_user)):
    shutil.rmtree(storage.agent_dir(user_id, agent_id), ignore_errors=True)
    return {"ok": True}


@router.put("/{agent_id}/graph")
def save_graph(agent_id: str, graph: dict, user_id: str = Depends(get_current_user)):
    path = storage.agent_dir(user_id, agent_id) / "agent.json"
    agent = storage.read(path)
    if not agent:
        raise HTTPException(404, "Agent not found")
    try:
        compile_graph(graph)
    except (ValueError, KeyError, IndexError) as exc:
        raise HTTPException(400, str(exc)) from exc
    agent["graph"] = graph
    storage.write(path, agent)
    return {"ok": True, "graph": graph}
