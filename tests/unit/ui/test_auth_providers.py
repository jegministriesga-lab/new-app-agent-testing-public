import pytest

from new_app_agent.auth_providers import (
    AUTH_PROVIDERS,
    AuthError,
    NoAuthCheckProvider,
    PCOAuthProvider,
    PersonaSession,
    SupabaseAuthProvider,
)


def test_registry_contains_three_providers():
    assert "pco" in AUTH_PROVIDERS
    assert "supabase" in AUTH_PROVIDERS
    assert "none" in AUTH_PROVIDERS
    assert "fixture" in AUTH_PROVIDERS  # for the agent's own integration tests


def test_no_auth_provider_returns_empty_session():
    p = NoAuthCheckProvider()
    sess = p.health_check(
        app_url="https://x.local", app_config={}, secrets={}, persona_id="admin"
    )
    assert isinstance(sess, PersonaSession)
    assert sess.persona_id == "admin"
    assert sess.storage_state_json == '{"cookies":[],"origins":[]}'


def test_no_auth_provider_required_keys_are_empty():
    p = NoAuthCheckProvider()
    assert p.required_secret_keys("admin") == []
    assert p.required_app_config_keys() == []


def test_pco_provider_required_keys():
    p = PCOAuthProvider()
    assert sorted(p.required_secret_keys("admin")) == sorted(["pco_email:admin", "pco_password:admin"])
    assert p.required_app_config_keys() == []


def test_pco_provider_raises_when_credentials_missing():
    p = PCOAuthProvider()
    with pytest.raises(AuthError, match="missing"):
        p.health_check(
            app_url="https://x.local", app_config={}, secrets={}, persona_id="admin"
        )


def test_supabase_provider_required_keys():
    p = SupabaseAuthProvider()
    assert sorted(p.required_secret_keys("admin")) == sorted(["supabase_email:admin", "supabase_password:admin"])
    assert p.required_app_config_keys() == ["supabase_url"]


def test_supabase_provider_raises_when_app_config_missing():
    p = SupabaseAuthProvider()
    with pytest.raises(AuthError, match="supabase_url"):
        p.health_check(
            app_url="https://x.local", app_config={}, secrets={}, persona_id="admin"
        )
