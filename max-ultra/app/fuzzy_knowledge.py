"""Opt-in bounded character-trigram lexical retrieval, not semantic embeddings.
The ordinary FTS path and automatic Evidence remain unchanged. No extra VRAM.
"""
from collections import Counter
from functools import lru_cache
import math,re
from pathlib import Path
import ultra_tools as kb
MAX_ROWS=1200
WORD=re.compile(r'[^\W_]+',re.UNICODE)
STOP={'the','a','an','of','to','and','for','how','what','и','в','на','для','по','с','как','что','это','о','или','мне','пожалуйста','найди'}
def grams(word):return frozenset(('^'+word+'$')[i:i+3] for i in range(len(word)))
def similarity(a,b):
    if a==b:return 1.
    if len(a)<4 or len(b)<4 or abs(len(a)-len(b))>max(2,len(a)//3):return 0.
    ga,gb=grams(a),grams(b);return len(ga&gb)/math.sqrt(len(ga)*len(gb)) if ga and gb else 0.
def search(query,limit=6,path=kb.DB):
    if not isinstance(query,str) or not 1<=len(query.strip())<=500 or type(limit)is not int or not 1<=limit<=10:raise ValueError('Invalid fuzzy query')
    terms=list(dict.fromkeys(t for t in WORD.findall(query.casefold()) if t not in STOP))[:8]
    if not terms:return {'results':[],'scanned':0,'truncated':False,'mode':'fuzzy-lexical'}
    kb.ensure_seed(path);c=kb.connect_db(path)
    try:rows=c.execute('SELECT rowid,title,substr(body,1,2400),source,kind FROM knowledge ORDER BY rowid DESC LIMIT ?',(MAX_ROWS+1,)).fetchall()
    finally:c.close()
    truncated=len(rows)>MAX_ROWS;rows=rows[:MAX_ROWS];best=[]
    @lru_cache(maxsize=16384)
    def sim(term,word):return similarity(term,word)
    for i,title,body,source,kind in rows:
        titlewords=set(WORD.findall(title.casefold()));words=titlewords|set(WORD.findall(body.casefold()));scores=[]
        for term in terms:
            if term in titlewords:scores.append(1.15);continue
            if term in words:scores.append(1.);continue
            # No partial automatic evidence: every term must have a credible match.
            v=max((sim(term,w) for w in words),default=0.)
            if v<.55:break
            scores.append(v)
        if len(scores)!=len(terms):continue
        score=sum(scores)/len(scores);best.append((score,i,title,body,source,kind))
    best.sort(key=lambda x:(-x[0],-x[1]));seen=set();results=[]
    for score,i,title,body,source,kind in best:
        k=(source,body[:420])
        if k in seen:continue
        seen.add(k);results.append({'chunk_id':i,'title':title,'excerpt':body[:420],'source':source,'kind':kind,'match':'fuzzy_lexical','match_detail':'fuzzy','score':round(score,4)})
        if len(results)>=limit:break
    return {'results':results,'scanned':len(rows),'truncated':truncated,'mode':'fuzzy-lexical','note':'Approximate lexical matches, not semantic or verified facts. Only the newest 1200 indexed chunks are scanned.'}
