"""Readiness check for the optional, locally approved Gosu adapter."""
import hashlib
import json
import zipfile

SHA256 = "9d57d3ec89d777d52306211aeac0bad3e8e6aca22c5a93cc5d0ae053ced038bf"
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
        if "archive" in settings:
            data = root.parent / "source.zip"
            if settings["archive"] != SHA256 or hashlib.sha256(data.read_bytes()).hexdigest() != SHA256:
                raise ValueError("archive changed")
            with zipfile.ZipFile(data) as z:
                prefix = f"hangeul-gosu-{PIN}/engine/"
                expected = {n[len(prefix):]: z.read(n) for n in z.namelist()
                            if n.startswith(prefix) and not n.endswith("/")}
                actual = {p.name: p.read_bytes() for p in (root / "engine").iterdir() if p.is_file()}
                if not expected or actual != expected:
                    raise ValueError("engine changed")
        else:
            if not (root / ".git").exists() or not python.is_file():
                raise ValueError("checkout or Python missing")
            def git(*args):
                return subprocess.run(["git", "-C", str(root), *args], check=True,
                                      capture_output=True, text=True, timeout=10).stdout.strip()
            if git("rev-parse", "HEAD") != PIN or git("status", "--porcelain", "--untracked-files=no"):
                raise ValueError("checkout version or tracked files differ")
        subprocess.run([str(python), "-I", "-B", "-c", "import sys, PIL, lxml.etree; sys.path.insert(0, sys.argv[1]); from gosu import Book", str(root / "engine")],
                       cwd=root, check=True, capture_output=True, timeout=10)
        return {"ready": True, "root": str(root), "python": str(python), "revision": PIN}
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        return {"ready": False, "fallback": "mato", "reason": type(exc).__name__}


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False))
