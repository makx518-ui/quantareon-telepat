import asyncio
from playwright.async_api import async_playwright
OUT='/home/claude/handoff/live/'
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)   # normal autoplay rules
        ctx = await b.new_context(viewport={'width': 1903, 'height': 1000})
        pg = await ctx.new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1&ghost=1', wait_until='domcontentloaded', timeout=60000)
        await pg.wait_for_selector('#qn-ghost-layer', timeout=90000, state='attached')
        st = await pg.query_selector('#qn-cabinet-stage')
        gram = "(()=>{const g=window.qnGramophone;const b=document.querySelector('#qn-gramophone button[aria-pressed]');return g?{wanted:b&&b.getAttribute('aria-pressed'),paused:g.audio.paused}:'no gramophone'})()"
        print('start:', await pg.evaluate('QNGhost.state'), 'music:', await pg.evaluate(gram))
        await pg.wait_for_timeout(7000)
        print('no click 7s:', await pg.evaluate('QNGhost.state')); await st.screenshot(path=OUT+'run_hold.png')
        box = await st.bounding_box()
        await pg.mouse.click(box['x']+200, box['y']+box['height']*0.8)
        await pg.wait_for_timeout(8000)
        print('8s after click:', await pg.evaluate('QNGhost.state'), 'music:', await pg.evaluate(gram)); await st.screenshot(path=OUT+'run_seated.png')
        await pg.wait_for_selector('#qn-ghost-pay:not([hidden])', timeout=90000)
        await pg.wait_for_timeout(1500)
        print('popup:', await pg.evaluate('QNGhost.state'))
        await pg.click('#qn-ghost-pay button')
        await pg.wait_for_timeout(1000)
        print('after pay click:', await pg.evaluate('QNGhost.state')); await st.screenshot(path=OUT+'run_paid.png')
        await pg.wait_for_timeout(3000)
        print('3s later:', await pg.evaluate('QNGhost.state'), 'pay hidden:', await pg.evaluate("!document.getElementById('qn-ghost-pay')||document.getElementById('qn-ghost-pay').hidden"))
        await pg.evaluate('QNGhost.stop()'); await pg.wait_for_timeout(1500)
        print('after stop:', await pg.evaluate('QNGhost.state'), 'music:', await pg.evaluate(gram), 'layer left:', await pg.evaluate("!!document.getElementById('qn-ghost-layer')"))
        print('page errors:', errs[:5])
        await b.close()
asyncio.run(main())
