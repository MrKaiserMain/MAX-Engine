"""Read-only inspection of a single-file Basalt v2/v3 pack.
Reads only the 64 KiB header and small experts.layout section; does not hash weights.
Based on Basalt v0.11.0 include/basalt/core/model_format.hpp and expert_layout.hpp.
"""
from __future__ import annotations
from dataclasses import dataclass
import argparse, hashlib, json, re, struct
from pathlib import Path

HEADER=struct.Struct('<8sIIQBB6s32s')
SECTION=struct.Struct('<64sQQ32sB15s')
HEADER_BYTES=65536
ALIGN=2*1024**2
MAX_LAYOUT=4*1024**2
MAX_BLOB=64*1024**2

@dataclass(frozen=True)
class Layout:
    sizes: tuple[tuple[int,...],...]
    slot_bytes: tuple[int,...]
    total: int
    version: int
    sha256: str


def parse_layout(raw: bytes, layers=40, experts=256, section_bytes=None):
    if not 1<=layers<=64 or not 1<=experts<=512 or not 0<len(raw)<=MAX_LAYOUT:
        raise ValueError('unsupported geometry/layout size')
    text=raw.decode('utf-8','strict'); lines=text.splitlines()
    if not lines: raise ValueError('empty layout')
    h=re.match(r'^# experts v([0-9]+)\b',lines[0]); n=re.search(r'\bn_expert\s+(\d+)',lines[0]); total=re.search(r'\btotal\s+(\d+)',lines[0]);
    if not h or int(h[1]) not in (3,4,5,6,7,8): raise ValueError('unsupported experts.layout version')
    version=int(h[1])
    if n and int(n[1])!=experts: raise ValueError('expert geometry mismatch')
    rows={}; individual={}
    for line in lines[1:]:
        if not line.strip() or line.lstrip().startswith('#'): continue
        p=line.split()
        if p[0]=='e':
            if version!=8 or len(p)!=7: raise ValueError('unsupported per-expert record')
            l,e,gu,down,up,b=map(int,p[1:]); key=(l,e)
            if not (0<=l<layers and 0<=e<experts and 1<=b<=MAX_BLOB) or key in individual: raise ValueError('invalid/duplicate expert record')
            individual[key]=b
        else:
            if len(p)<(6 if version>=7 else 5): raise ValueError('short layer record')
            l,gu,down,offset,b=map(int,p[:5]);
            if not 0<=l<layers or not 0<=offset or not 1<=b<=MAX_BLOB or l in rows: raise ValueError('invalid/duplicate layer record')
            if version>=7: int(p[5])
            rows[l]=(offset,b)
    if len(rows)!=layers: raise ValueError('missing layer')
    expected=0;sizes=[];slots=[]
    for l in range(layers):
        offset,slot=rows[l]
        if offset!=expected: raise ValueError('non-contiguous expert offsets')
        records=[individual.get((l,e)) for e in range(experts)]
        if any(b is not None for b in records):
            if any(b is None for b in records) or max(records)!=slot: raise ValueError('incomplete v8 layer or mismatched widest blob')
            values=tuple(records)
        else: values=(slot,)*experts
        sizes.append(values);slots.append(slot);expected+=sum(values)
    if total and int(total[1])!=expected: raise ValueError('layout total mismatch')
    if section_bytes is not None and expected!=section_bytes: raise ValueError('experts section size mismatch')
    return Layout(tuple(sizes),tuple(slots),expected,version,hashlib.sha256(raw).hexdigest())


def inspect_pack(path,layers=40,experts=256):
    path=Path(path)
    with path.open('rb') as f:
        size=path.stat().st_size; raw=f.read(HEADER_BYTES)
        if len(raw)!=HEADER_BYTES: raise ValueError('truncated pack header')
        magic,version,n,file_bytes,part,extra,reserved,pack_id=HEADER.unpack_from(raw)
        if magic!=b'BASALTMF' or version not in (2,3) or part or extra or file_bytes!=size or not 1<=n<=511:
            raise ValueError('expected complete single-file Basalt v2/v3 pack')
        entries={};ranges=[]
        for i in range(n):
            name,offset,length,digest,p,_=SECTION.unpack_from(raw,HEADER.size+i*SECTION.size)
            name=name.split(b'\0',1)[0].decode('utf-8','strict')
            if not name or name in entries or p or offset<ALIGN or offset%ALIGN or length>size-offset or offset>size:
                raise ValueError('invalid/duplicate section entry')
            entries[name]=(offset,length,digest)
            if length:ranges.append((offset,offset+length))
        ranges.sort()
        if any(a[1]>b[0] for a,b in zip(ranges,ranges[1:])): raise ValueError('overlapping pack sections')
        if 'experts' not in entries or 'experts.layout' not in entries: raise ValueError('missing expert sections')
        offset,length,digest=entries['experts.layout']
        if not 0<length<=MAX_LAYOUT: raise ValueError('unsupported layout length')
        f.seek(offset);data=f.read(length)
        if len(data)!=length or hashlib.sha256(data).digest()!=digest: raise ValueError('layout section SHA-256 mismatch')
        layout=parse_layout(data,layers,experts,entries['experts'][1]);
    return layout, {'pack_version':version,'pack_bytes':size,'header_sha256':hashlib.sha256(raw).hexdigest(),'layout_sha256':layout.sha256,'layout_version':layout.version,'expert_payload_bytes':layout.total,'full_weight_hash_checked':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pack',type=Path);a=p.parse_args()
    try:
        l,meta=inspect_pack(a.pack);print(json.dumps({**meta,'layer_slot_bytes':l.slot_bytes,'min_blob_bytes':min(map(min,l.sizes)),'max_blob_bytes':max(map(max,l.sizes))},indent=2));return 0
    except (OSError,ValueError,UnicodeError) as e: print('REJECTED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
