from models.schemas import ToolDefinition
from tools.filesystem import file_exists
from core.config import settings


def writes_over_existing_file(arguments: dict) -> bool:
    """write_file sirf tab confirm maangta hai jab existing file overwrite ho."""
    try:
        return file_exists(arguments.get("path", ""))
    except (ValueError, OSError):
        return False  # invalid path: tool khud reject karega, kuch touch nahi hota

def code_run_needs_confirmation(arguments: dict) -> bool:
    """Code run tab tak ungated jab tak CODE_RUN_CONFIRM=true na ho."""
    return settings.code_run_confirm

def requires_confirmation(
    tool_definition: ToolDefinition,
    arguments: dict,
) -> bool:
    if not tool_definition.requires_confirmation:
        return False
    if tool_definition.confirm_when is None:
        return True
    return tool_definition.confirm_when(arguments)