"""Process-wide singletons shared by the routes.

Kept tiny on purpose: a session store and a security-master adapter. Both are
constructed lazily from `app.settings.get_settings()`.
"""
from __future__ import annotations

from app.engine import JsonFileSecurityMasterAdapter, SecurityMasterAdapter
from app.sessions import SessionStore
from app.settings import get_settings

_session_store: SessionStore | None = None
_master: SecurityMasterAdapter | None = None


def session_store() -> SessionStore:
    global _session_store
    if _session_store is None:
        settings = get_settings()
        _session_store = SessionStore(settings.session_uploads_dir)
    return _session_store


def security_master() -> SecurityMasterAdapter:
    global _master
    if _master is None:
        settings = get_settings()
        _master = JsonFileSecurityMasterAdapter(settings.security_master_path)
    return _master


def reset_for_tests() -> None:
    global _session_store, _master
    _session_store = None
    _master = None
