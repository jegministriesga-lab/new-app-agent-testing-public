from datetime import datetime
from pathlib import Path

import pytest

from new_app_agent.ui.models import AppConfig, AuthProviderType, PersonaSeed
from new_app_agent.ui.registry import AppRegistry, AppRegistryError


def test_registry_creates_directory_on_init(tmp_path: Path):
    base = tmp_path / "agent_data"
    AppRegistry(base_dir=base)
    assert base.exists()


def test_registry_starts_empty(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    assert r.list() == []


def test_register_and_get(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    cfg = AppConfig(
        id="bap",
        name="BAP",
        url="https://bap.luc.org",
        brief_path="C:/x/brief.md",
        auth_provider=AuthProviderType.PCO,
        auth_config={},
        personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    )
    r.register(cfg)
    got = r.get("bap")
    assert got is not None
    assert got.name == "BAP"


def test_register_duplicate_raises(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    cfg = AppConfig(
        id="bap", name="BAP", url="https://x", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    )
    r.register(cfg)
    with pytest.raises(AppRegistryError, match="already exists"):
        r.register(cfg)


def test_update_changes_fields(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    r.register(AppConfig(
        id="bap", name="BAP", url="https://old", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    ))
    r.update("bap", url="https://new")
    assert r.get("bap").url == "https://new"


def test_delete_removes_app(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    r.register(AppConfig(
        id="bap", name="BAP", url="https://x", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    ))
    r.delete("bap")
    assert r.get("bap") is None


def test_persists_across_instances(tmp_path: Path):
    r1 = AppRegistry(base_dir=tmp_path)
    r1.register(AppConfig(
        id="bap", name="BAP", url="https://x", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    ))
    r2 = AppRegistry(base_dir=tmp_path)
    assert r2.get("bap").name == "BAP"


def test_personas_seed_round_trips(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    cfg = AppConfig(
        id="ap", name="AP", url="https://ap", brief_path="x",
        auth_provider=AuthProviderType.SUPABASE,
        auth_config={"supabase_url": "https://xyz.supabase.co"},
        personas_seed=[
            PersonaSeed(id="applicant", user_id="11111111-1111-1111-1111-111111111111"),
            PersonaSeed(id="admin",     user_id="22222222-2222-2222-2222-222222222222"),
        ],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    )
    r.register(cfg)
    r2 = AppRegistry(base_dir=tmp_path)
    got = r2.get("ap")
    assert len(got.personas_seed) == 2
    assert got.personas_seed[0].user_id.startswith("1111")
