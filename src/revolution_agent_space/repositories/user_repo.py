from sqlalchemy.orm import Session
from revolution_agent_space.models.db import User, UserSession


class UserRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_email(self, email: str) -> User | None:
        return self.db.query(User).filter_by(email=email).first()

    def create(self, email: str, password_hash: str) -> User:
        user = User(email=email, password_hash=password_hash)
        self.db.add(user)
        self.db.flush()
        return user

    def create_session(self, user_id: str) -> UserSession:
        session = UserSession(user_id=user_id)
        self.db.add(session)
        self.db.flush()
        return session
