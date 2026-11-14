import asyncio, json
from playwright.async_api import async_playwright
FLOAT = """(()=>{const v=document.getElementById('vchat');const s=document.createElement('style');
s.textContent="#vchat.qn-float{position:fixed!important;top:auto!important;right:0!important;bottom:0!important;left:auto!important;border-radius:14px 0 0 0!important;width:min(540px,94vw)!important;height:min(64vh,580px)!important;z-index:330!important;background:rgba(8,11,26,.94)!important}";
document.head.appendChild(s);document.body.appendChild(v);v.classList.add('qn-float','open');})()"""
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        ctx = await b.new_context(viewport={'width':1903,'height':1000})
        await ctx.route(lambda u: u.endswith('/ghost'), lambda r: r.fulfill(status=200, content_type='application/json', body='{"on":false}', headers={'access-control-allow-origin':'*'}))
        await ctx.route(lambda u: u.endswith('/avatar/brain'), lambda r: r.fulfill(status=200, content_type='application/json', body='{"brain":"off"}', headers={'access-control-allow-origin':'*'}))
        pg = await ctx.new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded')
        await pg.wait_for_selector('#qn-ghost-ctl', state='attached', timeout=60000); await pg.wait_for_timeout(1500)
        await pg.evaluate(FLOAT); await pg.wait_for_timeout(500)
        rect = lambda: pg.evaluate("(()=>{const r=document.getElementById('vchat').getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]})()")
        print('start', await rect())
        await pg.screenshot(path='/home/claude/handoff/live/chat_before.png')
        hb = await (await pg.query_selector('#vchat .vchat-head')).bounding_box()
        # grab an empty spot of the bar: find a point whose target is not a button
        pt = await pg.evaluate("""(()=>{const h=document.querySelector('#vchat .vchat-head').getBoundingClientRect();
          for(let x=h.right-6;x>h.left;x-=4){const el=document.elementFromPoint(x,h.top+h.height/2);if(el&&!el.closest('button,a,input')&&el.closest('.vchat-head'))return [x,h.top+h.height/2];}
          for(let x=h.left+4;x<h.right;x+=4){const el=document.elementFromPoint(x,h.top+4);if(el&&!el.closest('button,a,input')&&el.closest('.vchat-head'))return [x,h.top+4];} return null})()""")
        print('grab point', pt)
        await pg.mouse.move(*pt); await pg.mouse.down(); await pg.mouse.move(pt[0]-700, pt[1]-350, steps=12); await pg.mouse.up()
        print('after drag', await rect(), 'saved', await pg.evaluate("localStorage.getItem('qn-chat-pos')"))
        await pg.screenshot(path='/home/claude/handoff/live/chat_after.png')
        await pg.reload(wait_until='domcontentloaded'); await pg.wait_for_selector('#qn-ghost-ctl', state='attached'); await pg.wait_for_timeout(1500)
        await pg.evaluate(FLOAT); await pg.wait_for_timeout(500)
        print('after reload', await rect())
        hb = await pg.evaluate("(()=>{const h=document.querySelector('#vchat .vchat-head').getBoundingClientRect();return [h.left,h.top]})()")
        pt = await pg.evaluate("""(()=>{const h=document.querySelector('#vchat .vchat-head').getBoundingClientRect();
          for(let x=h.right-6;x>h.left;x-=4){const el=document.elementFromPoint(x,h.top+h.height/2);if(el&&!el.closest('button,a,input')&&el.closest('.vchat-head'))return [x,h.top+h.height/2];} return null})()""")
        await pg.mouse.dblclick(*pt); await pg.wait_for_timeout(300)
        print('after double click', await rect(), 'saved', await pg.evaluate("localStorage.getItem('qn-chat-pos')"))
        row = await pg.evaluate("(()=>{const r=document.getElementById('qn-brain-row').getBoundingClientRect(), d=document.querySelector('#qn-ghost-ctl .dot').getBoundingClientRect();return {rowRight:r.right,dotRight:d.right,rowH:r.height}})()")
        print('row', row, 'errors', errs[:3])
        await b.close()
asyncio.run(main())
