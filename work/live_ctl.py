import asyncio, json
from datetime import datetime, timezone, timedelta
from playwright.async_api import async_playwright
OUT='/home/claude/handoff/live/'
state={'on': False}; posts=[]
async def route(r):
    req=r.request
    if req.url.endswith('/ghost') and req.method=='POST':
        b=json.loads(req.post_data); posts.append(b)
        if b.get('key')!='testkey-ghost-1': return await r.fulfill(status=403, body='{}')
        state['on']=b['on']; return await r.fulfill(status=200, content_type='application/json', body=json.dumps({'on':state['on']}), headers={'access-control-allow-origin':'*'})
    if '/ghost' in req.url: return await r.fulfill(status=200, content_type='application/json', body=json.dumps({'on':state['on']}), headers={'access-control-allow-origin':'*'})
    return await r.continue_()
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        tz='Europe/Samara'   # UTC+4 like Izhevsk
        print('local time in browser tz:', (datetime.now(timezone.utc)+timedelta(hours=4)).strftime('%H:%M'))
        # ---- owner
        ctx = await b.new_context(viewport={'width':1903,'height':1000}, timezone_id=tz); await ctx.route(lambda u: u.endswith('/ghost'), route)
        pg = await ctx.new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded')
        await pg.wait_for_selector('#qn-ghost-ctl', state='attached', timeout=60000); await pg.wait_for_timeout(1500)
        ctl = lambda: pg.evaluate("(()=>{const c=document.getElementById('qn-ghost-ctl');return {on:c.querySelector('[data-ghost=on]').className, off:c.querySelector('[data-ghost=off]').className, dot:c.querySelector('.dot').className, running:QNGhost.running, prev:c.previousElementSibling&&c.previousElementSibling.className}})()")
        print('owner start:', await ctl())
        await pg.evaluate("document.getElementById('vchat') && (document.getElementById('vchat').style.display='flex', document.getElementById('vchat').hidden=false, document.getElementById('vchat').classList.add('open'))")
        await pg.evaluate("document.querySelector('#qn-ghost-ctl [data-ghost=on]').click()"); await pg.wait_for_timeout(800)
        print('after вкл:', await ctl(), 'server on:', state['on'])
        await pg.evaluate("document.querySelector('#qn-ghost-ctl .dot').click()"); await pg.wait_for_timeout(2000)
        print('after dot (green):', await ctl())
        row = await pg.query_selector('#qn-brain-row'); 
        try: await row.screenshot(path=OUT+'row.png')
        except Exception as e: print('row screenshot failed', e)
        await pg.evaluate("document.querySelector('#qn-ghost-ctl .dot').click()"); await pg.wait_for_timeout(800)
        print('after dot again (red):', await ctl())
        await pg.evaluate("document.querySelector('#qn-ghost-ctl .dot').click()"); await pg.wait_for_timeout(500)
        await pg.reload(wait_until='domcontentloaded'); await pg.wait_for_timeout(9000)
        print('owner reload with green dot -> running:', await pg.evaluate('QNGhost.running'))
        await pg.evaluate("document.querySelector('#qn-ghost-ctl .dot').click()"); await pg.wait_for_timeout(500)
        print('owner errors', errs[:3]); await ctx.close()
        # ---- visitor, switch on
        for label in ['visitor on (1st)', 'visitor on (reload, same night)']:
            if label.endswith('(1st)'):
                vctx = await b.new_context(viewport={'width':1903,'height':1000}, timezone_id=tz); await vctx.route(lambda u: u.endswith('/ghost'), route)
                vp = await vctx.new_page()
                await vp.goto('http://127.0.0.1:8090/ru.html', wait_until='domcontentloaded')
            else:
                await vp.reload(wait_until='domcontentloaded')
            await vp.wait_for_timeout(12000)
            print(label, '-> ghost:', await vp.evaluate('QNGhost.running'), 'controls:', await vp.evaluate("!!document.getElementById('qn-ghost-ctl')"))
        await vctx.close()
        state['on']=False
        v2 = await b.new_context(viewport={'width':1903,'height':1000}, timezone_id=tz); await v2.route(lambda u: u.endswith('/ghost'), route)
        vp2 = await v2.new_page(); await vp2.goto('http://127.0.0.1:8090/ru.html', wait_until='domcontentloaded'); await vp2.wait_for_timeout(12000)
        print('visitor off -> ghost:', await vp2.evaluate('QNGhost.running'))
        v3 = await b.new_context(viewport={'width':1903,'height':1000}, timezone_id='UTC'); await v3.route(lambda u: u.endswith('/ghost'), route); state['on']=True
        vp3 = await v3.new_page(); await vp3.goto('http://127.0.0.1:8090/ru.html', wait_until='domcontentloaded'); await vp3.wait_for_timeout(12000)
        print('visitor on but daytime (UTC', datetime.now(timezone.utc).strftime('%H:%M'), ') -> ghost:', await vp3.evaluate('QNGhost.running'))
        print('POSTs:', posts)
        await b.close()
asyncio.run(main())
