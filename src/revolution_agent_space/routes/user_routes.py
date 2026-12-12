from fastapi import APIRouter, Depends
from revolution_agent_space.core import storage
from revolution_agent_space.core.config import settings
from revolution_agent_space.routes.deps import get_current_user

router = APIRouter(prefix="/api", tags=["user"])


@router.get("/models")
def models():
    return settings.models()


@router.get("/me")
def me(user_id: str = Depends(get_current_user)):
    return storage.read(storage.user_dir(user_id) / "user.json", {"id": user_id})
