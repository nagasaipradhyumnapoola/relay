"""Build and verify a complete offline Windows portable ZIP."""
import pathlib
import sys
import zipfile
root = pathlib.Path(__file__).resolve().parent.parent
dist = root / "dist" / "relay"
out = pathlib.Path(sys.argv[1]).resolve()
assert (dist / "relay.exe").is_file() and (dist / "relay-cli.exe").is_file()
assert (dist / "_internal" / "python312.dll").is_file()
voice = "en_US-ljspeech-medium.onnx"
assert (root / "models" / "piper" / voice).is_file()
assert any((root / "models" / "whisper").rglob("*.bin"))
local = root / "models" / "local"
assert (local / "runtime" / "llama-server.exe").is_file()
assert (local / "Qwen3VL-2B-Instruct-Q4_K_M.gguf").is_file()
assert (local / "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf").is_file()
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=5, allowZip64=True) as z:
    for p in sorted(dist.rglob("*")):
        if p.is_file():
            rel = p.relative_to(dist)
            if any(x.lower() in {".env",".git","__pycache__"} for x in rel.parts) or rel.parts[0] == "models":
                continue
            z.write(p, rel.as_posix())
    for name in (voice, voice + ".json"):
        z.write(root / "models" / "piper" / name, "models/piper/" + name)
    for category in ("whisper", "local"):
        folder = root / "models" / category
        for f in sorted(folder.rglob("*")):
            if f.is_file() and not any(part in {".locks"} for part in f.relative_to(folder).parts) and f.suffix != ".part":
                z.write(f, "models/" + category + "/" + f.relative_to(folder).as_posix(),
                        compresslevel=1 if f.suffix == ".gguf" else 5)
    for name in ("LICENSE","NOTICE",".env.example"):
        z.write(root/name,name)
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
    print(f"Verified portable payload: {len(z.namelist())} entries, {out.stat().st_size} bytes")
assert out.stat().st_size < 2*1024**3-1000000, "Payload exceeds release asset limit"
