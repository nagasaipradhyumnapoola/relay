"""Put the already-provisioned model directory in app resources and ad-hoc sign."""
import plistlib
import shutil
import subprocess
from pathlib import Path
from relay.macos import __version__
app=Path("dist/Relay.app")
contents=app/"Contents"
dest=contents/"Resources"/"models"
shutil.copytree("models",dest,symlinks=True,ignore=shutil.ignore_patterns(".gitkeep","*.part","*.lock"))
p=contents/"Info.plist"
pl=plistlib.loads(p.read_bytes())
pl.update({"LSUIElement":True,"CFBundleVersion":__version__,"CFBundleShortVersionString":__version__,
           "NSMicrophoneUsageDescription":"Relay uses the microphone to recognize spoken commands locally.",
           "NSAccessibilityUsageDescription":"Relay observes and controls the active application on your request.",
           "NSScreenCaptureUsageDescription":"Relay uses current-window screenshots locally to recognize visual controls.",
           "LSMinimumSystemVersion":"13.0"})
p.write_bytes(plistlib.dumps(pl))
runtime=dest/"local"/"runtime"
for lib in runtime.iterdir():
    if not lib.is_symlink() and (lib.name=="llama-server" or lib.suffix==".dylib"):
        subprocess.run(["codesign","--force","--sign","-",str(lib)],check=True)
subprocess.run(["codesign","--force","--deep","--sign","-",str(app)],check=True)
