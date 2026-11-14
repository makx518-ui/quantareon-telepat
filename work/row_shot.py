import asyncio, json
from playwright.async_api import async_playwright
async def route(r):
    return await r.fulfill(status=200, content_type='application/json', body=json.dumps({'on':True}), headers={'access-control-allow-origin':'*'})
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        ctx = await b.new_context(viewport={'width':1903,'height':1000}); await ctx.route(lambda u: u.endswith('/ghost'), route)
        await ctx.route(lambda u: u.endswith('/avatar/brain'), lambda r: r.fulfill(status=200, content_type='application/json', body='{"brain":"off"}', headers={'access-control-allow-origin':'*'}))
        pg = await ctx.new_page()
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded')
        await pg.wait_for_selector('#qn-ghost-ctl', state='attached', timeout=60000); await pg.wait_for_timeout(2000)
        await pg.evaluate("(()=>{const r=document.getElementById('qn-brain-row');const v=document.getElementById('vchat');const w=document.createElement('div');w.style.cssText='position:fixed;left:900px;top:200px;width:680px;z-index:99999;background:#0b1024;border:1px solid #c9993f;display:flex;flex-direction:column';(v||document.body).style&&0;w.className=v?v.className:'';document.body.appendChild(w);w.appendChild(r);})()")
        await pg.wait_for_timeout(500)
        await pg.evaluate("document.querySelector('#qn-ghost-ctl .dot').click()"); await pg.wait_for_timeout(1200)
        row = await pg.query_selector('#qn-brain-row'); bb = await row.bounding_box(); print(bb)
        await pg.screenshot(path='/home/claude/handoff/live/row.png', clip={'x':bb['x'],'y':bb['y']-60,'width':bb['width'],'height':bb['height']+70})
        await pg.evaluate("document.querySelector('#qn-ghost-ctl .dot').click()"); await pg.wait_for_timeout(600)
        await pg.screenshot(path='/home/claude/handoff/live/row2.png', clip={'x':bb['x'],'y':bb['y'],'width':bb['width'],'height':bb['height']})
        await b.close()
asyncio.run(main())
