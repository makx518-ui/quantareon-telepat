import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        pg = await (await b.new_context(viewport={'width':1600,'height':748})).new_page()
        await pg.goto('file:///home/claude/handoff/live/mock.html'); await pg.wait_for_timeout(800)
        for i in (1,2,3):
            el = await pg.query_selector(f'#s{i}'); await el.screenshot(path=f'/home/claude/handoff/live/mock{i}.png')
        await b.close()
asyncio.run(main())
