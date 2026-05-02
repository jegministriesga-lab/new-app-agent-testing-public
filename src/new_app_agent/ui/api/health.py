"""Diagnostic endpoint."""

from fastapi import APIRouter

from ..secrets import health_check as keyring_health

router = APIRouter()


@router.get("/health")
def health() -> dict:
    keyring = keyring_health()
    agent_imports = True
    agent_import_error: str | None = None
    try:
        import new_app_agent.planner  # noqa: F401
        import new_app_agent.executor  # noqa: F401
        import new_app_agent.reporter  # noqa: F401
    except Exception as e:  # noqa: BLE001
        agent_imports = False
        agent_import_error = str(e)

    return {
        "ok": keyring["available"] and agent_imports,
        "keyring": keyring,
        "agent_imports": {"available": agent_imports, "error": agent_import_error},
    }
