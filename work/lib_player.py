import asyncio, json
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True, args=['--autoplay-policy=no-user-gesture-required'])
        ctx = await b.new_context(viewport={'width':1903,'height':1000})
        await ctx.route(lambda u: u.endswith('/ghost') or u.endswith('/avatar/brain'), lambda r: r.fulfill(status=200, content_type='application/json', body='{"on":false,"brain":"off"}', headers={'access-control-allow-origin':'*'}))
        pg = await ctx.new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded')
        await pg.wait_for_selector('#qn-ghost-ctl', state='attached', timeout=60000); await pg.wait_for_timeout(1500)
        print('button:', await pg.evaluate("[...document.querySelectorAll('#qn-ghost-ctl button')].map(b=>b.textContent||'dot')"))
        await pg.evaluate("document.querySelector('#qn-ghost-ctl [data-ghost=lib]').click()")
        await pg.wait_for_timeout(5000)
        st=lambda: pg.evaluate("[document.querySelector('[data-a=lbl]').textContent, QNGhost.state.phase, QNGhost.state.branch, QNGhost.state.audioTime, document.querySelectorAll('audio').length]")
        print('start', await st()); await pg.screenshot(path='/home/claude/handoff/live/libplayer.png')
        await pg.click('[data-a=next]'); await pg.wait_for_timeout(1500); print('next', await st())
        await pg.select_option('#qn-ghost-lib select', '31'); await pg.wait_for_timeout(2500); print('pick 32', await st())
        await pg.click('[data-a=pp]'); print('pause label', await pg.evaluate("document.querySelector('[data-a=pp]').textContent"))
        await pg.click('[data-a=stop]'); await pg.wait_for_timeout(500)
        print('closed:', await pg.evaluate("[!!document.getElementById('qn-ghost-layer'), QNGhost.running]"), errs[:3]); await b.close()
asyncio.run(main())
