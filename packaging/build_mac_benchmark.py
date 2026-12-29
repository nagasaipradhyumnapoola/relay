"""Compile independent Mac GUI fixtures, with distinct signed app identities."""
import plistlib
import shutil
import subprocess
from pathlib import Path
root=Path("mac-fixtures");root.mkdir(exist_ok=True)
binary=root/"RelayQA"
subprocess.run(["clang","-fobjc-arc","-fblocks","-framework","Cocoa","packaging/MacBenchmark.m","-o",str(binary)],check=True)
for mode in ("source","editor","visual","sort","reading","settings","recovery"):
    app=root/(mode+".app")/"Contents";(app/"MacOS").mkdir(parents=True,exist_ok=True)
    shutil.copy2(binary,app/"MacOS"/"RelayQA")
    (app/"Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable":"RelayQA","CFBundleName":"Relay QA "+mode.title(),"CFBundleIdentifier":"com.relay.qa."+mode,"CFBundlePackageType":"APPL","CFBundleVersion":"1","LSMinimumSystemVersion":"13.0"}))
    subprocess.run(["codesign","--force","--sign","-",str(app.parent)],check=True)
