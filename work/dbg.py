import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True)
        pg = await (await b.new_context(viewport={'width':1903,'height':1000})).new_page()
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1&ghost=1', wait_until='domcontentloaded')
        for i in range(6):
            await pg.wait_for_timeout(5000)
            print(await pg.evaluate("""(()=>{const s=document.querySelector('#qn-cabinet-stage');const a=s&&s.querySelector('.qn-greet-still>img');
              return {cls:s&&s.className, revealed:document.body.classList.contains('qn-cabinet-revealed'), anchor:!!a, complete:a&&a.complete, nw:a&&a.naturalWidth, btn:!!document.getElementById('qn-ghost-btn'), owner:window.__QNAmveraOwner, state:window.QNGhost&&QNGhost.state}})()"""))
        await b.close()
asyncio.run(main())
