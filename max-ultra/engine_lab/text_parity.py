"""Opt-in greedy visible-text parity probes for two native builds.
Runs after timed workload, never changes timing score. No raw answers saved.
Equal SHA-256 is not equal logits, hidden reasoning, or model weights.
"""
import hashlib,json
from memory_lab import ask
CASES=(
 ('ru','Кратко, в 3 предложениях: почему поиск по индексу быстрее полного перебора?'),
 ('en','Give two sentences explaining why cache misses can stall a GPU.'),
 ('code','Return a small Python function for stable deduplication of a list, without examples.'),
 ('logic','All red disks are cold; some cold disks are large. Can we infer that some red disks are large? Explain briefly.'),
 ('json','Return a compact JSON object with keys a, b and c, describing 3 steps of a checksum verification.'),
 ('context','Notes: '+('Alpha is green; beta is blue. Gamma has count 17.\n'*80)+'Summarize the three facts in one short sentence.'),
)
PROTOCOL='visible-text-parity-1'
SUITE_SHA256=hashlib.sha256(json.dumps(CASES,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def capture(port,out=None,requester=ask):
    rows=[]
    for key,prompt in CASES:
        result=requester(port,prompt,192)
        answer=result.get('answer');finish=result.get('finish');complete=type(answer) is str and 0<len(answer)<20000 and finish=='stop'
        rows.append({'case':key,'complete':complete,'finish':finish if finish in ('stop','length') else None,'text_sha256':hashlib.sha256(answer.encode('utf-8')).hexdigest() if complete else None})
    return {'protocol':PROTOCOL,'suite_sha256':SUITE_SHA256,'rows':rows,'complete':all(x['complete'] for x in rows),'note':'Greedy visible UTF-8 output only; no logits/KLD or token-ID equivalence. Diagnostic workload excluded from timing score.'}

def valid_digest(x):return isinstance(x,str) and len(x)==64 and all(c in '0123456789abcdef' for c in x)

def compare(reports):
    """Strictly compare every required case and ABBA repeatability. Fail closed."""
    if not isinstance(reports,list) or len(reports)!=4:return {'passed':False,'reason':'Missing four parity reports'}
    values=[]
    for r in reports:
        if not isinstance(r,dict) or r.get('protocol')!=PROTOCOL or r.get('suite_sha256')!=SUITE_SHA256 or r.get('complete') is not True:return {'passed':False,'reason':'Incomplete or different parity protocol'}
        rows=r.get('rows');
        if not isinstance(rows,list) or not all(isinstance(x,dict) for x in rows) or [x.get('case') for x in rows]!=[x[0] for x in CASES] or not all(x.get('complete') is True and x.get('finish')=='stop' and valid_digest(x.get('text_sha256')) for x in rows):return {'passed':False,'reason':'Missing, truncated, or malformed parity case'}
        values.append([x['text_sha256'] for x in rows])
    mismatches=[key for i,(key,_) in enumerate(CASES) if len({v[i] for v in values})!=1]
    return {'passed':not mismatches,'mismatches':mismatches,'cases':len(CASES),'reason':'All repeated visible texts match' if not mismatches else 'Visible-text divergence or nonrepeatable baseline; investigate numerics'}
