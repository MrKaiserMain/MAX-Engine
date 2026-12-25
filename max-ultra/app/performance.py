"""Bounded, content-free request telemetry. No invented token counts or cache hits."""
import collections, math, statistics, threading, time

from stream_guard import strict_json

# Telemetry labels are a closed vocabulary, not arbitrary client data.
EFFORT_LABELS = frozenset(('base','off','auto','none','minimal','low','medium','high','xhigh','other'))


def effort_label(value):
    return value if isinstance(value,str) and value in EFFORT_LABELS else 'other'


class RequestMetrics:
    def __init__(self, request_bytes=0, clock=time.monotonic):
        self.clock=clock; self.start=clock(); self.first_event=None; self.first_visible=None
        self.stream_error=False; self.first_generated=None; self.request_bytes=request_bytes; self.usage={}; self.native={}; self.finish=None; self.response_bytes=0
    def observe(self,line):
        # Compatibility for callers observing a single data line.
        self.response_bytes+=len(line)
        if not line.startswith(b'data:') or line.strip()==b'data: [DONE]':return
        self.observe_payload(line[5:].strip())
    def observe_payload(self,payload):
        if self.first_event is None:self.first_event=self.clock()-self.start
        # SSE data is UTF-8 JSON. Use the same strict parser as non-stream replies.
        try:
            data = strict_json(payload.decode('utf-8') if isinstance(payload, (bytes, bytearray)) else payload)
        except (ValueError,TypeError,UnicodeError,RecursionError):
            self.stream_error=True
            return False
        if not isinstance(data,dict):
            self.stream_error=True
            return False
        self.observe_json(data)
        return True  # Explicit backend error objects are valid JSON, but mark the stream failed.
    def observe_json(self,data):
        if not isinstance(data,dict):self.stream_error=True;return
        if data.get('error'): self.stream_error=True
        u=data.get('usage')
        if isinstance(u,dict):
            for k in ('prompt_tokens','completion_tokens','total_tokens','cached_tokens'):
                v=u.get(k)
                if type(v) is int and v>=0:self.usage[k]=v
            details=u.get('prompt_tokens_details')
            if isinstance(details,dict) and type(details.get('cached_tokens')) is int and details['cached_tokens']>=0:self.usage['cached_tokens']=details['cached_tokens']
        timings=data.get('timings')
        if isinstance(timings,dict):
            for k in ('prompt_ms','predicted_per_second','prompt_per_second','draft_n','draft_n_accepted','cache_n'):
                v=timings.get(k)
                if type(v) in (int,float) and 0<=v<=1e12:self.native[k]=v
        choices=data.get('choices')
        if not isinstance(choices,list):return
        for c in choices:
            if not isinstance(c,dict):continue
            d=c.get('delta',c.get('message'))
            if isinstance(d,dict):
                if self.first_generated is None and (d.get('content') or d.get('reasoning_content') or d.get('tool_calls')):self.first_generated=self.clock()-self.start
                if self.first_visible is None and (d.get('content') or d.get('tool_calls')):self.first_visible=self.clock()-self.start
            finish=c.get('finish_reason')
            if finish in ('stop','length','tool_calls','content_filter','function_call'):
                if self.finish is not None and self.finish!=finish:self.stream_error=True
                self.finish=finish
    def result(self,effort,ok):
        return {'effort':effort_label(effort),'ok':bool(ok),'seconds':round(self.clock()-self.start,4),'first_event_s':None if self.first_event is None else round(self.first_event,4),'first_generated_s':None if self.first_generated is None else round(self.first_generated,4),'first_visible_s':None if self.first_visible is None else round(self.first_visible,4),'request_bytes':self.request_bytes,'response_bytes':self.response_bytes,'finish':self.finish,'native':dict(self.native),**self.usage}

def p95(values):
    return round(sorted(values)[math.ceil(.95*len(values))-1],4) if values else None

class History:
    def __init__(self):self.rows=collections.deque(maxlen=128);self.lock=threading.Lock()
    def add(self,row):
        with self.lock:self.rows.append(dict(row))
    def summary(self):
        with self.lock:rows=list(self.rows)
        successful=[r for r in rows if r['ok']]; lat=[r['seconds'] for r in successful]; visible=[r['first_visible_s'] for r in successful if r.get('first_visible_s') is not None]
        return {'window':len(rows),'successes':len(successful),'median_wall_s':round(statistics.median(lat),4) if lat else None,'median_visible_s':round(statistics.median(visible),4) if visible else None,'p95_wall_s':p95(lat),'p95_visible_s':p95(visible),'last':rows[-1] if rows else None,'note':'Measured at gateway; first visible includes prefill and reasoning. Non-stream first visible is response arrival. Token counts are upstream-reported only.'}
