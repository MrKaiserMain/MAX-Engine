"""Render actual HTML in a real browser with an explicitly in-memory API fixture.
This does not test browser-to-loopback HTTP or real inference.
"""
import json,shutil,os
from pathlib import Path
from ultra_tools import TOOLS,listskills
ROOT=Path(__file__).resolve().parent
FIXTURE=r'''window.__stored={};Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem:k=>window.__stored[k]??null,setItem:(k,v)=>{window.__stored[k]=v},removeItem:k=>{delete window.__stored[k]}}});window.__requests=[];window.fetch=async (url,options={})=>{
 const payload=options.body?JSON.parse(options.body):null;window.__requests.push({url,payload,headers:options.headers});
 const j=x=>new Response(JSON.stringify(x),{status:200,headers:{'Content-Type':'application/json'}});
 if(url==='/health')return j({status:'ok',engine:'basalt',context:8192,requests:3,last:{seconds:1.23}});
 if(url==='/ultra/hybrid')return j({available:true,median_reduction_percent:12.5,paired_reduction_percent:[10,15],options:{'resident-budget-gib':4,'prefill-cpu-share':0.3},historical:true});
 if(url==='/ultra/memory')return j({winner:'ram4',results:[{variant:'ram4',passed:4,seconds:10,memory:{min_available_ram_mib:3000}}]});
 if(url==='/ultra/performance')return j({window:3,successes:3,median_wall_s:1.23,median_visible_s:0.25,last:{request_bytes:3133,prompt_tokens:4096,cached_tokens:3500,completion_tokens:45,native:{predicted_per_second:70,prompt_per_second:200,draft_n:25,draft_n_accepted:20}}});
 if(url==='/ultra/knowledge/search')return j({results:[{chunk_id:1,title:'Проверяемая справка',excerpt:'Basalt · INT8 KV',kind:'bundled',source:'fixture:kb'}]});
 if(url==='/ultra/knowledge/context')return j({context:'Local reference fixture_data',sources:[{title:'Проверяемая справка',source:'fixture:kb'}]});
 if(url==='/ultra/catalog')return j(CATALOG);
 if(url==='/ultra/local/catalog')return j(LOCALCATALOG);
 if(url==='/ultra/local/run')return j({name:payload.name,result:{result:250},elapsed_ms:0.2,model_calls:0});
 if(url==='/v1/ultra/chat')return j({choices:[{message:{content:'42'},finish_reason:'stop'}],qwenmax:{tools:[{name:'calculate',ok:true}]}});
 if(url==='/v1/chat/completions'){const answer=payload.messages.at(-1)?.content==='Кодовый тест'?'Пример:\n```html\n<img src=x onerror=alert(1)>\n```':'Привет';const data=['data: '+JSON.stringify({choices:[{delta:{content:answer},finish_reason:null}]}),'data: '+JSON.stringify({choices:[{delta:{},finish_reason:'stop'}]}),'data: [DONE]'].join('\n\n')+'\n\n';return new Response(data,{status:200,headers:{'Content-Type':'text/event-stream'}})}
 return new Response('not found',{status:404});};'''.replace('LOCALCATALOG',json.dumps({'tools':__import__('local_workbench').catalog()},ensure_ascii=False)).replace('CATALOG',json.dumps({'skills':listskills(),'tools':list(TOOLS)},ensure_ascii=False))

def check_recovery(browser, html, preview):
    page = browser.new_page(viewport={'width': 1360, 'height': 920})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_content(html)
    page.locator('#status').get_by_text('READY', exact=False).wait_for(timeout=10000)
    page.locator('#clear').click()
    assert page.locator('#empty').is_visible()
    page.locator('[data-template="audit"]').click()
    assert 'Объект аудита' in page.locator('#question').input_value()
    page.locator('#question').fill('')
    for width, height in ((320, 640), (390, 844), (768, 900), (1024, 600), (1360, 920)):
        page.set_viewport_size({'width': width, 'height': height})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, height)
        assert page.locator('#send').is_visible()
        assert page.evaluate("""() => {
            const region=document.querySelector('#conversation').getBoundingClientRect();
            const buttons=[...document.querySelectorAll('#empty .starters button')];
            return buttons.length===4 && buttons.every(b=>{
                const r=b.getBoundingClientRect();
                return r.top>=region.top && r.bottom<=region.bottom+1 && r.left>=region.left && r.right<=region.right+1;
            });
        }"""), ('clipped welcome actions', width, height)
        if width<=480:
            assert page.evaluate("""() => {
                const actions=[...document.querySelectorAll('.composer-bottom .actions button')];
                return actions.length===3 && actions.every(b=>Math.abs(b.getBoundingClientRect().top-actions[0].getBoundingClientRect().top)<1);
            }"""), ('wrapped composer actions', width)
        if width in (320, 1360):
            page.screenshot(path=str(preview.with_name(f'workspace-{width}.png')), full_page=True)
    page.evaluate("""() => {
        const original = window.fetch;
        window.__failure = '503';
        window.fetch = async (url, options={}) => {
            if(url==='/v1/chat/completions') {
                if(window.__failure==='503')return new Response('',{status:503});
                if(window.__failure==='length')return new Response(
                    'data: {"choices":[{"delta":{"content":"partial"},"finish_reason":"length"}]}\\n\\ndata: [DONE]\\n\\n',
                    {headers:{'Content-Type':'text/event-stream'}});
                if(window.__failure==='abort')return new Promise((resolve,reject)=>{
                    options.signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true});
                });
                if(window.__failure==='review'&&JSON.parse(options.body).model==='qwen-max-deep')return new Response('',{status:503});
            }
            return original(url,options);
        };
    }""")
    for mode in ('503', 'length', 'abort'):
        page.evaluate('(mode)=>window.__failure=mode', mode)
        prompt = 'Повтор: ' + mode
        page.locator('#question').fill(prompt)
        page.locator('#send').click()
        if mode == 'abort':
            page.locator('#stop').wait_for()
            page.wait_for_function("document.querySelector('#question').readOnly")
            page.locator('#stop').click()
        page.locator('#notice').get_by_text('Запрос возвращён в редактор', exact=False).wait_for(timeout=10000)
        assert page.locator('#question').input_value() == prompt
        assert not page.locator('#question').evaluate('(e)=>e.readOnly')
        assert page.locator('#exportchat').is_disabled()
    page.evaluate("window.__failure='review'")
    page.locator('#review').check()
    page.locator('#question').fill('Первый ответ должен сохраниться')
    page.locator('#send').click()
    page.locator('#notice').get_by_text('HTTP 503', exact=False).wait_for(timeout=10000)
    assert page.locator('#question').input_value() == ''
    assert page.locator('#exportchat').is_enabled()
    page.locator('#clear').click()
    assert page.locator('#empty').is_visible()
    page.locator('.sessionbutton').last.click()
    assert page.locator('#empty').is_visible()
    assert not errors, errors
    page.close()
    print('Workspace recovery: empty sessions, 503, token limit, abort, failed review, 5 viewport sizes PASS.')


def main():
    from playwright.sync_api import sync_playwright
    html=(ROOT/'dashboard.html').read_text(encoding='utf-8').replace('<body>','<body><script>'+FIXTURE+'</script>',1)
    with sync_playwright() as p:
        exe=shutil.which('chromium') or shutil.which('google-chrome');browser=p.chromium.launch(executable_path=exe,headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1360,'height':1000},device_scale_factor=1);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.set_content(html)
        page.locator('#status').get_by_text('READY',exact=False).wait_for(timeout=10000);assert page.locator('#engine').inner_text()=='Basalt · Blackwell';assert page.locator('#send').is_enabled()
        page.locator('#question').fill('Привет!');page.locator('#send').click();page.locator('#notice').get_by_text('Готово за',exact=False).wait_for(timeout=10000);assert page.locator('.message .content').last.inner_text()=='Привет'
        page.locator('#localtools').check();page.locator('#question').fill('вычисли 6*7');page.locator('#send').click();page.get_by_text('Инструменты: calculate',exact=False).wait_for(timeout=10000);assert page.locator('.message .content').last.inner_text()=='42'
        page.locator('#mode').select_option('qwen-base');assert page.locator('#localtools').is_disabled();assert page.locator('#review').is_disabled();page.locator('#mode').select_option('qwen-max');page.locator('#localtools').uncheck();page.locator('#review').check();page.locator('#question').fill('Проверь ответ');page.locator('#send').click();page.get_by_text('Qwen MAX · проверка',exact=True).wait_for(timeout=10000);page.locator('#notice').get_by_text('Готово за',exact=False).wait_for(timeout=10000)
        page.get_by_text('Memory Lab · калибровка',exact=True).click();assert 'ram4' in page.locator('#memoryresult').inner_text();page.get_by_text('Библиотека навыков и инструментов',exact=True).click();page.locator('#skillfilter').fill('quantization');assert page.locator('#catalog > div').count()==1;page.locator('#skillfilter').fill('');assert page.locator('#catalog > div').count()==49
        page.locator('#hybridpanel summary').click();page.locator('#hybridresult').get_by_text('12.5%',exact=False).wait_for(timeout=10000);assert 'prefill-cpu-share' in page.locator('#hybridresult').inner_text();page.locator('#hybridpanel summary').click()
        page.get_by_text('Performance · живые метрики',exact=True).click();page.get_by_text('Кешированных токенов (API): 3500',exact=True).wait_for(timeout=10000);assert '70' in page.locator('#perfstats').inner_text();assert page.evaluate("new Set(window.__requests.filter(r=>r.payload).map(r=>r.headers['x-session-id'])).size===1")
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth');preview=Path(os.environ.get('QWENMAX_PREVIEW',str(__import__('max_paths').REPORTS/'Qwen_MAX_ULTRA_preview.png')));preview.parent.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(preview),full_page=True)
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= innerWidth');page.locator('#clear').click();assert page.locator('.message').count()==0;page.locator('#question').fill('Новая сессия');page.locator('#review').uncheck();page.locator('#send').click();page.locator('#notice').get_by_text('Готово за',exact=False).wait_for(timeout=10000);assert page.evaluate("new Set(window.__requests.filter(r=>r.payload).map(r=>r.headers['x-session-id'])).size===2");assert not errors,errors
        # New 5.2 session navigation and explicit retrieval: no model call until submit.
        page.locator('#knowledgequery').fill('Basalt');page.locator('#knowledgego').click();page.get_by_text('Проверяемая справка',exact=True).wait_for(timeout=10000)
        page.locator('#fuzzyknowledge').check();page.locator('#knowledgego').click();page.wait_for_function("window.__requests.some(r=>r.url==='/ultra/knowledge/search' && r.payload.fuzzy===true)");page.get_by_text('Проверяемая справка',exact=True).wait_for(timeout=10000);page.locator('#fuzzyknowledge').uncheck()
        page.get_by_role('button',name='В запрос',exact=True).click();assert 'fixture:kb' in page.locator('#question').input_value()
        page.locator('#question').fill('черновик второй сессии');page.locator('.sessionbutton').last.click();assert page.locator('.message').count()==6
        page.locator('.sessionbutton').first.click();assert page.locator('#question').input_value()=='черновик второй сессии';assert page.locator('.message').count()==2
        assert page.locator('#exportchat').is_enabled();assert not errors,errors
        page.locator('#persist').check();assert page.evaluate("JSON.parse(window.__stored['qwenmax-workspace-v1']).sessions.length===2")
        page.locator('#persist').uncheck();assert page.evaluate("!('qwenmax-workspace-v1' in window.__stored)")
        page.locator('#question').fill('Кодовый тест');page.locator('#send').click();page.locator('#notice').get_by_text('Готово за',exact=False).wait_for(timeout=10000)
        assert page.locator('.message code').last.inner_text()=='<img src=x onerror=alert(1)>';assert page.locator('.message img').count()==0
        assert page.get_by_role('button',name='Копировать код').is_visible();assert not errors,errors
        page.locator('#evidence').check();page.locator('#question').fill('Basalt memory');page.locator('#send').click();page.locator('#notice').get_by_text('Готово за',exact=False).wait_for(timeout=10000);assert page.locator('.evidence-trace').last.is_visible();assert page.evaluate("window.__requests.some(r=>r.url==='/v1/chat/completions' && r.payload.messages.at(-1).content.includes('fixture_data'))");page.locator('#persist').check();assert page.evaluate("!window.__stored['qwenmax-workspace-v1'].includes('fixture_data')");page.locator('#persist').uncheck();page.locator('#evidence').uncheck();assert not errors,errors
        page.set_viewport_size({'width':1360,'height':920});page.locator('#perfpanel').evaluate('(e)=>e.open=false');page.locator('#memoryresult').evaluate('(e)=>e.closest("details").open=false');page.locator('#catalog').evaluate('(e)=>e.closest("details").open=false');page.locator('#question').fill('');page.screenshot(path=str(preview),full_page=False)
        # 5.5 local lab: separate result, no model request, manual inclusion only.
        page.locator('#localpanel summary').first.click();page.wait_for_function("document.querySelector('#localname').options.length===39")
        page.locator('#localrun').click();page.locator('#localstatus').get_by_text('0 вызовов модели',exact=False).wait_for(timeout=10000)
        assert '250' in page.locator('#localresult').inner_text();assert page.evaluate("window.__requests.filter(r=>r.url==='/ultra/local/run').length===1")
        assert page.locator('#question').input_value()=='';page.locator('#localcopy').click();assert '250' in page.locator('#question').input_value()
        page.locator('#question').fill('');page.locator('#localargs').fill('broken');page.locator('#localrun').click();assert 'Ошибка JSON' in page.locator('#localstatus').inner_text()
        page.locator('#localexample').click();page.locator('#localrun').click();page.locator('#localstatus').get_by_text('0 вызовов модели',exact=False).wait_for(timeout=10000)
        page.locator('#localpanel').evaluate('(e)=>e.scrollIntoView({block:"center"})');assert page.evaluate('document.documentElement.scrollWidth <= innerWidth');page.screenshot(path=str(preview),full_page=False)
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= innerWidth');assert not errors,errors
        # A separate CPU-only fixture must open the lab automatically and disable chat.
        local_html=html.replace("status:'ok',engine:'basalt'", "status:'local_only',engine:'local'")
        local=browser.new_page(viewport={'width':1360,'height':920},device_scale_factor=1);local_errors=[];local.on('pageerror',lambda e:local_errors.append(str(e)));local.set_content(local_html)
        local.locator('#status').get_by_text('CPU · БЕЗ МОДЕЛИ',exact=True).wait_for(timeout=10000);local.wait_for_function("document.querySelector('#localname').options.length===39")
        assert local.locator('#send').is_disabled();assert local.locator('#localpanel').evaluate('(e)=>e.open');assert not local.locator('#modelsettings').is_visible()
        local.locator('#localrun').click();local.locator('#localstatus').get_by_text('0 вызовов модели',exact=False).wait_for(timeout=10000)
        assert not local_errors,local_errors;assert local.evaluate('document.documentElement.scrollWidth <= innerWidth');local.screenshot(path=str(preview),full_page=False)
        local.set_viewport_size({'width':390,'height':844});assert local.evaluate('document.documentElement.scrollWidth <= innerWidth');assert local.locator('#send').is_disabled()
        local.set_viewport_size({'width':320,'height':640});assert local.evaluate('document.documentElement.scrollWidth <= innerWidth');local.screenshot(path=str(preview.with_name('workbench-320.png')),full_page=True)
        check_recovery(browser, html, preview)
        browser.close()
    print('Offline browser fixture: layout at 1360/390 px, Basalt status, streaming, tool trace, review, skill search, mode gating, performance panel, session identity, reset and explicit local lab and CPU-only startup PASS. No live HTTP or GPU.')
if __name__=='__main__':main()
