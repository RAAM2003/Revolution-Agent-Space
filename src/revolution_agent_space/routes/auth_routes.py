from fastapi import APIRouter, Depends
from revolution_agent_space.controllers.auth_controller import AuthController
from revolution_agent_space.models.auth import LoginRequest, RegisterRequest, TokenResponse
from revolution_agent_space.routes.deps import get_auth_controller

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse)
def register(body: RegisterRequest, controller: AuthController = Depends(get_auth_controller)):
    return controller.register(body)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, controller: AuthController = Depends(get_auth_controller)):
    return controller.login(body)
