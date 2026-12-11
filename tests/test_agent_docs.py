from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTS = REPO_ROOT / "AGENTS.md"
CLAUDE = REPO_ROOT / "CLAUDE.md"


def test_agents_and_claude_md_are_byte_identical():
    assert AGENTS.read_bytes() == CLAUDE.read_bytes()


def test_agents_md_has_agent_roles_section():
    assert "Agent roles" in AGENTS.read_text(encoding="utf-8")


def test_agents_md_has_safety_rules_section():
    assert "Safety rules" in AGENTS.read_text(encoding="utf-8")
