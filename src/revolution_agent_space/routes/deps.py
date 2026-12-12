from fastapi import Depends, Header
from sqlalchemy.orm import Session
from revolution_agent_space.core.database import SessionLocal
from revolution_agent_space.core.security import decode_access_token
from revolution_agent_space.controllers.auth_controller import AuthController
from revolution_agent_space.repositories.user_repo import UserRepository
from revolution_agent_space.services.auth_service import AuthService


def get_db():
    with SessionLocal() as db:
        yield db


def get_auth_controller(db: Session = Depends(get_db)) -> AuthController:
    return AuthController(AuthService(UserRepository(db)))


def get_current_user(authorization: str | None = Header(default=None)) -> str:
    token = authorization.removeprefix("Bearer ") if authorization and authorization.startswith("Bearer ") else ""
    user_id = decode_access_token(token)
    if not user_id:
        AuthController.unauthorized()
    return user_id
