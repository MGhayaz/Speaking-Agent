from core.config import settings
from prompts.system import SYSTEM_PROMPT
from tools.registry import TOOL_REGISTRY


def test_code_tools_follow_the_switch():
    for name in ("run_file", "run_tests"):
        assert (name in TOOL_REGISTRY) == settings.code_run_enabled


def test_prompt_matches_the_switch():
    assert ("run_file(" in SYSTEM_PROMPT) == settings.code_run_enabled
    assert ("You cannot run code" in SYSTEM_PROMPT) == (not settings.code_run_enabled)