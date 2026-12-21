"""Install the pinned upstream engine only during desktop setup."""
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gosu_preflight import CONFIG, PIN, SHA256, check


def install(config=CONFIG):
    if config.exists() or config.is_symlink():
        if not check(config)["ready"]:
            raise ValueError(f"Review existing registration: {config}")
        return "existing registration verified"

    url = f"https://codeload.github.com/yoorrard/hangeul-gosu/zip/{PIN}"
    with urllib.request.urlopen(url, timeout=45) as response:
        data = response.read(32 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Unexpected upstream ZIP digest")

    config.parent.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="gosu-", dir=config.parent))
    try:
        (base / "source.zip").write_bytes(data)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(base)
        root = base / f"hangeul-gosu-{PIN}"
        env = base / "venv"
        subprocess.run([sys.executable, "-I", "-m", "venv", str(env)], check=True)
        python = env / "Scripts/python.exe"
        subprocess.run([str(python), "-I", "-m", "pip", "install", "--only-binary=:all:",
                        "--disable-pip-version-check", "--retries", "1",
                        "Pillow==13.0.0", "lxml==6.1.3"], check=True)
        candidate = base / "registration.json"
        candidate.write_text(json.dumps(dict(root=str(root), python=str(python),
                                             archive=SHA256)), encoding="utf-8")
        if not check(candidate)["ready"]:
            raise RuntimeError("Engine validation failed")
        candidate.rename(config)  # Windows refuses to replace an existing registration.
    except BaseException:
        shutil.rmtree(base)
        raise
    return "installed and verified"


if __name__ == "__main__":
    print("Gosu:", install())
