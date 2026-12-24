"""Paired smoke benchmark. No execution of generated code; no external network."""
import argparse, csv, http.client, json, statistics, time
from pathlib import Path
from datetime import datetime
CASES=[
 ('math','Вычисли 173*29-48. Верни только целое число.','4969'),
 ('logic','У всех A есть B. Ни у одного B нет C. Может ли A иметь C? Ответь только НЕТ или ДА.','НЕТ'),
 ('python','Что печатает Python: print([i*i for i in range(5) if i%2])? Верни только JSON-массив.','[1,9]'),
 ('sorting','Отсортируй по возрастанию: 12, -3, 0, 7, -10. Ответ только JSON-массив.','[-10,-3,0,7,12]'),
 ('json','Верни строго JSON-объект с полями ok=true, count=3, без markdown.','{"ok":true,"count":3}'),
 ('unicode','Какой результат выполнения Python: len("привет")? Верни только число.','6'),
 ('sql','В таблице x(v) значения NULL, 2, 2, 5. Каков COUNT(DISTINCT v)? Верни только число.','2'),
 ('instruction','Верни только строку «МАКС-5060» без кавычек, пунктуации и пояснений.','МАКС-5060'),
 ('reason','Из 100 деталей 8 бракованных. Затем добавили 25 исправных. Какой процент бракованных? Верни число без знака процента.','6.4'),
 ('code','Что напечатает Python: a=[1,2]; b=a; b.append(3); print(len(a)). Только число.','3'),
]
TOOL={'type':'function','function':{'name':'lookup_price','description':'Get price by product id','parameters':{'type':'object','properties':{'id':{'type':'string'}},'required':['id'],'additionalProperties':False}}}

def grade(text,expected):
    if not isinstance(text,str):return False
    try:
        actual, target=json.loads(text.strip()),json.loads(expected)
        return type(actual) is type(target) and actual==target
    except (ValueError,TypeError):return text.strip().casefold()==expected.casefold()

def call(port,body,token=''):
    import os
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=600)
    headers={'Content-Type':'application/json'}
    if token:headers['Authorization']='Bearer '+token
    t=time.monotonic()
    try:
        c.request('POST','/v1/chat/completions',json.dumps(body,ensure_ascii=False).encode(),headers);r=c.getresponse(); raw=r.read();dt=time.monotonic()-t
        if r.status!=200:raise RuntimeError(f'HTTP {r.status}: {raw[:200]!r}')
        data=json.loads(raw); choice=data['choices'][0];return choice,dt,data.get('usage',{})
    finally:c.close()

def run(port,model,case,token):
    name,prompt,expected=case
    b={'model':model,'messages':[{'role':'user','content':prompt}],'max_tokens':4096,'temperature':0,'stream':False}
    if name=='tool':b.update(tools=[TOOL],tool_choice='auto')
    try:
        ch,dt,u=call(port,b,token);m=ch['message'];text=m.get('content') or ''
        if name=='tool':
            calls=m.get('tool_calls') or []
            try: ok=len(calls)==1 and calls[0]['function']['name']=='lookup_price' and json.loads(calls[0]['function']['arguments'])=={'id':'A17'}
            except (KeyError,ValueError,TypeError):ok=False
        else:ok=grade(text,expected) and ch.get('finish_reason')!='length'
        return {'model':model,'case':name,'correct':ok,'seconds':round(dt,3),'completion_tokens':u.get('completion_tokens'),'finish':ch.get('finish_reason'),'answer':text[:1000],'error':''}
    except Exception as e:return {'model':model,'case':name,'correct':False,'seconds':None,'completion_tokens':None,'finish':None,'answer':'','error':str(e)[:250]}

def main():
    import os
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8090);p.add_argument('--label',default='local');p.add_argument('--repeat',type=int,default=2);p.add_argument('--models',nargs='+',default=['qwen-base','qwen-max','qwen-max-deep']);a=p.parse_args()
    if not 1<=a.repeat<=10:p.error('repeat must be 1..10')
    token=os.environ.get('QWENMAX_TOKEN','');cases=CASES+[('tool','Вызови инструмент lookup_price для товара A17. Не придумывай цену.','')];rows=[]
    # Alternate the profile order between repeats to reduce cache/order bias.
    for i in range(a.repeat):
        for case in cases:
            for m in (a.models if i%2==0 else list(reversed(a.models))):
                row=run(a.port,m,case,token);row['repeat']=i+1;rows.append(row);print(m,case,'PASS' if row['correct'] else 'FAIL',row['seconds'],row['error'],flush=True)
    summary={}
    for m in a.models:
        rs=[x for x in rows if x['model']==m];passed=[x for x in rs if x['correct'] and x['seconds'] is not None];valid=[x['seconds'] for x in rs if x['seconds'] is not None]
        summary[m]={'pass':len(passed),'total':len(rs),'errors':sum(bool(x['error']) for x in rs),'median_seconds_all_completed':statistics.median(valid) if valid else None,'median_seconds_correct_only':statistics.median(x['seconds'] for x in passed) if passed else None}
    from max_paths import REPORTS
    out=REPORTS;out.mkdir(parents=True,exist_ok=True);name=''.join(c if c.isalnum() or c in '-_' else '_' for c in a.label);stem=out/(datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+name)
    stem.with_suffix('.json').write_text(json.dumps({'label':a.label,'summary':summary,'results':rows,'limitations':'Small exact-match suite; not a broad intelligence benchmark; no generated code executed; no cold-cache reset.'},ensure_ascii=False,indent=2),encoding='utf-8')
    with stem.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print(json.dumps(summary,ensure_ascii=False,indent=2));print('Saved:',stem)
if __name__=='__main__':main()
