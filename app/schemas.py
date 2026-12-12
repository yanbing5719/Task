from pydantic import BaseModel
from typing import Literal, Any

class ToolResult(BaseModel):
    task_id: str
    action: str
    parameters: dict[str, Any] = {}
    status: Literal["success", "failed"]
    message: str = ""
