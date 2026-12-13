from typing import Literal
from pydantic import BaseModel, Field


class AgentCreate(BaseModel):
    name: str
    instruction: str
    purpose: str = ""
    audience: str = ""
    output_format: str = ""
    constraints: str = ""
    additional_instructions: str = ""
    provider: str = "local-inference"
    api_key: str = ""
    base_url: str = ""
    model: str = ""
    tools: list[str] = ["htn_planner", "documents"]
    graph: dict = Field(default_factory=dict)


class AgentUpdate(AgentCreate):
    api_key: str = ""


class PlanUpdate(BaseModel):
    todos: list[dict]


class FollowupInput(BaseModel):
    message: str = Field(min_length=1, max_length=12000)


class ToolCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    kind: Literal["prompt"] = "prompt"
    instruction: str = Field(min_length=1, max_length=4000)
