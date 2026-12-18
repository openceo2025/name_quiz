"""Run real LAN server + 2 isolated Chromium users and the file-only solo build.
Needs playwright and Chromium (CHROMIUM_PATH or Playwright's installed Chromium).
Copies only the built-in sample assets. All rankings/quiz names are disposable.
"""
import json,os,shutil,subprocess,sys,tempfile,threading
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from build_pocket import build
checks=0
def ok(value,label):
    global checks
    assert value,label
    checks+=1
def inside(p,sel,vertical=True):
    return p.locator(sel).evaluate_all("""els=>els.length>0 && els.every(e=>{const b=e.getBoundingClientRect();return b.left>=-1 && b.right<=innerWidth+1 && b.width>=36 && b.height>=36 && ("""+('b.top>=-1 && b.bottom<=innerHeight+1' if vertical else 'true')+");})")
def capture(p,errors):
    got={}
    p.on('pageerror',lambda e:errors.append(str(e)))
    def bind(ws):
        def msg(raw):
            d=json.loads(raw);got[d['t']]=d
        ws.on('framereceived',msg)
    p.on('websocket',bind)
    return got
def waitq(p,i):
    p.wait_for_function("n=>Number(document.getElementById('hud-qn').textContent)===n && document.querySelector('#overlay.hidden') && document.querySelector('.choices:not(.locked) .choice')",arg=i+1)
    p.wait_for_timeout(40)
def solved(q,pack):
    p=q['prompt'];cg=q['choiceGroup']
    if p['kind']=='text':
        def match(o):
            return any(o['img'] in urls and pack['text'][p['group']].get(item)==p['text'] for item,urls in pack['images'][cg].items())
    else:
        item=next(it for it,urls in pack['images'][p['group']].items() if p['img'] in urls)
        def match(o):return o['text']==pack['text'][cg][item]
    return [i for i,o in enumerate(q['options']) if match(o)]
def run():
    with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
        tmp=Path(d);shutil.copytree(ROOT/'public',tmp/'public')
        shutil.copytree(ROOT/'server',tmp/'server',ignore=shutil.ignore_patterns('__pycache__'))
        for name in ['サンプル_動物','サンプル_くだもの']:shutil.copytree(ROOT/'sets'/name,tmp/'sets'/name)
        phtml=tmp/'solo.html';build(phtml)
        import socket
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        proc=subprocess.Popen([sys.executable,'-u',str(tmp/'server/server.py'),'--host','127.0.0.1','--no-browser','--port',str(port)],stdout=subprocess.PIPE)
        try:
            ready=threading.Event()
            def read():
                for line in proc.stdout:
                    if b'Ctrl+C' in line:ready.set()
            threading.Thread(target=read,daemon=True).start();assert ready.wait(20)
            url='http://127.0.0.1:%s/'%port
            b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),args=['--no-sandbox','--disable-dev-shm-usage'])
            h=b.new_page(viewport={'width':1366,'height':768},reduced_motion='reduce')
            g=b.new_page(viewport={'width':390,'height':844},has_touch=True,is_mobile=True)
            errors=[];hs=capture(h,errors);gs=capture(g,errors)
            h.goto(url);h.wait_for_timeout(150);h.fill('#in-name','会場A');h.click('#btn-create')
            h.wait_for_selector('#lobby-code');code=h.locator('#lobby-code').text_content()
            g.goto(url+'?room='+code);g.wait_for_timeout(150);g.fill('#in-name','テストB');g.tap('#btn-join')
            g.wait_for_selector('.guest #scr-lobby:not(.hidden)')
            ok(g.input_value('#in-code')==code,'guest received room')
            pack=next(p for p in h.request.get(url+'api/sets').json()['sets'] if p['id']==hs['room']['setId'])
            h.click('#btn-start'); kinds=set()
            for i in range(10):
                waitq(h,i);waitq(g,i)
                q=hs['q'];kinds.add(q['prompt']['kind'])
                ok(inside(g,'.choice'),'all mobile buzzers visible Q'+str(i+1))
                ok(inside(h,'.choice'),'desktop buzzers visible Q'+str(i+1))
                ids=solved(q,pack);right=ids[0];wrong=next(j for j in range(len(q['options'])) if j not in ids)
                if i==0:
                    ok(not g.locator('.review-open:visible').count(),'future answers unavailable')
                    g.locator('.choice').nth(wrong).dispatch_event('pointerdown',dict(pointerType='touch',pointerId=71,isPrimary=True,button=0,clientX=0,clientY=0))
                    g.locator('.choice').nth(wrong).dispatch_event('pointercancel',dict(pointerId=71,pointerType='touch'))
                    ok(not g.locator('.choices.locked').count(),'cancel does not answer')
                h.keyboard.press(str(right+1))
                if i!=1:g.locator('.choice').nth(wrong if i%3==0 else right).tap()
                g.wait_for_selector('.receipt.hit,.receipt.miss',timeout=14000)
                h.wait_for_selector('#btn-next:visible',timeout=14000);g.wait_for_selector('#side-foot:not(.hidden)')
                if i==1:ok('無回答' in g.locator('#receipt').text_content(),'timeout explicit')
                if i==0:
                    ok('お手つき' in g.locator('#receipt').text_content(),'touch wrong result receipt')
                    g.tap('#toggle-standings');ok(g.locator('#side-players').is_visible(),'mobile score drawer')
                    g.tap('#toggle-standings')
                ok('+' in h.locator('#receipt').text_content(),'correct earned points')
                h.click('#btn-next')
            ok(kinds=={'text','image'},'both directions')
            g.wait_for_selector('#scr-final:not(.hidden) .review-open:visible')
            ok(len(gs['review']['cards'])==10,'complete private scorecard')
            cg=gs['review']['cards'];ch=hs['review']['cards']
            ok(all(c['pts']>0 for c in ch) and sum(c['pts']>0 for c in cg)==5,'distinct own sheets')
            # Reconnect through the original real frontend; do not restart/re-score.
            g.reload();g.wait_for_selector('#scr-final:not(.hidden) .review-open:visible')
            g.click('#scr-final .review-open');g.wait_for_selector('.score-sheet li')
            ok(len(g.locator('.score-sheet li').all())==10,'10 results after reload')
            g.click('.retry-start')
            for batch,wrong_first in [(5,True),(1,False)]:
                for j in range(batch):
                    miss=[(i,c) for i,c in enumerate(cg) if not c['pts']]
                    row=miss[j if batch==5 else 0][1];target=row['correct'][0] if not (wrong_first and j==0) else next(o['id'] for o in row['options'] if o['id'] not in row['correct'])
                    g.locator('.retry-opt[data-opt="'+target+'"]').tap()
                    ok(g.locator('.retry-opt.yes').count()==len(row['correct']),'answers revealed incl equivalents')
                    g.click('.retry-next')
                if wrong_first:g.get_by_role('button',name='残り1問をもう一度').click()
            ok('完了' in g.locator('#review-heading').text_content(),'mastered missed questions')
            # Keep personal practice open when the host advances the group.
            h.wait_for_selector('#btn-final-next:visible');h.click('#btn-final-next')
            g.wait_for_selector('#final-ranking:visible');h.wait_for_selector('#btn-final-next:visible');h.click('#btn-final-next')
            g.wait_for_selector('#scr-lobby:visible');ok(g.locator('#replay').is_visible(),'notebook survives host advancing');g.keyboard.press('Escape');g.click('#scr-lobby .review-open');ok('スコアシート' in g.locator('#review-heading').text_content(),'review from lobby')
            g.keyboard.press('Escape');g.click('#btn-leave');g.wait_for_selector('#scr-top:visible')
            ok(not g.locator('.review-open:visible').count(),'leave clears notebook')
            saved=json.loads((tmp/'data/leaderboard.json').read_text());lb=saved[pack['id']]['multi']
            ok(len(lb)==2 and lb[0]['correct']==10 and lb[1]['correct']==5,'original rankings untouched by retries')
            # Standalone actual file URL: allow local document only; no HTTP or sockets.
            for width,height in [(320,640),(390,844),(568,320),(1366,768)]:
                p=b.new_page(viewport={'width':width,'height':height},has_touch=True,reduced_motion='reduce')
                errs=[];p.on('pageerror',lambda e:errors.append(str(e)))
                p.on('request',lambda r:errs.append(r.url) if r.url.startswith(('http:','https:')) else None)
                p.on('websocket',lambda _:errs.append('WS'))
                p.context.set_offline(True);p.goto(phtml.as_uri());p.tap('#btn-solo')
                p.wait_for_selector('#btn-start');p.tap('#btn-start')
                for i in range(10 if width==390 else 1):
                    waitq(p,i);ok(inside(p,'.choice'),'offline all pads visible '+str(width))
                    p.locator('.choice').first.tap();p.wait_for_selector('#btn-next');p.tap('#btn-next')
                if width==390:
                    p.wait_for_selector('#scr-final:visible .review-open:visible');p.click('#scr-final .review-open')
                    ok(p.locator('.score-sheet li').count()==10,'offline whole round')
                    p.click('.retry-start');p.keyboard.press('1');ok(p.locator('.retry-opt.yes').count()>=1,'offline retry via keyboard')
                ok(not errs,'no network in pocket sample');p.close()
            ok(not errors,'no browser exceptions: '+str(errors))
            b.close()
        finally:
            proc.terminate();proc.wait(timeout=10)
if __name__=='__main__':run();print(f'{checks} checks passed')
