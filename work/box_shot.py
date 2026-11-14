import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        pg = await (await b.new_context(viewport={'width':420,'height':1400}, device_scale_factor=440/380)).new_page()
        await pg.goto('file:///home/claude/handoff/live/boxes.html'); await pg.wait_for_timeout(600)
        for i in (1,2,3):
            el = await pg.query_selector(f'#s{i} .box'); await el.screenshot(path=f'/home/claude/handoff/live/box{i}.png', omit_background=True)
        await b.close()
asyncio.run(main())
