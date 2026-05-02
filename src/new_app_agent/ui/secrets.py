"""Wrapper around `keyring` for app secrets.

Service: 'new-app-agent'.
Key naming:
  <app_id>:hmac
  <app_id>:<provider>_email:<persona_id>
  <app_id>:<provider>_password:<persona_id>
  _anthropic_api_key
"""

from __future__ import annotations

from typing import Optional
from uuid import uuid4

import keyring

SERVICE = "new-app-agent"
ANTHROPIC_KEY = "_anthropic_api_key"


class SecretsError(RuntimeError):
    pass


class SecretsStore:
    def set_hmac(self, app_id: str, value: str) -> None:
        keyring.set_password(SERVICE, f"{app_id}:hmac", value)

    def get_hmac(self, app_id: str) -> Optional[str]:
        return keyring.get_password(SERVICE, f"{app_id}:hmac")

    def clear_hmac(self, app_id: str) -> None:
        try:
            keyring.delete_password(SERVICE, f"{app_id}:hmac")
        except keyring.errors.PasswordDeleteError:
            pass

    def set_persona_creds(
        self, app_id: str, persona_id: str, *, provider: str, email: str, password: str
    ) -> None:
        keyring.set_password(SERVICE, f"{app_id}:{provider}_email:{persona_id}", email)
        keyring.set_password(SERVICE, f"{app_id}:{provider}_password:{persona_id}", password)

    def get_persona_email(self, app_id: str, persona_id: str, *, provider: str) -> Optional[str]:
        return keyring.get_password(SERVICE, f"{app_id}:{provider}_email:{persona_id}")

    def get_persona_password(self, app_id: str, persona_id: str, *, provider: str) -> Optional[str]:
        return keyring.get_password(SERVICE, f"{app_id}:{provider}_password:{persona_id}")

    def clear_persona_creds(self, app_id: str, persona_id: str, *, provider: str) -> None:
        for suffix in (f"{provider}_email:{persona_id}", f"{provider}_password:{persona_id}"):
            try:
                keyring.delete_password(SERVICE, f"{app_id}:{suffix}")
            except keyring.errors.PasswordDeleteError:
                pass

    def clear_app(self, app_id: str, *, persona_ids: list[str], providers: list[str]) -> None:
        self.clear_hmac(app_id)
        for pid in persona_ids:
            for provider in providers:
                self.clear_persona_creds(app_id, pid, provider=provider)

    def set_anthropic_api_key(self, value: str) -> None:
        keyring.set_password(SERVICE, ANTHROPIC_KEY, value)

    def get_anthropic_api_key(self) -> Optional[str]:
        return keyring.get_password(SERVICE, ANTHROPIC_KEY)

    def clear_anthropic_api_key(self) -> None:
        try:
            keyring.delete_password(SERVICE, ANTHROPIC_KEY)
        except keyring.errors.PasswordDeleteError:
            pass

    def secrets_for_app(
        self, app_id: str, *, persona_ids: list[str], provider: str
    ) -> dict[str, str]:
        """Aggregate secrets dict suitable for AuthProvider.health_check."""
        out: dict[str, str] = {}
        hmac = self.get_hmac(app_id)
        if hmac:
            out["hmac"] = hmac
        for pid in persona_ids:
            email = self.get_persona_email(app_id, pid, provider=provider)
            if email is not None:
                out[f"{provider}_email:{pid}"] = email
            password = self.get_persona_password(app_id, pid, provider=provider)
            if password is not None:
                out[f"{provider}_password:{pid}"] = password
        return out


def health_check() -> dict:
    """Verify keyring backend is functional via a write/read/delete probe."""
    probe_account = f"_health_probe_{uuid4().hex}"
    probe_value = "ok"
    try:
        keyring.set_password(SERVICE, probe_account, probe_value)
        got = keyring.get_password(SERVICE, probe_account)
        keyring.delete_password(SERVICE, probe_account)
        if got != probe_value:
            return {"available": False, "error": "round-trip mismatch"}
        return {"available": True, "backend": str(keyring.get_keyring())}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "error": str(e)}
