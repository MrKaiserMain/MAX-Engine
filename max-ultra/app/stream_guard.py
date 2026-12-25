"""Bounded SSE framing for local OpenAI-compatible servers.
Relay complete LF/CRLF-delimited events (not individual socket lines).
Do not manufacture a terminal event. No model contents are persisted.
"""
import json
import math
import time

MAX_EVENT_BYTES = 8 * 1024 * 1024
MAX_STREAM_BYTES = 64 * 1024 * 1024

class StreamError(RuntimeError):
    pass

def strict_json(raw):
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError('Duplicate JSON member')
            out[k] = v
        return out
    def constant(_):
        raise ValueError('Non-finite JSON constant')
    def finite_float(value):
        x=float(value)
        if not math.isfinite(x):raise ValueError('Non-finite JSON number')
        return x
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant, parse_float=finite_float)

def event_batches(reader, *, event_limit=MAX_EVENT_BYTES, total_limit=MAX_STREAM_BYTES, deadline=None, clock=time.monotonic):
    """Read available chunks, not a fixed-size blocking read. A batch contains
    complete original SSE frames and their assembled data fields. This allows
    a proxy to coalesce socket writes without waiting for another token.
    CR-only SSE is not supported; model APIs use LF or CRLF.
    The caller sets HTTP idle timeout; wall time is checked at read boundaries.
    Deliver complete in-budget frames before reporting a later framing error,
    regardless of how the transport splits the bytes.
    """
    frame=bytearray(); pending=bytearray(); data=[]; total=0; at_start=True
    read=getattr(reader,'read1',None)
    if read is None:read=reader.readline
    while True:
        if deadline is not None and clock() >= deadline:raise StreamError('Stream wall-time limit exceeded')
        allowance=total_limit-total
        if allowance<0:raise StreamError('Stream byte limit exceeded')
        chunk=read(min(65536,allowance+1))
        if deadline is not None and clock() >= deadline:raise StreamError('Stream wall-time limit exceeded')
        if not chunk:
            if frame or pending:raise StreamError('Unterminated SSE event')
            return
        overflow=len(chunk)>allowance
        if overflow:chunk=chunk[:allowance]
        total+=len(chunk)
        lines=chunk.split(b'\n');tail=lines.pop();batch=[];error=None
        for part in lines:
            if pending:
                pending.extend(part);line=bytes(pending)+b'\n';pending.clear()
            else:line=part+b'\n'
            if len(frame)+len(line)>event_limit:
                error='SSE event byte limit exceeded';break
            frame.extend(line)
            field=line[:-1]
            if field.endswith(b'\r'):field=field[:-1]
            if at_start:
                at_start=False
                if field.startswith(b'\xef\xbb\xbf'):field=field[3:]
            if not field:
                batch.append((bytes(frame),b'\n'.join(data) if data else None));frame.clear();data.clear();continue
            if field.startswith(b'data:'):
                value=field[5:]
                if value.startswith(b' '):value=value[1:]
                data.append(value)
            elif field==b'data':data.append(b'')
        if error is None:
            pending.extend(tail)
            if len(frame)+len(pending)>event_limit:error='SSE event byte limit exceeded'
        if batch:yield batch
        if error is not None:raise StreamError(error)
        if overflow:raise StreamError('Stream byte limit exceeded')

def events(reader, **kwargs):
    for batch in event_batches(reader,**kwargs):yield from batch
