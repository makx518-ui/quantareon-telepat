import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        for vp in [{'width':1903,'height':1000},{'width':390,'height':844}]:
            pg = await (await b.new_context(viewport=vp)).new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
            await pg.goto('http://127.0.0.1:8090/ru.html?ghost=1', wait_until='domcontentloaded'); await pg.wait_for_timeout(15000)
            print(vp['width'], 'visitor: owner', await pg.evaluate('window.__QNAmveraOwner'), 'button', await pg.evaluate("!!document.getElementById('qn-ghost-btn')"),
                  'layer', await pg.evaluate("!!document.getElementById('qn-ghost-layer')"), 'QNGhost', await pg.evaluate('typeof QNGhost'), 'errors', errs[:3])
            if vp['width']==390:
                pg2 = await (await b.new_context(viewport=vp, is_mobile=True, has_touch=True)).new_page()
                await pg2.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded'); await pg2.wait_for_selector('#qn-ghost-btn', state='attached', timeout=60000)
                await pg2.wait_for_timeout(1500); await pg2.screenshot(path='/home/claude/handoff/live/phone_btn.png', clip={'x':0,'y':744,'width':390,'height':100})
        await b.close()
asyncio.run(main())
