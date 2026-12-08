"""Readiness check for the optional, locally approved Gosu adapter."""
import json
from pathlib import Path
import subprocess

PIN = "c04884048e776785e9a146767b0908640e0ea742"
CONFIG = Path.home() / ".config" / "hancom-desktop" / "gosu.json"


def check(config=CONFIG):
    try:
        settings = json.loads(config.read_text(encoding="utf-8"))
        root, python = (Path(settings[k]) for k in ("root", "python"))
        if not root.is_absolute() or not python.is_absolute():
            raise ValueError("absolute paths required")
        if not (root / ".git").exists() or not python.is_file():
            raise ValueError("checkout or Python missing")
        def git(*args):
            return subprocess.run(["git", "-C", str(root), *args], check=True,
                                  capture_output=True, text=True, timeout=10).stdout.strip()
        if git("rev-parse", "HEAD") != PIN or git("status", "--porcelain", "--untracked-files=no"):
            raise ValueError("checkout version or tracked files differ")
        subprocess.run([str(python), "-I", "-B", "-c", "import PIL, lxml.etree"],
                       cwd=root, check=True, capture_output=True, timeout=10)
        return {"ready": True, "root": str(root), "python": str(python), "revision": PIN}
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        return {"ready": False, "fallback": "mato", "reason": type(exc).__name__}


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False))
