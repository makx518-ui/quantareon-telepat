import asyncio
from playwright.async_api import async_playwright
OUT='/home/claude/handoff/live/'
FAKE = """(()=>{ if (window.qnGramophone) return 'real';
  const box=document.createElement('div'); box.id='qn-gramophone'; const b=document.createElement('button'); b.setAttribute('aria-pressed','true'); box.append(b); document.body.append(box);
  const audio={paused:false}; window.__gramLog=[];
  window.qnGramophone={audio, play(){audio.paused=false;b.setAttribute('aria-pressed','true');__gramLog.push('play')}, stop(){audio.paused=true;b.setAttribute('aria-pressed','false');__gramLog.push('stop')}};
  return 'fake'; })()"""
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True, args=['--autoplay-policy=user-gesture-required'])
        ctx = await b.new_context(viewport={'width':1903,'height':1000})
        await ctx.add_init_script('''(()=>{let unlocked=false;['pointerdown','keydown','touchend'].forEach(n=>addEventListener(n,()=>{unlocked=true},true));
          const orig=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){return unlocked?orig.call(this):Promise.reject(new DOMException('blocked','NotAllowedError'))};})()''')
        pg = await ctx.new_page()
        errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1&ghost=1', wait_until='domcontentloaded')
        await pg.wait_for_timeout(1500); print('gramophone:', await pg.evaluate(FAKE))
        await pg.wait_for_selector('#qn-ghost-layer', timeout=90000, state='attached')
        print('music log at start:', await pg.evaluate('__gramLog'), 'state', await pg.evaluate('QNGhost.state'))
        st = await pg.query_selector('#qn-cabinet-stage')
        await pg.wait_for_timeout(9000)
        print('9s without click:', await pg.evaluate('QNGhost.state'))
        await pg.wait_for_timeout(3000); await st.screenshot(path=OUT+'hold2.png'); await st.screenshot(path=OUT+'hold.png')
        box = await st.bounding_box()
        await pg.mouse.click(box['x']+150, box['y']+box['height']*0.85)
        for i in range(8):
            await pg.wait_for_timeout(1000); print(' ', i+1, await pg.evaluate('QNGhost.state'))
        print('7.5s after click:', await pg.evaluate('QNGhost.state')); await st.screenshot(path=OUT+'hold_after.png')
        await pg.evaluate('QNGhost.stop()'); await pg.wait_for_timeout(500)
        print('music log after stop:', await pg.evaluate('__gramLog'))
        print('page errors:', errs[:5]); await b.close()
asyncio.run(main())
