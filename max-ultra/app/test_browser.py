"""Optional developer test: Playwright + Chromium; runtime does not need these."""
import os, shutil, threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from qwenmax import State,server
from test_qwenmax import Mock,serve

def main():
    from playwright.sync_api import sync_playwright
    backend=serve(ThreadingHTTPServer(('127.0.0.1',0),Mock));gw=serve(server(State(backend.server_port),0));url=f'http://127.0.0.1:{gw.server_port}/'
    try:
        with sync_playwright() as p:
            exe=None if Path(p.chromium.executable_path).is_file() else (shutil.which('chromium') or shutil.which('google-chrome'))
            b=p.chromium.launch(executable_path=exe,headless=True,args=['--no-sandbox'])
            page=b.new_page(viewport={'width':1360,'height':920},device_scale_factor=1);errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
            page.goto(url);page.locator('#status').get_by_text('READY',exact=False).wait_for(timeout=10000)
            assert page.locator('#send').is_enabled()
            page.locator('#question').fill('Привет!');page.locator('#send').click();page.locator('#notice').get_by_text('Готово за',exact=False).wait_for(timeout=10000)
            assert page.locator('.message .content').last.inner_text()=='Привет'
            page.locator('#review').check();page.locator('#question').fill('Проверь ответ');page.locator('#send').click();page.locator('.message .role').get_by_text('Qwen MAX · проверка',exact=True).wait_for(timeout=10000);page.locator('#notice').get_by_text('Готово за',exact=False).wait_for(timeout=10000)
            assert page.locator('.message .content').last.inner_text()=='Привет';assert len(Mock.seen)==3
            page.locator('#clear').click();assert page.locator('.message').count()==0
            assert page.locator('#empty').is_visible()
            assert page.locator('#budget').inner_text().startswith('0 символов JSON')
            page.locator('button[data-template=audit]').click();assert 'Объект аудита:' in page.locator('#question').input_value()
            page.locator('#question').fill('a"b\nс')
            size=page.evaluate("JSON.stringify([{role:'user',content:document.getElementById('question').value.trim()}]).length")
            assert page.locator('#budget').inner_text().startswith(str(size)+' символов JSON')
            page.locator('#question').fill('')
            page.locator('.sessionbutton').last.click();assert page.locator('.message').count()>0
            page.locator('.sessionbutton').first.click();assert page.locator('#empty').is_visible()
            page.locator('.sessionrow.selected .delete-session').click();assert page.locator('#empty').is_visible()
            page.locator('#persist').check();page.reload()
            page.locator('#status').get_by_text('READY',exact=False).wait_for(timeout=10000)
            assert page.locator('#empty').is_visible();assert page.locator('#persist').is_checked()
            page.locator('#persist').uncheck()
            page.locator('#mode').select_option('qwen-base');assert page.locator('#review').is_disabled()
            page.locator('#mode').select_option('qwen-max');page.locator('#review').uncheck()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            # Preview of actual UI using an explicitly identified mock backend.
            preview=Path(__file__).resolve().parent/'reports'/'Qwen_MAX_live_preview.png';preview.parent.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(preview),full_page=True)
            page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= innerWidth');assert page.locator('#question').is_visible();assert page.locator('#empty').is_visible();assert not errors,errors
            b.close()
    finally:
        for s in (gw,backend):s.shutdown();s.server_close()
    print('Browser: desktop and mobile layout, live health, streaming Cyrillic, review, reset, and raw-mode controls PASS; mock backend.')
if __name__=='__main__':main()
