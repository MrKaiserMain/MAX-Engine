"""Opt-in bounded character-trigram lexical retrieval, not semantic embeddings.
The ordinary FTS path and automatic Evidence remain unchanged. No extra VRAM.
"""
from functools import lru_cache
import math,re
import ultra_tools as kb
MAX_ROWS=1200
WORD=re.compile(r'[^\W_]+',re.UNICODE)
STOP={'the','a','an','of','to','and','for','how','what','и','в','на','для','по','с','как','что','это','о','или','мне','пожалуйста','найди'}
MATCH_CACHE_WORDS=8192
MIN_SCORE=.55

def grams(word):
    padded='^'+word+'$'
    return frozenset(padded[i:i+3] for i in range(len(word)))

def similarity(a,b,gram_set=grams):
    if a==b:return 1.
    if len(a)<4 or len(b)<4 or abs(len(a)-len(b))>max(2,len(a)//3):return 0.
    ga,gb=gram_set(a),gram_set(b);return len(ga&gb)/math.sqrt(len(ga)*len(gb)) if ga and gb else 0.


class _TermMatches:
    """Per-search memo of evaluated words; keep only scores that pass the existing threshold."""
    def __init__(self,term,gram_set):
        self.term=term;self.gram_set=gram_set;self.seen=set();self.matches={}
    def score(self,words):
        if len(words)>MATCH_CACHE_WORDS:
            return max((similarity(self.term,w,self.gram_set) for w in words),default=0.)
        unseen=words-self.seen
        if len(self.seen)+len(unseen)>MATCH_CACHE_WORDS:
            self.seen.clear();self.matches.clear();unseen=words
        for w in unseen:
            v=similarity(self.term,w,self.gram_set)
            if v>=MIN_SCORE:self.matches[w]=v
        self.seen.update(unseen)
        return max((self.matches[w] for w in self.matches.keys() & words),default=0.)


def search(query,limit=6,path=kb.DB):
    if not isinstance(query,str) or not 1<=len(query.strip())<=500 or type(limit)is not int or not 1<=limit<=10:raise ValueError('Invalid fuzzy query')
    terms=list(dict.fromkeys(t for t in WORD.findall(query.casefold()) if t not in STOP))[:8]
    if not terms:return {'results':[],'scanned':0,'truncated':False,'mode':'fuzzy-lexical'}
    kb.ensure_seed(path);c=kb.connect_db(path)
    try:rows=c.execute('SELECT rowid,title,substr(body,1,2400),source,kind FROM knowledge ORDER BY rowid DESC LIMIT ?',(MAX_ROWS+1,)).fetchall()
    finally:c.close()
    truncated=len(rows)>MAX_ROWS;rows=rows[:MAX_ROWS];best=[]
    # Reuse trigram sets across terms; no global cache of imported document text.
    cached_grams=lru_cache(maxsize=4096)(grams)
    scorers={term:_TermMatches(term,cached_grams) for term in terms}
    for i,title,body,source,kind in rows:
        titlewords=set(WORD.findall(title.casefold()));words=titlewords|set(WORD.findall(body.casefold()));scores=[]
        for term in terms:
            if term in titlewords:scores.append(1.15);continue
            if term in words:scores.append(1.);continue
            # No partial automatic evidence: every term must have a credible match.
            v=scorers[term].score(words)
            if v<MIN_SCORE:break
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
