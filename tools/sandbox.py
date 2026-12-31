"""Run code in a throwaway Docker container: no network, resource limits, a copy of the workspace.

Code kabhi asli playground pe nahi chalta: har run ek temp copy pe hota hai aur copy discard hoti hai,
isliye chalne wala code files delete ya overwrite karke file-tool gates ko bypass nahi kar sakta.
"""

#  Docker Sandbox Runner (`tools/sandbox.py`)

# Central execution manager for running LLM-generated code inside isolated Docker containers.

# - Creates a fresh temporary playground copy for every execution; skips symlinks/junctions and enforces workspace size limits.
# - Selects the appropriate runtime and Docker image based on file extension/framework.
# - Applies mandatory security restrictions: network disabled, limited CPU/RAM/PIDs, non-root user, read-only root filesystem and restricted capabilities.
# - Uses container-side `timeout -k 2` and host-side subprocess timeout with explicit `docker kill` and `docker rm -f` cleanup.
# - Streams stdout/stderr, retains only capped output and discards excess without unbounded memory growth.
# - Handles missing Docker, stopped daemon and missing images through structured `SandboxError` messages.
# - Always attempts to remove containers and discard temporary workspaces, including on failures and timeouts.

# **Goal:** Safe, reproducible and disposable code execution without exposing the original playground or host environment to generated code.

import logging
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from core.config import settings
from core.errors import SandboxError

logger = logging.getLogger(__name__)

TIMEOUT_EXIT_CODE = 124  # coreutils `timeout` ka exit code
DOCKER_ERROR_EXIT_CODE = 125  # `docker run` khud fail hua (daemon band, image nahi mili...)
TIMEOUT_KILL_AFTER_SECONDS = 2  # TERM ke baad itni der mein KILL


@dataclass(frozen=True)
class Runtime:
    """Ek language ki configuration. Naya stack = yahan ek aur entry (aur ek image)."""
    name: str
    image: str
    extensions: tuple[str, ...]
    run_command: tuple[str, ...]  # file ka path is command ke end mein judta hai
    test_commands: dict[str, tuple[str, ...]] = field(default_factory=dict)  # framework -> command


RUNTIMES: tuple[Runtime, ...] = (
    Runtime(
        name="python",
        image=settings.sandbox_image,
        extensions=(".py",),
        run_command=("python3",),
        test_commands={"pytest": ("python3", "-m", "pytest", "-q", "-p", "no:cacheprovider")},
    ),
    Runtime(
        name="node",
        image=settings.sandbox_image,
        extensions=(".js", ".mjs"),
        run_command=("node",),
        test_commands={"node": ("node", "--test")},
    ),
)


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int | None  # None: timeout ke baad kill hua
    output: str
    timed_out: bool


def runtime_for_path(path: str) -> Runtime | None:
    suffix = Path(path).suffix.lower()
    return next((runtime for runtime in RUNTIMES if suffix in runtime.extensions), None)


def runtime_for_framework(framework: str) -> tuple[Runtime, tuple[str, ...]] | None:
    for runtime in RUNTIMES:
        if framework in runtime.test_commands:
            return runtime, runtime.test_commands[framework]
    return None


def docker_args(
    *,
    name: str,
    mount_dir: Path,
    runtime: Runtime,
    command: tuple[str, ...],
    timeout_seconds: int,
) -> list[str]:
    """`docker` ke baad ke arguments. List hai, shell nahi, toh path aur code mein special characters safe hain."""
    memory = f"{settings.sandbox_memory_mb}m"
    return [
        "run", "--rm", "--name", name,
        "--network", "none",
        "--memory", memory, "--memory-swap", memory,
        "--cpus", str(settings.sandbox_cpus),
        "--pids-limit", str(settings.sandbox_pids_limit),
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--read-only", "--tmpfs", "/tmp:size=64m",
        "--user", "1000:1000",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "--mount", f"type=bind,source={mount_dir},target=/work",
        "-w", "/work",
        runtime.image,
        "timeout", "-k", str(TIMEOUT_KILL_AFTER_SECONDS), str(timeout_seconds),
        *command,
    ]


def _is_link(path: str) -> bool:
    return os.path.islink(path) or os.path.isjunction(path)


def _tree_size(root: Path) -> int:
    total = 0
    for folder, _, files in os.walk(root, followlinks=False):
        for name in files:
            full = os.path.join(folder, name)
            if not _is_link(full):
                total += os.lstat(full).st_size
    return total


def _copy_workspace(source: Path, destination: Path) -> None:
    """Playground ki copy. Symlinks aur junctions chhod diye jaate hain (bahar ka data copy na ho)."""
    if _tree_size(source) > settings.sandbox_max_copy_mb * 1024 * 1024:
        raise SandboxError(f"Workspace is larger than {settings.sandbox_max_copy_mb} MB, too big to copy into the sandbox.")

    def skip_links(folder: str, names: list[str]) -> list[str]:
        return [name for name in names if _is_link(os.path.join(folder, name))]

    try:
        shutil.copytree(source, destination, ignore=skip_links)
    except (OSError, shutil.Error) as exc:
        raise SandboxError(f"Could not copy the workspace into the sandbox: {exc}") from exc


def _run_capped(args: list[str], timeout: float, max_bytes: int) -> tuple[int, str, str, bool]:
    """Process chalao; stdout/stderr ko max_bytes tak hi memory mein rakho (baaki padhke phenk do).

    Timeout pe process kill hota hai aur TimeoutExpired uthta hai.
    Returns (exit_code, stdout, stderr, truncated).
    """
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    buffers = (bytearray(), bytearray())
    truncated = threading.Event()

    def drain(stream, buffer: bytearray) -> None:
        for chunk in iter(lambda: stream.read(8192), b""):
            room = max_bytes - len(buffer)
            if room > 0:
                buffer.extend(chunk[:room])
            if len(chunk) > room:
                truncated.set()

    threads = [
        threading.Thread(target=drain, args=(process.stdout, buffers[0]), daemon=True),
        threading.Thread(target=drain, args=(process.stderr, buffers[1]), daemon=True),
    ]
    for thread in threads:
        thread.start()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise
    finally:
        for thread in threads:
            thread.join(timeout=2)

    stdout, stderr = (bytes(buffer).decode("utf-8", errors="replace") for buffer in buffers)
    return process.returncode, stdout, stderr, truncated.is_set()


def _kill_container(name: str) -> None:
    """subprocess timeout sirf docker CLI ko maarta hai, container ko nahi: ise alag se maarna padta hai."""
    for args in (["kill", name], ["rm", "-f", name]):
        try:
            subprocess.run(["docker", *args], capture_output=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            logger.warning("Could not run 'docker %s'", " ".join(args), exc_info=True)


def _format_output(stdout: str, stderr: str, truncated: bool) -> str:
    sections = []
    if stdout.strip():
        sections.append(f"stdout:\n{stdout.rstrip()}")
    if stderr.strip():
        sections.append(f"stderr:\n{stderr.rstrip()}")
    text = "\n".join(sections) or "(no output)"
    return text + ("\n[output truncated]" if truncated else "")


def _docker_problem(exit_code: int, stderr: str) -> str | None:
    """Docker khud kharab ho toh ek saaf wajah, warna None (program ka apna error hai)."""
    lowered = stderr.lower()
    if "cannot connect to the docker daemon" in lowered or "error during connect" in lowered:
        return "Docker is not running."
    if "unable to find image" in lowered or "pull access denied" in lowered:
        return f"The sandbox image '{settings.sandbox_image}' is missing. Build it with: docker build -t {settings.sandbox_image} docker/sandbox"
    if exit_code == DOCKER_ERROR_EXIT_CODE:
        return "Docker could not start the container: " + (stderr.strip().splitlines() or ["unknown error"])[0][:200]
    return None


def run_in_sandbox(runtime: Runtime, command: tuple[str, ...], timeout_seconds: int) -> SandboxResult:
    """Workspace copy karo, container mein `command` chalao, copy discard karo.

    Raises SandboxError agar Docker use nahi ho sakta (install nahi, band, image nahi).
    """
    scratch = Path(tempfile.mkdtemp(prefix="sandbox-"))
    work = scratch / "work"
    name = f"sandbox-{uuid.uuid4().hex[:12]}"
    try:
        _copy_workspace(Path(settings.working_directory), work)
        args = docker_args(
            name=name, mount_dir=work, runtime=runtime, command=command, timeout_seconds=timeout_seconds
        )
        try:
            exit_code, stdout, stderr, truncated = _run_capped(
                ["docker", *args],
                timeout=timeout_seconds + settings.sandbox_grace_seconds,
                max_bytes=settings.sandbox_max_output_bytes,
            )
        except FileNotFoundError as exc:
            raise SandboxError("Docker is not installed or not on PATH.") from exc
        except subprocess.TimeoutExpired:
            _kill_container(name)
            return SandboxResult(exit_code=None, output="", timed_out=True)

        problem = _docker_problem(exit_code, stderr)
        if problem:
            raise SandboxError(problem)
        return SandboxResult(
            exit_code=exit_code,
            output=_format_output(stdout, stderr, truncated),
            timed_out=exit_code == TIMEOUT_EXIT_CODE,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)