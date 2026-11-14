import asyncio, sys, json
from playwright.async_api import async_playwright
OUT='/home/claude/handoff/live/'
async def main(width, height, tag, specs, mobile=False):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True,
            args=['--autoplay-policy=no-user-gesture-required'])
        ctx = await b.new_context(viewport={'width': width, 'height': height}, device_scale_factor=1,
                                  is_mobile=mobile, has_touch=mobile)
        pg = await ctx.new_page()
        errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded', timeout=60000)
        await pg.wait_for_selector('#qn-ghost-btn', timeout=60000, state='attached')
        await pg.wait_for_timeout(2500)
        st = await pg.query_selector('#qn-cabinet-stage')
        print(tag, 'stage', await st.bounding_box())
        for t, br in specs:
            await pg.evaluate(f"QNGhost.at({t}, '{br}')")
            await pg.wait_for_timeout(350)
            await pg.screenshot(path=f'{OUT}{tag}_{br}_{t}.png')
        await pg.evaluate("QNGhost.stop()")
        print('page errors:', [e for e in errs if 'ghost' in e.lower()][:5], 'total errors', len(errs))
        await b.close()
w,h,tag=int(sys.argv[1]),int(sys.argv[2]),sys.argv[3]
specs=json.loads(sys.argv[4]); mobile=len(sys.argv)>5
asyncio.run(main(w,h,tag,specs,mobile))
