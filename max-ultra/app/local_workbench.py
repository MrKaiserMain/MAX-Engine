"""Explicit, bounded read-only tools without any model invocation.
The caller selects a tool and supplies arguments; no implicit intent routing.
"""
import json,time
from ultra_tools import TOOLS,call_tool
from stream_guard import strict_json

EXAMPLES={
 'calculate':{'expression':'(125*8)/4'},
 'json_validate':{'text':'{"ready":true}'},
 'python_syntax':{'code':'def add(a, b):\n    return a + b'},
 'sha256_text':{'text':'Qwen MAX'},
 'knowledge_search':{'query':'Basalt memory','limit':3},
 'sample_summary':{'seconds':[1.2,0.9,1.4,1.0,1.1]},
 'csv_profile':{'text':'name,value\na,12\nb,18'},
 'json_compare':{'before':'{"a":1}','after':'{"a":2}'},
}

def catalog():
    return [{'name':n,'description':s['description'],'schema':s['inputSchema'],'example':EXAMPLES.get(n)} for n,(s,_) in TOOLS.items()]

def execute(body):
    if not isinstance(body,dict) or set(body)!={'name','arguments'} or not isinstance(body['name'],str) or not isinstance(body['arguments'],dict):
        raise ValueError('Expected name and arguments object')
    if len(json.dumps(body,ensure_ascii=False,allow_nan=False).encode('utf-8'))>256*1024:raise ValueError('Tool request exceeds 256 KiB')
    started=time.perf_counter()
    result=strict_json(call_tool(body['name'],body['arguments']))
    return {'name':body['name'],'result':result,'elapsed_ms':round((time.perf_counter()-started)*1000,3),'model_calls':0}
