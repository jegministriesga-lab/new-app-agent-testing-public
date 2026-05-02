import keyring
import pytest

from new_app_agent.ui.secrets import SecretsStore, health_check


@pytest.fixture
def in_memory_keyring(monkeypatch):
    """Use a dict-backed keyring for tests."""
    store: dict[tuple[str, str], str] = {}

    class _MemBackend(keyring.backend.KeyringBackend):
        priority = 1
        def get_password(self, service, username):
            return store.get((service, username))
        def set_password(self, service, username, password):
            store[(service, username)] = password
        def delete_password(self, service, username):
            store.pop((service, username), None)

    keyring.set_keyring(_MemBackend())
    return store


def test_set_and_get_hmac(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("bap", "secret-value")
    assert s.get_hmac("bap") == "secret-value"


def test_get_unset_returns_none(in_memory_keyring):
    s = SecretsStore()
    assert s.get_hmac("bap") is None


def test_clear_hmac(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("bap", "x")
    s.clear_hmac("bap")
    assert s.get_hmac("bap") is None


def test_persona_creds_round_trip(in_memory_keyring):
    s = SecretsStore()
    s.set_persona_creds("bap", "admin", provider="pco", email="a@b.com", password="pw")
    assert s.get_persona_email("bap", "admin", provider="pco") == "a@b.com"
    assert s.get_persona_password("bap", "admin", provider="pco") == "pw"


def test_persona_creds_supabase(in_memory_keyring):
    s = SecretsStore()
    s.set_persona_creds("ap", "admin", provider="supabase", email="a@b.com", password="pw")
    assert s.get_persona_email("ap", "admin", provider="supabase") == "a@b.com"


def test_clear_app_secrets_removes_everything(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("bap", "x")
    s.set_persona_creds("bap", "admin", provider="pco", email="a@b.com", password="pw")
    s.clear_app("bap", persona_ids=["admin"], providers=["pco"])
    assert s.get_hmac("bap") is None
    assert s.get_persona_email("bap", "admin", provider="pco") is None


def test_anthropic_key(in_memory_keyring):
    s = SecretsStore()
    s.set_anthropic_api_key("sk-ant-x")
    assert s.get_anthropic_api_key() == "sk-ant-x"
    s.clear_anthropic_api_key()
    assert s.get_anthropic_api_key() is None


def test_health_check_ok(in_memory_keyring):
    result = health_check()
    assert result["available"] is True
    assert "backend" in result


def test_health_check_failure(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("backend broken")
    monkeypatch.setattr("new_app_agent.ui.secrets.keyring.set_password", boom)
    result = health_check()
    assert result["available"] is False
    assert "backend broken" in result["error"]


def test_secrets_for_app_returns_all(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("ap", "secret")
    s.set_persona_creds("ap", "admin", provider="supabase", email="a@b", password="pw")
    out = s.secrets_for_app("ap", persona_ids=["admin"], provider="supabase")
    assert out["hmac"] == "secret"
    assert out["supabase_email:admin"] == "a@b"
    assert out["supabase_password:admin"] == "pw"
