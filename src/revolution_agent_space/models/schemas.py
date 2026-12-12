from pydantic import BaseModel, Field


class AgentCreate(BaseModel):
    name: str
    instruction: str
    provider: str = "custom"
    api_key: str = ""
    base_url: str = ""
    model: str = ""
    tools: list[str] = ["htn_planner", "documents"]
    graph: dict = Field(default_factory=dict)


class PlanUpdate(BaseModel):
    todos: list[dict]


class ToolCreate(BaseModel):
    name: str
    description: str = ""
    kind: str = "prompt"
    instruction: str = ""
