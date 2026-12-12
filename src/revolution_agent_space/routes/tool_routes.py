import json
import uuid
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from revolution_agent_space.core import storage
from revolution_agent_space.models.schemas import ToolCreate
from revolution_agent_space.routes.deps import get_current_user

router = APIRouter(prefix="/api/tools", tags=["tools"])


@router.get("")
def list_tools(user_id: str = Depends(get_current_user)):
    root = storage.user_dir(user_id) / "tools"
    custom = [storage.read(path, {}) for path in root.glob("*.json")] if root.exists() else []
    return [{"id": "htn_planner", "name": "HTN Planner", "description": "Breaks a goal into ordered subtasks."},
            {"id": "documents", "name": "Document tools", "description": "Read and create run artifacts."}] + custom


@router.post("")
def create_tool(body: ToolCreate, user_id: str = Depends(get_current_user)):
    tool = {"id": str(uuid.uuid4()), **body.model_dump()}
    storage.write(storage.user_dir(user_id) / "tools" / f"{tool['id']}.json", tool)
    return tool


@router.post("/upload")
async def upload_tool(file: UploadFile = File(...), user_id: str = Depends(get_current_user)):
    if not file.filename or not file.filename.endswith(".json"):
        raise HTTPException(400, "Upload a JSON tool definition")
    try:
        data = json.loads((await file.read()).decode("utf-8"))
        tool_request = ToolCreate(**data)
    except Exception as exc:
        raise HTTPException(400, "Invalid JSON tool definition") from exc
    return create_tool(tool_request, user_id)
