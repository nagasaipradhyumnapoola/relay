"""Build-time-only, hash-pinned local AI provisioning. Never downloads at runtime."""
from __future__ import annotations
import hashlib
import pathlib
import shutil
import tempfile
import time
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1] / "models" / "local"
MODEL_REV = "52d6c8ffea26cc873ac5ad116f8631268d7eb503"
MODEL_BASE = "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/" + MODEL_REV + "/"
ASSETS = (
    ("Qwen3VL-2B-Instruct-Q4_K_M.gguf", MODEL_BASE + "Qwen3VL-2B-Instruct-Q4_K_M.gguf",
     "089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae"),
    ("mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf", MODEL_BASE + "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf",
     "f9a68fabba69c3b81e153367b2c7521030b0fa8bb0de400c9599c8e6725f9c82"),
    ("llama-runtime.zip", "https://github.com/ggml-org/llama.cpp/releases/download/b13171/llama-b13171-bin-win-cpu-x64.zip",
     "5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef"),
)


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get(path, url, sha):
    if path.is_file() and digest(path) == sha:
        return
    temp = path.with_suffix(path.suffix + ".part")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Relay release builder"}), timeout=90) as response, temp.open("wb") as output:
                shutil.copyfileobj(response, output, length=1024*1024)
            if digest(temp) != sha:
                raise ValueError("SHA-256 mismatch for " + path.name)
            temp.replace(path)
            print("Verified", path.name, path.stat().st_size, flush=True)
            return
        except Exception:
            temp.unlink(missing_ok=True)
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, url, sha in ASSETS:
        get(ROOT / name, url, sha)
    runtime = ROOT / "runtime"
    runtime.mkdir(exist_ok=True)
    with zipfile.ZipFile(ROOT / "llama-runtime.zip") as archive:
        for entry in archive.infolist():
            # Use basename only; no archive paths can escape the dedicated runtime.
            name = pathlib.PurePosixPath(entry.filename).name
            if name.lower() == "llama-server.exe" or name.lower().endswith(".dll") or name.lower().startswith(("license", "notice")):
                with archive.open(entry) as source, (runtime / name).open("wb") as target:
                    shutil.copyfileobj(source, target)
    assert (runtime / "llama-server.exe").is_file(), "Pinned runtime missing llama-server"
    # Standard license texts and upstream attribution travel with all copies.
    import urllib.request as req
    with req.urlopen("https://www.apache.org/licenses/LICENSE-2.0.txt", timeout=30) as response:
        (ROOT / "Qwen-LICENSE.txt").write_bytes(response.read())
    with req.urlopen("https://raw.githubusercontent.com/ggml-org/llama.cpp/b13171/LICENSE", timeout=30) as response:
        (ROOT / "llama.cpp-LICENSE.txt").write_bytes(response.read())
    (ROOT / "AI-NOTICE.txt").write_text(
        "Qwen3-VL-2B-Instruct-GGUF (Qwen Team), Apache-2.0, revision " + MODEL_REV +
        "\nhttps://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF\n"
        "llama.cpp b13171, MIT, ggml-org\nhttps://github.com/ggml-org/llama.cpp\n",
        encoding="utf-8")
    (ROOT / "llama-runtime.zip").unlink()


if __name__ == "__main__":
    main()
