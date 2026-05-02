"""Back-compat shim. New code should import from `auth_providers` instead.

Kept so existing tests that import fixture_login / real_pco_oauth_login
keep working until they're updated.
"""

from __future__ import annotations

from .auth_providers import (
    AUTH_PROVIDERS,
    AuthError,
    PersonaSession,
)


# Legacy classes / functions retained for the old executor signature and
# existing integration tests. These will be removed once the codebase is
# fully migrated to the AUTH_PROVIDERS registry.
class PersonaCredential:
    """Legacy shape used by the old auth_health_check signature."""
    def __init__(
        self,
        *,
        persona_id: str,
        login_as: str | None = None,
        pco_email: str | None = None,
        pco_password: str | None = None,
    ) -> None:
        self.persona_id = persona_id
        self.login_as = login_as
        self.pco_email = pco_email
        self.pco_password = pco_password


def fixture_login(*, base_url: str, credential: PersonaCredential) -> PersonaSession:
    secrets = {"login_as": credential.login_as} if credential.login_as else {}
    return AUTH_PROVIDERS["fixture"].health_check(
        app_url=base_url, app_config={}, secrets=secrets, persona_id=credential.persona_id
    )


def real_pco_oauth_login(*, app_login_url: str, credential: PersonaCredential) -> PersonaSession:
    secrets = {
        f"pco_email:{credential.persona_id}": credential.pco_email or "",
        f"pco_password:{credential.persona_id}": credential.pco_password or "",
    }
    return AUTH_PROVIDERS["pco"].health_check(
        app_url=app_login_url, app_config={}, secrets=secrets, persona_id=credential.persona_id
    )


__all__ = [
    "AUTH_PROVIDERS",
    "AuthError",
    "PersonaCredential",
    "PersonaSession",
    "fixture_login",
    "real_pco_oauth_login",
]
