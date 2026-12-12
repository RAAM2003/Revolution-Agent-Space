from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from revolution_agent_space.core import storage
from revolution_agent_space.routes import (
    agent_routes, auth_routes, execution_routes, tool_routes, user_routes,
)

app = FastAPI(title="Revolution Agent Space")
app.include_router(auth_routes.router)
app.include_router(user_routes.router)
app.include_router(agent_routes.router)
app.include_router(execution_routes.router)
app.include_router(tool_routes.router)


@app.on_event("startup")
def startup() -> None:
    storage.ensure()


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home() -> HTMLResponse:
    page = Path(__file__).parent / "static" / "index.html"
    return HTMLResponse(page.read_text(encoding="utf-8"))
