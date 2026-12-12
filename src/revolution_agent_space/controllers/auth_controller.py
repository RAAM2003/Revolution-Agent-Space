from fastapi import HTTPException
from revolution_agent_space.models.auth import LoginRequest, RegisterRequest
from revolution_agent_space.services.auth_service import AuthService


class AuthController:
    def __init__(self, service: AuthService):
        self.service = service

    def register(self, request: RegisterRequest) -> dict:
        return self.service.register(request.email, request.password)

    def login(self, request: LoginRequest) -> dict:
        return self.service.login(request.email, request.password)

    @staticmethod
    def unauthorized() -> None:
        raise HTTPException(status_code=401, detail="Sign in to continue")
