import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.errors import SandboxError
from tools import sandbox

PYTHON = sandbox.RUNTIMES[0]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "playground"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "main.py").write_text("print(6 * 7)")
    (root / "notes.txt").write_text("hello")
    monkeypatch.setattr(sandbox.settings, "working_directory", root)
    return root


# ---------- runtime configuration ----------

def test_runtime_is_chosen_by_extension_and_by_framework():
    assert sandbox.runtime_for_path("/a/b.PY").name == "python"
    assert sandbox.runtime_for_path("/a/b.js").name == "node"
    assert sandbox.runtime_for_path("/a/b.rs") is None
    runtime, command = sandbox.runtime_for_framework("pytest")
    assert runtime.name == "python" and command[:3] == ("python3", "-m", "pytest")
    assert sandbox.runtime_for_framework("rspec") is None


# ---------- docker command ----------

def test_docker_args_carry_every_safety_flag_and_no_shell(tmp_path):
    mount = tmp_path / "it's a $dir"
    args = sandbox.docker_args(
        name="sandbox-abc", mount_dir=mount, runtime=PYTHON, command=("python3", "sub/main.py"), timeout_seconds=15
    )
    joined = " ".join(args)
    for expected in (
        "--rm", "--name sandbox-abc", "--network none", "--memory 512m", "--memory-swap 512m",
        "--cap-drop ALL", "--security-opt no-new-privileges", "--read-only", "--user 1000:1000", "-w /work",
    ):
        assert expected in joined
    assert f"type=bind,source={mount},target=/work" in args  # path ek hi argument hai
    assert args[-6:] == ["timeout", "-k", "2", "15", "python3", "sub/main.py"]
    assert "sh" not in args and "-c" not in args


# ---------- workspace copy ----------

def test_copy_keeps_files_and_skips_links(workspace, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("SECRET")
    try:
        (workspace / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks need extra privileges on this machine")

    destination = tmp_path / "copy"
    sandbox._copy_workspace(workspace, destination)

    assert (destination / "sub" / "main.py").read_text() == "print(6 * 7)"
    assert not (destination / "link.txt").exists()


def test_copy_refuses_a_workspace_over_the_size_cap(workspace, tmp_path, monkeypatch):
    (workspace / "big.bin").write_bytes(b"x" * 2_000_000)
    monkeypatch.setattr(sandbox.settings, "sandbox_max_copy_mb", 1)
    with pytest.raises(SandboxError, match="too big"):
        sandbox._copy_workspace(workspace, tmp_path / "copy")


# ---------- bounded process runner ----------

def test_run_capped_keeps_only_the_first_bytes_and_reports_truncation():
    code = "import sys; sys.stdout.write('x' * 3_000_000); sys.stderr.write('err')"
    exit_code, stdout, stderr, truncated = sandbox._run_capped([sys.executable, "-c", code], timeout=20, max_bytes=1000)
    assert exit_code == 0
    assert len(stdout) == 1000 and stderr == "err" and truncated is True


def test_run_capped_kills_a_process_that_outlives_the_timeout():
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        sandbox._run_capped([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5, max_bytes=1000)
    assert time.monotonic() - started < 10


# ---------- run_in_sandbox (docker faked) ----------

def fake_run(monkeypatch, result=None, error=None):
    seen = {}

    def run_capped(args, timeout, max_bytes):
        mount = next(a for a in args if a.startswith("type=bind"))
        seen["mount"] = Path(mount.split("source=")[1].split(",target=")[0])
        seen["copied"] = (seen["mount"] / "sub" / "main.py").exists()
        seen["timeout"] = timeout
        if error:
            raise error
        return result

    monkeypatch.setattr(sandbox, "_run_capped", run_capped)
    return seen


def test_successful_run_returns_output_and_discards_the_copy(workspace, monkeypatch):
    seen = fake_run(monkeypatch, result=(0, "42\n", "", False))

    result = sandbox.run_in_sandbox(PYTHON, ("python3", "sub/main.py"), 15)

    assert (result.exit_code, result.timed_out) == (0, False)
    assert result.output == "stdout:\n42"
    assert seen["copied"] is True
    assert not seen["mount"].parent.exists()  # temp scratch hat gaya
    assert seen["timeout"] == 15 + sandbox.settings.sandbox_grace_seconds
    assert (workspace / "sub" / "main.py").exists()  # asli playground ko kuch nahi hua


def test_timeout_exit_code_marks_the_run_as_timed_out(workspace, monkeypatch):
    fake_run(monkeypatch, result=(124, "", "", False))
    assert sandbox.run_in_sandbox(PYTHON, ("python3", "x.py"), 15).timed_out is True


def test_cli_timeout_kills_the_container(workspace, monkeypatch):
    fake_run(monkeypatch, error=subprocess.TimeoutExpired("docker", 25))
    killed = []
    monkeypatch.setattr(sandbox, "_kill_container", killed.append)

    result = sandbox.run_in_sandbox(PYTHON, ("python3", "x.py"), 15)

    assert result.timed_out is True and result.exit_code is None
    assert len(killed) == 1 and killed[0].startswith("sandbox-")


@pytest.mark.parametrize(("outcome", "message"), [
    (FileNotFoundError("docker"), "not installed"),
    ((1, "", "error during connect: the docker daemon is not running", False), "not running"),
    ((125, "", "Unable to find image 'speaking-agent-sandbox:latest' locally", False), "docker build"),
    ((125, "", "docker: invalid reference format", False), "could not start"),
])
def test_docker_problems_become_one_clear_sandbox_error(workspace, monkeypatch, outcome, message):
    if isinstance(outcome, Exception):
        fake_run(monkeypatch, error=outcome)
    else:
        fake_run(monkeypatch, result=outcome)
    with pytest.raises(SandboxError, match=message):
        sandbox.run_in_sandbox(PYTHON, ("python3", "x.py"), 15)


def test_program_errors_are_not_docker_problems(workspace, monkeypatch):
    fake_run(monkeypatch, result=(1, "", "Traceback ... NameError", False))
    result = sandbox.run_in_sandbox(PYTHON, ("python3", "x.py"), 15)
    assert result.exit_code == 1 and "NameError" in result.output


def test_output_formatting():
    assert sandbox._format_output("", "", False) == "(no output)"
    assert sandbox._format_output("a", "b", True) == "stdout:\na\nstderr:\nb\n[output truncated]"