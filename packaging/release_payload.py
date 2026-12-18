"""Create a complete Windows portable ZIP from the frozen RELAY runtime."""
import pathlib
import sys
import zipfile

root = pathlib.Path(__file__).resolve().parent.parent
dist = root / "dist" / "relay"
out = pathlib.Path(sys.argv[1]).resolve()
assert (dist / "relay.exe").is_file() and (dist / "relay-cli.exe").is_file()
assert (dist / "_internal" / "python312.dll").is_file()
voice = "en_US-ljspeech-medium.onnx"
assert (root / "models" / "piper" / voice).is_file(), "Public-domain voice required"
assert any((root / "models" / "whisper").rglob("*.bin")), "Whisper model missing"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=5, allowZip64=True) as z:
    for p in sorted(dist.rglob("*")):
        if p.is_file():
            rel = p.relative_to(dist)
            if any(x.lower() in {".env", ".git", "__pycache__"} for x in rel.parts):
                continue
            if rel.parts[0] == "models":
                continue
            z.write(p, rel.as_posix())
    for name in (voice, voice + ".json"):
        z.write(root / "models" / "piper" / name, "models/piper/" + name)
    whisper = root / "models" / "whisper"
    for f in sorted(whisper.rglob("*")):
        if f.is_file() and not any(part in {".locks"} for part in f.relative_to(whisper).parts):
            z.write(f, "models/whisper/" + f.relative_to(whisper).as_posix())
    for name in ("LICENSE", "NOTICE", ".env.example"):
        z.write(root / name, name)
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
    print(f"Verified portable payload: {len(z.namelist())} entries, {out.stat().st_size} bytes")
