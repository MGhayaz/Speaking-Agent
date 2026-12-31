from models.schemas import (
    DeletePathArgs,
    EditFileArgs,
    ListFilesArgs,
    ReadFileArgs,
    ToolDefinition,
    WeatherArgs,
    WriteFileArgs,
    EndSessionArgs,
    WebSearchArgs,
    RunFileArgs,
    RunTestsArgs,

)
from tools.filesystem import delete_path, edit_file, list_files, read_file, write_file
from core.config import settings
from tools.web_search import web_search
from tools.code_runner import run_file, run_tests
from tools.policy import writes_over_existing_file,code_run_needs_confirmation
from tools.weather import weather
from tools.session import end_session

TOOL_REGISTRY: dict[str, ToolDefinition] = {
    "weather": ToolDefinition(
        function=weather,
        schemas=WeatherArgs,
        description="Get current weather of a city.",
        requires_confirmation=False,
    ),
    "list_files": ToolDefinition(
        function=list_files,
        schemas=ListFilesArgs,
        description="List files and folders in a workspace directory. Paths start with '/', the workspace root.",
        requires_confirmation=False,
    ),
    "read_file": ToolDefinition(
        function=read_file,
        schemas=ReadFileArgs,
        description="Read a UTF-8 text file from the workspace, in pages of lines.",
        requires_confirmation=False,
    ),
    "write_file": ToolDefinition(
        function=write_file,
        schemas=WriteFileArgs,
        description="Create a text file in the workspace, or overwrite an existing one (overwriting needs user confirmation).",
        requires_confirmation=True,
        confirm_when=writes_over_existing_file,
    ),
    "edit_file": ToolDefinition(
        function=edit_file,
        schemas=EditFileArgs,
        description="Replace one exact piece of text in a workspace file. Always needs user confirmation.",
        requires_confirmation=True,
    ),
    "delete_path": ToolDefinition(
        function=delete_path,
        schemas=DeletePathArgs,
        description="Delete a file, or a folder with everything inside it. Always needs user confirmation.",
        requires_confirmation=True,
    ),
    "end_session": ToolDefinition(
    function=end_session,
    schemas=EndSessionArgs,
    description="End the conversation. Call only when the user clearly says goodbye or asks to stop or close the assistant.",
    requires_confirmation=False,
    ),
}
if settings.web_search_available: # these tools are made on optional way isliye ek if condition me check
    TOOL_REGISTRY["web_search"] = ToolDefinition(
        function=web_search,
        schemas=WebSearchArgs,
        description="Search the web for current information. Returns a few result titles, source domains and short snippets.",
        requires_confirmation=False,
    )

if settings.code_run_enabled:  # these tools are made on optional way isliye ek if condition me check
    TOOL_REGISTRY["run_file"] = ToolDefinition(
        function=run_file,
        schemas=RunFileArgs,
        description="Run a Python (.py) or JavaScript (.js) file from the workspace in an isolated sandbox with no internet. Returns the exit code and the output. Changes made by the code are discarded.",
        requires_confirmation=True,
        confirm_when=code_run_needs_confirmation,
    )
    TOOL_REGISTRY["run_tests"] = ToolDefinition(
        function=run_tests,
        schemas=RunTestsArgs,
        description="Run pytest (Python) or node tests (JavaScript) in an isolated sandbox with no internet. Returns the exit code and the output.",
        requires_confirmation=True,
        confirm_when=code_run_needs_confirmation,
    )