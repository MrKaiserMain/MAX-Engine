"""Generate an opt-in source-only Basalt patch, guarded by exact v0.11.0 Git blob.
No downloads, writes to source checkout, changes to installed executable, or runtime hooks.
"""
from pathlib import Path
import argparse,difflib
from make_patch import blob_sha,replace_once
SOURCE='src/models/qwen4exp/serve/tiers.cpp'
HEADER='src/models/qwen4exp/serve/max_swap_budget.hpp'
BLOB='5b7898f48c2c438605540c977a812d5162e3a99e'
INCLUDE='#include "engine.hpp"\n'
NEW_INCLUDE=INCLUDE+'#include "max_swap_budget.hpp"\n#include <cstdlib>\n'
OLD='''bool Engine::rank_swaps(const SwapRankInput& input, bool across, size_t base, size_t cap, size_t saturation,
                           std::vector<Swap>& swaps) {
    if (across) return swap_ranker_.across(input, base, cap, saturation, swaps);
    return swap_ranker_.by_layer(input, promote_load, cap, saturation, swaps);
}'''
NEW='''bool Engine::rank_swaps(const SwapRankInput& input, bool across, size_t base, size_t cap, size_t saturation,
                           std::vector<Swap>& swaps) {
    const bool saturated = across ? swap_ranker_.across(input, base, cap, saturation, swaps)
                                  : swap_ranker_.by_layer(input, promote_load, cap, saturation, swaps);
    // MAX experiment: only trim the prefix of the upstream-approved list.
    // Do not publish residency, issue copies, change saturation, or touch peer tiers.
    static const uint64_t max_bytes = maxswap::parse_mib(std::getenv("BASALT_MAX_SWAP_MIB"));
    if (max_bytes && !multi_gpu && !peer.valid() && xpeers.empty()) {
        const auto& layout = basalt::kernels::cpu::expert_layout();
        const auto result = maxswap::limit(swaps, max_bytes, [&](int32_t layer, int32_t expert) -> uint64_t {
            if (layer < 0 || layer >= g.n_layers || expert < 0 || expert >= g.n_expert) return 0;
            return layout.blob_size(layer, expert);
        });
        swaps.resize(result.keep);
    }
    return saturated;
}'''
def transform(s):return replace_once(replace_once(s,INCLUDE,NEW_INCLUDE),OLD,NEW)
def generate(root):
    root=Path(root).resolve();p=root/SOURCE
    if not p.is_file() or not p.resolve().is_relative_to(root):raise ValueError('Missing source')
    if (root/HEADER).exists():raise ValueError('Experimental header already exists')
    raw=p.read_bytes().replace(b'\r\n',b'\n')
    if blob_sha(raw)!=BLOB:raise ValueError('Wrong Basalt tiers.cpp Git blob; require untouched v0.11.0')
    s=raw.decode('utf-8');t=transform(s);header=Path(__file__).with_name('swap_budget.hpp').read_text(encoding='utf-8')
    patch=''.join(difflib.unified_diff(s.splitlines(True),t.splitlines(True),fromfile='a/'+SOURCE,tofile='b/'+SOURCE,n=4))
    return patch+''.join(difflib.unified_diff([],header.splitlines(True),fromfile='/dev/null',tofile='b/'+HEADER))
def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('checkout',type=Path);ap.add_argument('--out',required=True,type=Path);a=ap.parse_args(argv)
    try:
        patch=generate(a.checkout)
        with a.out.open('x',encoding='utf-8',newline='\n') as f:f.write(patch)
        print('Source-only patch written. Use git apply --check in a separate checkout. Disabled unless BASALT_MAX_SWAP_MIB=1..1024.')
    except (OSError,ValueError) as e:ap.exit(1,'REJECTED: '+str(e)+'\n')
if __name__=='__main__':main()
