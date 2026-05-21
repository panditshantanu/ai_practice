"""Generate LLM-facing tool schemas from the pydantic argument models.

Output shape matches the OpenAI / Ollama tool-calling convention:

    [
      {
        "type": "function",
        "function": {
          "name": "<tool_name>",
          "description": "<tool description>",
          "parameters": {<JSON Schema of the args model>}
        }
      },
      ...
    ]
"""
from __future__ import annotations

from typing import Any

from app.sessions.tools import all_tools


def build_tool_schemas() -> list[dict[str, Any]]:
    schemas: list[dict[str, Any]] = []
    for spec in all_tools():
        schema = spec.args_model.model_json_schema()
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": schema,
                },
            }
        )
    return schemas
