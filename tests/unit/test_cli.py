from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from new_app_agent.cli import main


def test_help():
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "plan" in result.output
    assert "execute" in result.output


def test_plan_command_invokes_planner(tmp_path, monkeypatch):
    brief = tmp_path / "brief.md"
    brief.write_text("## Permissions\n- admin only", encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("TEST_MODE_HMAC_SECRET", "shh")
    plan_path = tmp_path / "test-plan.yaml"

    fake_plan = MagicMock()
    fake_plan.personas = []
    fake_plan.scenarios = []
    fake_plan.concerns = []

    with patch("new_app_agent.cli.plan_from_brief", return_value=fake_plan) as p, \
         patch("new_app_agent.cli.dump_plan") as d, \
         patch("new_app_agent.cli.anthropic.Anthropic"):
        runner = CliRunner()
        result = runner.invoke(main, [
            "plan",
            "--brief", str(brief),
            "--url", "https://x.local",
            "--out", str(plan_path),
        ])
    assert result.exit_code == 0, result.output
    p.assert_called_once()
    d.assert_called_once()
