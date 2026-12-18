"""Append the verified ZIP as an executable overlay; avoid giant CLR resources."""
import hashlib
import pathlib
import shutil
import struct
import sys

exe, payload = map(pathlib.Path, sys.argv[1:])
length = payload.stat().st_size
offset = exe.stat().st_size
if offset + length + 16 >= 2 * 1024**3:
    raise SystemExit("Single-file installer exceeds GitHub's 2 GiB release-asset limit")
with exe.open("ab") as output, payload.open("rb") as source:
    shutil.copyfileobj(source, output, length=1024*1024)
    output.write(struct.pack("<8sQ", b"RELAYZIP", length))
print("Installer embedded payload", length, "bytes")
