import asyncio, sys, time
from playwright.async_api import async_playwright
BR=sys.argv[1]
FAKE = open('live_hold.py').read().split('FAKE = """')[1].split('"""')[0]
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        ctx = await b.new_context(viewport={'width':1903,'height':1000})
        await ctx.add_init_script('''(()=>{let unlocked=false;['pointerdown','keydown','touchend'].forEach(n=>addEventListener(n,()=>{unlocked=true},true));
          const orig=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){return unlocked?orig.call(this):Promise.reject(new DOMException('blocked','NotAllowedError'))};
          addEventListener('qn:ghost-ended',e=>{window.__ended=e.detail;window.__endedAt=performance.now()});})()''')
        pg = await ctx.new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1&ghost=1', wait_until='domcontentloaded')
        await pg.wait_for_timeout(1500); await pg.evaluate(FAKE)
        await pg.wait_for_selector('#qn-ghost-layer', timeout=90000, state='attached')
        await pg.wait_for_timeout(6000)
        st = await pg.query_selector('#qn-cabinet-stage'); box = await st.bounding_box()
        await pg.mouse.click(box['x']+150, box['y']+box['height']*0.85); t0=time.time()
        await pg.wait_for_selector('#qn-ghost-pay:not([hidden])', timeout=90000)
        print(BR, 'popup after click', round(time.time()-t0,1), 's', await pg.evaluate('QNGhost.state'))
        if BR=='yes':
            await pg.wait_for_timeout(1200); await pg.click('#qn-ghost-pay button')
        await pg.wait_for_function('window.__ended', timeout=120000, polling=500)
        print(BR, 'ended', await pg.evaluate('__ended'), 'after click', round(time.time()-t0,1), 's')
        print(BR, 'music log', await pg.evaluate('__gramLog'), 'layer left', await pg.evaluate("!!document.getElementById('qn-ghost-layer')"),
              'pay left', await pg.evaluate("!!document.getElementById('qn-ghost-pay')"), 'errors', errs[:3])
        await b.close()
asyncio.run(main())
