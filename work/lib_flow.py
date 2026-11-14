import asyncio, json, sys, time
from playwright.async_api import async_playwright
MODE='pay'; ITEM=sys.argv[1]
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
        await ctx.add_init_script("addEventListener('qn:ghost-ended',e=>{window.__ended=e.detail})"); pg = await ctx.new_page(); errs=[]; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.goto('http://127.0.0.1:8090/ru.html?admin=testkey-ghost-1', wait_until='domcontentloaded')
        await pg.wait_for_selector('#qn-ghost-ctl', state='attached', timeout=60000); await pg.wait_for_timeout(1500)
        await pg.evaluate("QNGhost.start(%s)" % ('{item:"'+ITEM+'"}' if ITEM!='auto' else ''))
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
            shot=False
            print(MODE,'after paid:', await st(), 'status polls', calls['status'])
            log=[]; last=None; t1=time.time()
            while True:
                s2=await st()
                if not s2: break
                key=(s2['itemStep'], s2['tailTime']//10 if s2['tailTime'] is not None else None)
                if key!=last: log.append((round(time.time()-t1,1), s2['itemStep'], s2['tailTime'], s2['itemTime'], round(s2['t'],2))); last=key
                if s2['itemStep']==1 and not shot and (s2['itemTime'] or 0)>2: await pg.screenshot(path=OUT+'lib_item.png'); shot=True
                await pg.wait_for_timeout(250)
                if time.time()-t1>250: print('TIMEOUT state', s2); break
            print('steps (sec, step, tailTime, itemTime, t):', log)
            print('ended', await pg.evaluate('window.__ended||null'), 'total after paid', round(time.time()-t1,1), 'rotation', await pg.evaluate("localStorage.getItem('qn-ghost-lib')"))
        print(MODE,'errors', errs[:3]); await b.close()
asyncio.run(main())
