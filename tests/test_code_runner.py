import pytest

from core.errors import SandboxError
from tools import code_runner, sandbox


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "playground"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "main.py").write_text("print(6 * 7)")
    monkeypatch.setattr(code_runner.settings, "working_directory", root)
    return root


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake(runtime, command, timeout_seconds):
        seen.append((runtime.name, command, timeout_seconds))
        return sandbox.SandboxResult(exit_code=0, output="stdout:\n42", timed_out=False)

    monkeypatch.setattr(code_runner.sandbox, "run_in_sandbox", fake)
    return seen


def test_run_file_builds_a_relative_command_and_reports_exit_code_and_output(workspace, calls):
    result = code_runner.run_file("/sub/main.py")
    assert result.success is True
    assert result.result == "exit code: 0\nstdout:\n42"
    assert calls == [("python", ("python3", "sub/main.py"), code_runner.settings.sandbox_run_timeout_seconds)]


def test_failing_program_is_still_a_successful_tool_call(workspace, monkeypatch):
    monkeypatch.setattr(
        code_runner.sandbox,
        "run_in_sandbox",
        lambda runtime, command, timeout_seconds: sandbox.SandboxResult(1, "stderr:\nValueError: boom", False),
    )
    result = code_runner.run_file("/sub/main.py")
    assert result.success is True and result.result.startswith("exit code: 1") and "ValueError" in result.result


@pytest.mark.parametrize(("path", "message"), [
    ("/sub/main.rs", "Cannot run this file type"),
    ("/sub/missing.py", "File not found"),
    ("/../etc/passwd.py", "Invalid path"),
    ("C:/x.py", "Invalid path"),
])
def test_run_file_rejects_bad_requests_without_touching_docker(workspace, calls, path, message):
    result = code_runner.run_file(path)
    assert result.success is False and message in result.error
    assert calls == []


def test_timeout_and_unavailable_sandbox_are_failed_results(workspace, monkeypatch):
    monkeypatch.setattr(
        code_runner.sandbox, "run_in_sandbox",
        lambda runtime, command, timeout_seconds: sandbox.SandboxResult(None, "", True),
    )
    timed_out = code_runner.run_file("/sub/main.py")
    assert timed_out.success is False and "timed out after 15 seconds" in timed_out.error

    def unavailable(runtime, command, timeout_seconds):
        raise SandboxError("Docker is not running.")

    monkeypatch.setattr(code_runner.sandbox, "run_in_sandbox", unavailable)
    result = code_runner.run_file("/sub/main.py")
    assert result.success is False and "Code execution is unavailable: Docker is not running." == result.error


def test_run_tests_uses_the_framework_command_and_optional_path(workspace, calls):
    code_runner.run_tests("pytest")
    code_runner.run_tests("pytest", "/tests")
    code_runner.run_tests("node", "/web/app.test.js")
    pytest_command = ("python3", "-m", "pytest", "-q", "-p", "no:cacheprovider")
    assert calls[0] == ("python", pytest_command, code_runner.settings.sandbox_test_timeout_seconds)
    assert calls[1][1] == (*pytest_command, "tests")
    assert calls[2][:2] == ("node", ("node", "--test", "web/app.test.js"))


def test_run_tests_rejects_unknown_framework_and_bad_path(workspace, calls):
    assert code_runner.run_tests("rspec").success is False
    assert "Invalid path" in code_runner.run_tests("pytest", "/a/../b").error
    assert calls == []