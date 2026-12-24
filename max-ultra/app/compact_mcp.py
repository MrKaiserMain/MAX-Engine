"""Optional smaller MCP catalog. Full read-only registry remains available on demand."""
import json, sys, re
from stream_guard import strict_json
from ultra_tools import TOOLS, call_tool, rpc, tool, validate
DIRECT=('calculate','python_syntax','json_validate','knowledge_search','knowledge_chunk','read_skill','sample_summary')
DISCOVER={'name':'find_tools','description':'Find additional local read-only tools by keyword. Returns their exact input schemas.','inputSchema':{'type':'object','properties':{'query':{'type':'string','maxLength':200}},'required':['query'],'additionalProperties':False}}
RUN={'name':'run_tool','description':'Call a discovered local tool using its exact name and JSON object arguments encoded as a string. No shell, network or filesystem execution.','inputSchema':{'type':'object','properties':{'name':{'type':'string','maxLength':64},'arguments_json':{'type':'string','maxLength':100000}},'required':['name','arguments_json'],'additionalProperties':False}}

def catalog():return [TOOLS[n][0] for n in DIRECT]+[DISCOVER,RUN]
def execute(name,args):
    if name in DIRECT:return call_tool(name,args)
    if name not in ('find_tools','run_tool') or not isinstance(args,dict):raise ValueError('Unknown tool')
    schema=(DISCOVER if name=='find_tools' else RUN)['inputSchema']
    if set(args)!=set(schema['required']):raise ValueError('Invalid arguments')
    for k,v in args.items():validate(v,schema['properties'][k])
    if name=='run_tool':return call_tool(args['name'],strict_json(args['arguments_json']))
    q=args['query'].casefold(); terms=re.findall(r'\w+',q); aliases={'математика':'calculate statistics','дата':'date','таблица':'csv','текст':'text','память':'memory','скорость':'speed','хэш':'sha hash','навыки':'skill','код':'python','время':'date time','контекст':'token','кеш':'kv'}
    terms+=list(t for x in terms for t in aliases.get(x,'').split())
    if not terms:raise ValueError('Query required')
    results=[]
    for n,(spec,_) in TOOLS.items():
        desc=spec['description'].casefold(); score=sum(3*(t in n)+(t in desc) for t in set(terms))
        if score:results.append((score,n,spec))
    return json.dumps({'tools':[s for _,_,s in sorted(results,key=lambda x:(-x[0],x[1]))[:5]],'hint':'Use run_tool with exact schema; refine query if missing.'},ensure_ascii=False)

def dispatch(req):
    if not isinstance(req,dict):return {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request'}}
    if 'id' not in req:return None
    if req.get('method') not in ('tools/list','tools/call'):return rpc(req)
    base={'jsonrpc':'2.0','id':req['id']}
    if req['method']=='tools/list':return {**base,'result':{'tools':catalog()}}
    try:
        p=req.get('params') or {}; raw=execute(p.get('name'),p.get('arguments',{}));r={'content':[{'type':'text','text':raw}]}
    except Exception as e:r={'isError':True,'content':[{'type':'text','text':str(e)[:300]}]}
    return {**base,'result':r}
if __name__=='__main__':
    from bounded_stdio import frames
    for line in frames(sys.stdin.buffer):
        try:
            if line is None:raise ValueError('Request too large')
            r=dispatch(strict_json(line))
        except (ValueError,RecursionError):r={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        if r is not None:sys.stdout.buffer.write((json.dumps(r,ensure_ascii=False)+'\n').encode('utf-8'));sys.stdout.buffer.flush()
