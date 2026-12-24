"""Generate an opt-in Basalt source patch, NEVER modify the installed engine.
Only the byte-verified v0.11.0 blob is accepted. CRLF checkout is normalized.
The q15 candidate changes integer shuffles only, not FP arithmetic or format.
"""
import argparse
import difflib
import hashlib
from pathlib import Path

SOURCE = 'src/kernels/cpu/stq_pair_avx2.cpp'
BLOB = '0f869df1890372b4859ce80271d057ab2ee794e4'
OLD = '''            const __m128i lo = _mm256_castsi256_si128(q15);
            const __m128i hi = _mm256_extracti128_si256(q15, 1);
            const __m256i qa = _mm256_broadcastsi128_si256(_mm_unpacklo_epi64(lo, hi));
            const __m256i qb = _mm256_broadcastsi128_si256(_mm_unpackhi_epi64(lo, hi));
            qa0[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qa, 0xA0), 0xA0);
            qa1[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qa, 0xF5), 0xF5);
            qb0[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qb, 0xA0), 0xA0);
            qb1[k][t] = _mm256_shufflelo_epi16(_mm256_shufflehi_epi16(qb, 0xF5), 0xF5);'''
NEW = '''            // MAX native experiment: identical qword duplication and word pairs.
            const __m256i qa = _mm256_permute4x64_epi64(q15, 0x88);
            const __m256i qb = _mm256_permute4x64_epi64(q15, 0xDD);
            qa0[k][t] = _mm256_shuffle_epi8(qa, even);
            qa1[k][t] = _mm256_shuffle_epi8(qa, odd);
            qb0[k][t] = _mm256_shuffle_epi8(qb, even);
            qb1[k][t] = _mm256_shuffle_epi8(qb, odd);'''
HEAD = '''                                        __m256i (&qb0)[8][NT], __m256i (&qb1)[8][NT]) {
    for (int k = 0; k < 8; ++k) {'''
MASKS = '''                                        __m256i (&qb0)[8][NT], __m256i (&qb1)[8][NT]) {
    const __m256i even = _mm256_setr_epi8(0,1,0,1,4,5,4,5,8,9,8,9,12,13,12,13,
                                         0,1,0,1,4,5,4,5,8,9,8,9,12,13,12,13);
    const __m256i odd = _mm256_setr_epi8(2,3,2,3,6,7,6,7,10,11,10,11,14,15,14,15,
                                        2,3,2,3,6,7,6,7,10,11,10,11,14,15,14,15);
    for (int k = 0; k < 8; ++k) {'''

def blob_sha(data: bytes) -> str:
    return hashlib.sha1(f'blob {len(data)}\0'.encode('ascii') + data).hexdigest()

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Expected source anchor not found exactly once')
    return text.replace(old, new, 1)

def transform(text):
    return replace_once(replace_once(text, HEAD, MASKS), OLD, NEW)

def generate(root):
    root = Path(root).resolve()
    p = root / SOURCE
    if not p.is_file() or not p.resolve().is_relative_to(root):
        raise ValueError('Basalt source file missing or outside checkout')
    raw = p.read_bytes().replace(b'\r\n', b'\n')
    if blob_sha(raw) != BLOB:
        raise ValueError('Wrong source blob; only untouched Basalt v0.11.0 is supported. No patch written.')
    a = raw.decode('utf-8')
    b = transform(a)
    return ''.join(difflib.unified_diff(a.splitlines(keepends=True),b.splitlines(keepends=True),fromfile='a/'+SOURCE,tofile='b/'+SOURCE,n=4))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source_checkout',type=Path)
    ap.add_argument('--out',type=Path,required=True,help='new patch file; will not overwrite')
    args=ap.parse_args()
    try:
        patch=generate(args.source_checkout)
        with args.out.open('x',encoding='utf-8',newline='\n') as f:f.write(patch)
    except (OSError,ValueError) as e:ap.exit(1,f'REJECTED: {e}\n')
    print('Patch generated, no source or installed executable modified.')
    print('Next: git apply --check in a separate source worktree; build; run upstream parity and A/B.')
if __name__=='__main__':main()
