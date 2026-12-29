"""Build-time pinned offline runtime and weights for both Mac architectures."""
from pathlib import Path
import platform
import shutil
import tarfile
import urllib.request
import fetch_local_ai as shared

RUNTIMES={
    "arm64":("llama-b13171-bin-macos-arm64.tar.gz","2aabc6be47f7287c30c734c6af2118a765b8e1db17bde84af3a34c134561d84b"),
    "x86_64":("llama-b13171-bin-macos-x64.tar.gz","bae9cd399cb4d676a85c736edbc7c0ef4e186a5be615efd0b8d17bdaaff04b86"),
}

def main():
    root=shared.ROOT;root.mkdir(parents=True,exist_ok=True)
    for name,url,sha in shared.ASSETS[:2]:shared.get(root/name,url,sha)
    name,sha=RUNTIMES[platform.machine()]
    path=root/name
    shared.get(path,"https://github.com/ggml-org/llama.cpp/releases/download/b13171/"+name,sha)
    dest=root/"runtime";dest.mkdir(exist_ok=True)
    with tarfile.open(path,"r:gz") as tar:
        for m in tar.getmembers():
            base=Path(m.name).name
            if not (base=="llama-server" or base.endswith(".dylib") or base.lower().startswith(("license","notice"))):continue
            if m.isfile():
                with tar.extractfile(m) as src,(dest/base).open("wb") as dst:shutil.copyfileobj(src,dst)
                (dest/base).chmod(0o755)
            elif m.issym() or m.islnk():
                target=Path(m.linkname).name
                if target and target!=base:
                    (dest/base).unlink(missing_ok=True);(dest/base).symlink_to(target)
    assert (dest/"llama-server").is_file(),"Missing pinned llama-server"
    path.unlink()
    for name,url in [("Qwen-LICENSE.txt","https://www.apache.org/licenses/LICENSE-2.0.txt"),("llama.cpp-LICENSE.txt","https://raw.githubusercontent.com/ggml-org/llama.cpp/b13171/LICENSE")]:
        with urllib.request.urlopen(url,timeout=30) as response:(root/name).write_bytes(response.read())
    (root/"AI-NOTICE.txt").write_text("Qwen3-VL-2B-Instruct-GGUF, Apache-2.0, "+shared.MODEL_REV+"\nllama.cpp b13171, MIT, ggml-org\n",encoding="utf-8")
    from relay.audio.stt import WhisperSTT
    WhisperSTT()._ensure()
    print("Bundled model files ready.",flush=True)

if __name__=="__main__":main()
