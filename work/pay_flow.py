import asyncio, json, sys, time
from playwright.async_api import async_playwright
MODE=sys.argv[1]   # pay | nopay | phone
OUT='/home/claude/handoff/live/'
calls={'status':0,'zakaz':[], 'otmena':0}
async def oplata(route):
    u=route.request.url
    if 'zakaz' in u:
        calls['zakaz'].append(json.loads(route.request.post_data))
        return await route.fulfill(status=200, content_type='application/json', body=json.dumps({'ok':True,'nomer':'abcdef0123456789','summa':503,'tarif':'donat-500','sostoyanie':'zhdet','telefon':'+7 962 881-39-56','bank':'Т-Банк','imya':'Александр Г. (Квантареон)','do':'2030-01-01T00:00:00+00:00'}))
    if 'status' in u:
        calls['status']+=1
        st='oplachen' if calls['status']>=4 else 'zhdet'
        return await route.fulfill(status=200, content_type='application/json', body=json.dumps({'ok':True,'nomer':'abcdef0123456789','summa':503,'sostoyanie':st,'klyuch':''}))
    if 'otmena' in u:
        calls['otmena']+=1; return await route.fulfill(status=200, content_type='application/json', body='{"ok":true}')
    return await route.continue_()
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True, args=['--autoplay-policy=no-user-gesture-required'])
        phone = MODE=='phone'
        ctx = await b.new_context(viewport={'width':390,'height':844} if phone else {'width':1903,'height':1000}, is_mobile=phone, has_touch=phone)
        await ctx.route('**/api/oplata/**', oplata)
        await ctx.route(lambda u: u.endswith('/ghost') or u.endswith('/avatar/brain'), lambda r: r.fulfill(status=200, content_type='application/json', body='{"on":false,"brain":"off"}', headers={'access-control-allow-origin':'*'}))
        pg = await ctx.new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded')
        await pg.wait_for_selector('#qn-ghost-ctl', state='attached', timeout=60000); await pg.wait_for_timeout(1500)
        await pg.evaluate('QNGhost.start()')
        await pg.wait_for_selector('#qn-ghost-pay:not([hidden])', timeout=90000); t0=time.time()
        await pg.wait_for_timeout(1200)
        st=lambda: pg.evaluate('QNGhost.state')
        print(MODE,'window 1:', await st()); await pg.screenshot(path=OUT+f'pay_{MODE}_1.png')
        if MODE=='nopay':
            await pg.wait_for_function("QNGhost.state && QNGhost.state.phase==='B'", timeout=30000, polling=200)
            print('nopay: branch after', round(time.time()-t0,1),'s', await st(), 'window hidden:', await pg.evaluate("document.getElementById('qn-ghost-pay').hidden"))
        else:
            await pg.click('#qn-ghost-pay [data-sum="500"]'); await pg.click('#qn-ghost-pay .go')
            await pg.wait_for_selector('#qn-ghost-pay .sum', timeout=10000); await pg.wait_for_timeout(1500)
            print(MODE,'window 2:', await st(), 'order sent:', calls['zakaz']); await pg.screenshot(path=OUT+f'pay_{MODE}_2.png')
            await pg.wait_for_function("QNGhost.state && QNGhost.state.phase==='B'", timeout=60000, polling=200)
            print(MODE,'after paid:', await st(), 'status polls', calls['status'])
            await pg.wait_for_timeout(300); await pg.screenshot(path=OUT+f'pay_{MODE}_3.png')
            await pg.wait_for_timeout(2500)
            print(MODE,'window hidden later:', await pg.evaluate("document.getElementById('qn-ghost-pay').hidden"))
        print(MODE,'errors', errs[:3]); await b.close()
asyncio.run(main())
