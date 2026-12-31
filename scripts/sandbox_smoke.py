"""Step 4b smoke: asli Docker ke saath run_in_sandbox ke raaste.

Pehle image banao: docker build -t speaking-agent-sandbox:latest docker/sandbox
Run: python -m scripts.sandbox_smoke
Asli playground ko kuch nahi hota: kaam ek temp workspace mein hota hai.
"""
import sys
import tempfile
from pathlib import Path

from core.errors import SandboxError
from tools import sandbox

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def run(workspace: Path, runtime, command: tuple[str, ...], timeout: int = 15):
    sandbox.settings.working_directory = workspace
    return sandbox.run_in_sandbox(runtime, command, timeout)


def main() -> int:
    python, node = sandbox.RUNTIMES[0], sandbox.RUNTIMES[1]
    with tempfile.TemporaryDirectory(prefix="sandbox smoke ") as tmp:  # jaan-boojh ke space wala naam
        workspace = Path(tmp)
        files = {
            "hello.py": "print(6 * 7)",
            "hello.js": "console.log(6 * 7)",
            "test_ok.py": "def test_ok():\n    assert 6 * 7 == 42\n",
            "boom.py": "raise ValueError('boom')",
            "loop.py": "while True:\n    pass",
            "net.py": "import urllib.request\ntry:\n    urllib.request.urlopen('http://example.com', timeout=3); print('REACHED')\nexcept Exception as exc:\n    print('BLOCKED', type(exc).__name__)",
            "leak.py": "open('leak.txt', 'w').write('x'); open('notes.txt', 'w').write('CHANGED')",
            "flood.py": "print('x' * 5_000_000)",
        }
        for name, content in files.items():
            (workspace / name).write_text(content, encoding="utf-8")
        (workspace / "notes.txt").write_text("original", encoding="utf-8")

        try:
            result = run(workspace, python, ("python3", "hello.py"))
        except SandboxError as exc:
            print(f"Sandbox unavailable: {exc}")
            return 1
        record("python runs", result.exit_code == 0 and "42" in result.output, result.output[:60])

        result = run(workspace, node, ("node", "hello.js"))
        record("node runs", result.exit_code == 0 and "42" in result.output, result.output[:60])

        result = run(workspace, python, python.test_commands["pytest"] + ("test_ok.py",), timeout=60)
        record("pytest runs", result.exit_code == 0 and "1 passed" in result.output, result.output[-60:])

        result = run(workspace, python, ("python3", "boom.py"))
        record("program error is reported, not hidden", result.exit_code != 0 and "ValueError" in result.output, f"exit={result.exit_code}")

        result = run(workspace, python, ("python3", "loop.py"), timeout=3)
        record("infinite loop times out", result.timed_out, f"exit={result.exit_code}")

        result = run(workspace, python, ("python3", "net.py"))
        record("network is blocked", "BLOCKED" in result.output and "REACHED" not in result.output, result.output[:60])

        run(workspace, python, ("python3", "leak.py"))
        record(
            "writes inside the sandbox are discarded",
            not (workspace / "leak.txt").exists() and (workspace / "notes.txt").read_text() == "original",
        )

        result = run(workspace, python, ("python3", "flood.py"))
        record("output flood is capped", "[output truncated]" in result.output and len(result.output) < 100_000, f"{len(result.output)} chars")

    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())