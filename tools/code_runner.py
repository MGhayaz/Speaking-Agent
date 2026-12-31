"""run_file / run_tests tools: allowlisted code execution inside the Docker sandbox."""
from core.config import settings
from core.errors import SandboxError
from models.schemas import ToolResult
from tools import sandbox
from tools.filesystem import file_exists
from tools.paths import PathError, normalize_virtual_path

#model ko exit code aur output milta hai, warna har fail hone wala test turn ko partial_failure bana deta
def _failure(error: str) -> ToolResult:
    return ToolResult(success=False, error=error)


def _supported_extensions() -> str:
    return ", ".join(ext for runtime in sandbox.RUNTIMES for ext in runtime.extensions)


def _run(runtime: sandbox.Runtime, command: tuple[str, ...], timeout_seconds: int) -> ToolResult:
    try:
        result = sandbox.run_in_sandbox(runtime, command, timeout_seconds)
    except SandboxError as exc:
        return _failure(f"Code execution is unavailable: {exc}")
    if result.timed_out:
        return _failure(f"The run timed out after {timeout_seconds} seconds and was stopped.")
    # Program ka non-zero exit tool ki failure nahi hai: model ko exit code aur output chahiye.
    return ToolResult(success=True, result=f"exit code: {result.exit_code}\n{result.output}")


def run_file(path: str) -> ToolResult:
    try:
        normalized = normalize_virtual_path(path)
        exists = file_exists(normalized)
    except (PathError, OSError) as exc:
        return _failure(f"Invalid path: {exc}")
    runtime = sandbox.runtime_for_path(normalized)
    if runtime is None:
        return _failure(f"Cannot run this file type. Supported: {_supported_extensions()}")
    if not exists:
        return _failure(f"File not found: {normalized}")
    command = (*runtime.run_command, normalized.lstrip("/"))
    return _run(runtime, command, settings.sandbox_run_timeout_seconds)


def run_tests(framework: str, path: str = "/") -> ToolResult:
    found = sandbox.runtime_for_framework(framework)
    if found is None:
        return _failure(f"Unknown test framework '{framework}'.")
    runtime, base_command = found
    try:
        target = normalize_virtual_path(path).lstrip("/")
    except PathError as exc:
        return _failure(f"Invalid path: {exc}")
    command = (*base_command, target) if target else base_command
    return _run(runtime, command, settings.sandbox_test_timeout_seconds)