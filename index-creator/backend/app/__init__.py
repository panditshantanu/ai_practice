"""Index Creator backend.

Layout:
    app/
        api/        HTTP routes (FastAPI)
        agent/      LLM agent (Ollama) + tool layer
        dsl/        Pydantic models for the strategy DSL
        engine/     Deterministic engine (DAG executor + expression evaluator)
        sessions/   Per-session in-memory state (StrategyBuilder, uploads, history)
        settings.py Environment-driven config
        main.py     FastAPI application entry point
"""
