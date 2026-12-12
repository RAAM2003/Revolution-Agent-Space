from datetime import datetime, timezone
from fastapi import HTTPException
from revolution_agent_space.core import storage
from revolution_agent_space.core.security import (
    create_access_token, hash_password, verify_password,
)
from revolution_agent_space.repositories.user_repo import UserRepository


class AuthService:
    def __init__(self, users: UserRepository):
        self.users = users

    def register(self, email: str, password: str) -> dict:
        email = email.strip().lower()
        if self.users.get_by_email(email):
            raise HTTPException(409, "Email is already registered")
        user = self.users.create(email, hash_password(password))
        session = self.users.create_session(user.id)
        self.users.db.commit()
        storage.write(storage.user_dir(user.id) / "user.json", {"id": user.id, "email": email})
        storage.write(storage.session_dir(user.id, session.id) / "session.json", {
            "id": session.id, "user_id": user.id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return self._token(user, session.id)

    def login(self, email: str, password: str) -> dict:
        user = self.users.get_by_email(email.strip().lower())
        if not user or not verify_password(password, user.password_hash):
            raise HTTPException(401, "Invalid email or password")
        session = self.users.create_session(user.id)
        self.users.db.commit()
        storage.write(storage.user_dir(user.id) / "user.json", {"id": user.id, "email": user.email})
        storage.write(storage.session_dir(user.id, session.id) / "session.json", {
            "id": session.id, "user_id": user.id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return self._token(user, session.id)

    @staticmethod
    def _token(user, session_id: str) -> dict:
        return {"access_token": create_access_token(user.id), "session_id": session_id,
                "user": {"id": user.id, "email": user.email}}
