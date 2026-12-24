"""Opt-in patch of exact Basalt 0.11.0 tier_rank.hpp: skip provably empty layer sorts.
Never writes the source checkout. Benchmark uses the original exact Git blob.
"""
from pathlib import Path
import difflib, argparse, hashlib
SOURCE='src/models/qwen4exp/serve/tier_rank.hpp'
BLOB='879723e6377906cceb9aaaaa48b56cf99462019d'
ANCHOR='            if (layer_cand_.empty() || layer_vict_.empty()) continue;\n'
EXTRA='''            // MAX: if even the hottest candidate cannot replace the coldest victim,
            // the first pair of the upstream sorted loop would terminate immediately.
            // Keep the original sorts (including their tie ordering) for all other layers.
            // An already-profitable first pair is enough to take the original path.
            if (layer_cand_.front().first < layer_vict_.front().first + 1.5f) {
                const auto hottest = std::max_element(layer_cand_.begin(), layer_cand_.end(),
                                                      [](const auto& a, const auto& b) { return a.first < b.first; });
                if (hottest->first < layer_vict_.front().first + 1.5f) {
                    const auto coldest = std::min_element(layer_vict_.begin(), layer_vict_.end(),
                                                          [](const auto& a, const auto& b) { return a.first < b.first; });
                    if (hottest->first < coldest->first + 1.5f) continue;
                }
            }
'''
def blob(raw):return hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
def checked(raw):
    raw=raw.replace(b'\r\n',b'\n')
    if blob(raw)!=BLOB:raise ValueError('Require exact Basalt v0.11.0 tier_rank.hpp blob')
    return raw.decode('utf-8')
def transform(src):
    if src.count(ANCHOR)!=1:raise ValueError('Unexpected source anchor')
    return src.replace(ANCHOR,ANCHOR+EXTRA)
def generate(root):
    root=Path(root).resolve();p=root/SOURCE
    if not p.is_file() or not p.resolve().is_relative_to(root):raise ValueError('Missing source')
    s=checked(p.read_bytes());t=transform(s)
    return ''.join(difflib.unified_diff(s.splitlines(True),t.splitlines(True),fromfile='a/'+SOURCE,tofile='b/'+SOURCE,n=4))
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('checkout',type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args()
    try:
        patch=generate(a.checkout)
        with a.out.open('x',encoding='utf-8',newline='\n') as f:f.write(patch)
    except (ValueError,OSError) as e:p.exit(1,'REJECTED: '+str(e)+'\n')
if __name__=='__main__':main()
