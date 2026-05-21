"""LLM agent: Ollama client, tool schema generation, agent loop."""
from app.agent.client import chat, make_client, model_name
from app.agent.loop import AgentError, run
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.tools_schema import build_tool_schemas

__all__ = [
    "AgentError",
    "SYSTEM_PROMPT",
    "build_tool_schemas",
    "chat",
    "make_client",
    "model_name",
    "run",
]
