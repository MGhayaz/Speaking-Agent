"""Step 4a spike: Docker sandbox ke mechanics Windows pe check karo (koi app code use nahi hota).

Run: python -m scripts.docker_spike
Pehli baar image pull hoti hai (python:3.12-slim, ~50 MB). Har check PASS/FAIL print karta hai.
"""

"""Ye 8 checks karta hai, har ek PASS/FAIL print karta hai, aur wahi safety flags use karta hai jo asli runner mein aayenge:

Docker daemon chal raha hai.
Saare safety flags ke saath basic run (print(6*7) → 42).
Network band hai (urllib BLOCKED).
Root filesystem read-only hai.
Bind mount read aur write dono karta hai, aur path mein jaan-boojh ke space hai (sandbox-spike ...), kyunki Windows paths pe yahi toot-ta hai.
Memory limit (128 MB pe 600 MB maangne wala code mara jaata hai).
Timeout + docker kill ke baad koi container bacha nahi.
Saath mein --user 1000:1000 ke saath bind mount pe write bhi isi check 5 se verify hota hai (Docker Desktop pe permissions ka jhanjhat yahi pakdega)."""
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

IMAGE = "python:3.12-slim"

# Yehi flags asli runner mein bhi lagenge.
SAFE_FLAGS = [
    "--rm",
    "--network", "none",
    "--memory", "256m", "--memory-swap", "256m",
    "--cpus", "1",
    "--pids-limit", "128",
    "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges",
    "--read-only", "--tmpfs", "/tmp",
    "--user", "1000:1000",
    "-e", "PYTHONDONTWRITEBYTECODE=1",
]

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    # args ki list: koi shell nahi, toh path ya code mein special characters safe hain
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def run_in_container(code: str, workdir: Path | None = None, extra: list[str] | None = None,
                     flags: list[str] | None = None, timeout: float = 60) -> subprocess.CompletedProcess:
    command = ["run", *(SAFE_FLAGS if flags is None else flags), *(extra or [])]
    if workdir is not None:
        command += ["--mount", f"type=bind,source={workdir},target=/work", "-w", "/work"]
    return docker(*command, IMAGE, "python", "-c", code, timeout=timeout)


def main() -> int:
    if shutil.which("docker") is None:
        print("docker command not found. Docker Desktop install aur PATH check karo.")
        return 1

    server = docker("version", "--format", "{{.Server.Version}}")
    if server.returncode != 0:
        print("Docker daemon nahi chal raha. Docker Desktop kholo.\n", server.stderr[:300])
        return 1
    record("daemon running", True, f"server {server.stdout.strip()}")

    pull = docker("pull", IMAGE, timeout=300)
    record("image available", pull.returncode == 0, IMAGE if pull.returncode == 0 else pull.stderr[:200])
    if pull.returncode != 0:
        return 1

    out = run_in_container("print(6 * 7)")
    record("basic run with all safety flags", out.returncode == 0 and out.stdout.strip() == "42",
           f"stdout={out.stdout.strip()!r} stderr={out.stderr.strip()[:120]!r}")

    net = run_in_container(
        "import urllib.request\n"
        "try:\n    urllib.request.urlopen('http://example.com', timeout=3); print('REACHED')\n"
        "except Exception as exc:\n    print('BLOCKED', type(exc).__name__)"
    )
    record("network is blocked", "BLOCKED" in net.stdout and "REACHED" not in net.stdout, net.stdout.strip()[:80])

    ro = run_in_container(
        "try:\n    open('/etc/pwned', 'w').write('x'); print('WROTE')\n"
        "except Exception as exc:\n    print('READONLY', type(exc).__name__)"
    )
    record("root filesystem is read-only", "READONLY" in ro.stdout, ro.stdout.strip()[:80])

    work = Path(tempfile.mkdtemp(prefix="sandbox-spike "))  # jaan-boojh ke space wala naam
    try:
        (work / "hello.txt").write_text("hello", encoding="utf-8")
        mount = run_in_container(
            "open('/work/out.txt', 'w').write(open('/work/hello.txt').read().upper())", workdir=work
        )
        written = (work / "out.txt").read_text(encoding="utf-8") if (work / "out.txt").exists() else None
        record("bind mount read and write works (path with a space)", mount.returncode == 0 and written == "HELLO",
               f"out.txt={written!r} stderr={mount.stderr.strip()[:150]!r}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    low_memory = ["128m" if flag == "256m" else flag for flag in SAFE_FLAGS]
    memory = run_in_container("x = bytearray(600 * 1024 * 1024)\nprint('ALLOCATED')", flags=low_memory)
    record("memory limit kills a hog", memory.returncode == 137 and "ALLOCATED" not in memory.stdout,
           f"exit={memory.returncode}")

    name = f"sandbox-spike-{uuid.uuid4().hex[:8]}"
    timed_out = False
    try:
        run_in_container("while True:\n    pass", extra=["--name", name], timeout=4)
    except subprocess.TimeoutExpired:
        timed_out = True
    docker("kill", name)  # subprocess timeout sirf docker CLI ko maarta hai, container ko nahi
    docker("rm", "-f", name)
    left = docker("ps", "-a", "--filter", f"name={name}", "--format", "{{.Names}}")
    record("timeout + docker kill leaves no container behind", timed_out and left.stdout.strip() == "",
           f"timed_out={timed_out} leftover={left.stdout.strip()!r}")

    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())