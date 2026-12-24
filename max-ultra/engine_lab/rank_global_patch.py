"""Experimental global rank fast-reject, independent of the 6.2 per-layer patch.
Applies only to the exact upstream finite-usage ranking algorithm, preserving tie order.
"""
from pathlib import Path
import difflib, argparse
from rank_patch import SOURCE, BLOB, checked
ANCHOR='        const size_t vict_needed = once_.empty() ? pairs : std::min(vict_.size(), std::max(pairs, base));\n'
EXTRA='''        // A previous quiet ranking is only a hint to try an exact rejection.
        // Keep the original ranking path untouched for an actively changing cache.
        if (last_across_quiet_ && cannot_swap(pairs, base)) return saturation == 0;
'''
END_ANCHOR='        return ranked >= saturation;\n'
STATE_ANCHOR='    std::vector<Entry> cand_, vict_, once_;\n'
STATE_EXTRA='''    bool last_across_quiet_ = false;

    // Keep the rejection scan out of the hot active-ranking code path.
#if defined(_MSC_VER)
    __declspec(noinline)
#elif defined(__GNUC__) || defined(__clang__)
    __attribute__((noinline))
#endif
    bool cannot_swap(size_t pairs, size_t base) const {
        constexpr float once_bar = 1.0f;
        if (vict_.empty() || (pairs == 0 && (base == 0 || once_.empty()))) return true;
        if (pairs != 0 && (!(cand_.front().usage < vict_.front().usage + 1.5f) ||
            !(cand_.back().usage < vict_.back().usage + 1.5f))) return false;
        if (base != 0 && !once_.empty() && vict_.front().usage < 1.5f - once_bar &&
            !(once_.front().usage < vict_.front().usage + once_bar)) return false;
        const float cold = std::min_element(vict_.begin(), vict_.end(),
            [](const Entry& a, const Entry& b) { return a.usage < b.usage; })->usage;
        if (pairs != 0 && std::any_of(cand_.begin(), cand_.end(),
            [cold](const Entry& c) { return !(c.usage < cold + 1.5f); })) return false;
        if (base != 0 && cold < 1.5f - once_bar &&
            std::any_of(once_.begin(), once_.end(), [cold](const Entry& c) {
                return !(c.usage < cold + once_bar);
            })) return false;
        return true;
    }
'''
def transform(src):
    if any(src.count(x)!=1 for x in (ANCHOR,END_ANCHOR,STATE_ANCHOR)):raise ValueError('Unexpected source anchor')
    return src.replace(ANCHOR,ANCHOR+EXTRA).replace(END_ANCHOR,"        last_across_quiet_ = ranked == 0 && swaps.empty();\n"+END_ANCHOR).replace(STATE_ANCHOR,STATE_ANCHOR+STATE_EXTRA)
def generate(root):
    root=Path(root).resolve();p=root/SOURCE
    if not p.is_file() or not p.resolve().is_relative_to(root):raise ValueError('Missing source')
    s=checked(p.read_bytes());t=transform(s)
    return ''.join(difflib.unified_diff(s.splitlines(True),t.splitlines(True),fromfile='a/'+SOURCE,tofile='b/'+SOURCE,n=4))
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('checkout',type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args()
    try:
        with a.out.open('x',encoding='utf-8',newline='\n') as f:f.write(generate(a.checkout))
    except (ValueError,OSError) as e:p.exit(1,'REJECTED: '+str(e)+'\n')
if __name__=='__main__':main()
