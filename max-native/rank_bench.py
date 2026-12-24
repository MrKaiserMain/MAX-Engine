"""Compare the active engine header with the pinned stock header; no GPU."""
from pathlib import Path
import hashlib, subprocess, tempfile, shutil
ROOT=Path(__file__).resolve().parents[1]
HEADER="src/models/qwen4exp/serve/tier_rank.hpp"
BASE="bd92f13d7d58a0decad2239be552ac69d7df56bd"
STOCK_BLOB="879723e6377906cceb9aaaaa48b56cf99462019d"
def main():
    stock=subprocess.check_output(["git","show",BASE+":"+HEADER],cwd=ROOT)
    if hashlib.sha1(b"blob "+str(len(stock)).encode()+b"\0"+stock).hexdigest()!=STOCK_BLOB:
        raise RuntimeError("unexpected baseline")
    source=(ROOT/HEADER).read_text(encoding="utf-8")
    if source.count("namespace basalt::models::qwen4exp::serve {")!=1:
        raise RuntimeError("unexpected candidate namespace")
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        (p/"reference.hpp").write_bytes(stock)
        (p/"candidate.hpp").write_text(source.replace("namespace basalt::","namespace max_candidate::"),encoding="utf-8",newline="\n")
        shutil.copyfile(ROOT/"max-ultra/engine_lab/rank_bench.cpp",p/"bench.cpp")
        for compiler in ("g++","clang++"):
            exe=p/"bench"
            subprocess.run([compiler,"-std=c++20","-O3","-DNDEBUG","-march=x86-64-v3","-mtune=znver3",str(p/"bench.cpp"),"-o",str(exe)],check=True)
            print(compiler,flush=True)
            subprocess.run([str(exe)],check=True,timeout=120)
if __name__=="__main__":main()
