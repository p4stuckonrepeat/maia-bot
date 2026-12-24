"""Run from the repo with Python Playwright and its installed Chromium."""
import os
from playwright.sync_api import sync_playwright
from pathlib import Path
JS=Path(__file__).resolve().parents[1] / 'hiraku.user.js'
FEN='rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE'),headless=True,args=['--no-sandbox','--no-zygote','--single-process','--disable-dev-shm-usage'])
 page=b.new_page(viewport={'width':1024,'height':768})
 failures=[]
 page.on('pageerror',lambda e: failures.append(str(e)))
 page.route('https://www.chess.com/**',lambda route:route.fulfill(status=200,content_type='text/html',body=f'<wc-chess-board orientation="white" fen="{FEN}" style="display:block;width:500px;height:500px"></wc-chess-board>'))
 page.add_init_script('''
 localStorage.setItem('hk_strength','1600');
 window.calls=[];window.reject=false;
 window.GM_getValue=()=> 'test-key-only';window.GM_setValue=()=>{};window.GM_deleteValue=()=>{};
 window.fetch=async (url, opts)=>{
    if(url.endsWith('/health')){calls.push({type:'health'}); return new Response('{"ok":true}',{status:200})}
    const body=JSON.parse(opts.body);
    calls.push({type:'move',body,hasKey:opts.headers['X-Move-Key']==='test-key-only'});
    if(reject)return new Response('{}',{status:429});
    const uci=body.fen.includes(' w KQkq - 0 2')?'g1f3':'e2e4';
    const player=body.personality==='tal'?'tal':'caruana';
    const meta=body.strength_mode==='custom'?
      {backend_selector:'chessds-dsc-v1',effective_target:body.target_elo}:
      {backend_selector:'player-onnx-v1',player,backend_model:player+'/net.onnx',book_count:42};
    return new Response(JSON.stringify({...meta,personality:body.personality,style_version:'tuned-v1',uci}),{status:200});
 };
 ''')
 # Only the new sanitized script is executed. Expose its local shadow DOM for assertions.
 page.add_init_script("const shadow=Element.prototype.attachShadow;Element.prototype.attachShadow=function(o){return shadow.call(this,{...o,mode:'open'})};")
 page.goto('https://www.chess.com/play/computer')
 page.add_script_tag(path=str(JS))
 dock=page.locator('#hk-panel')
 def wait_button(name): return dock.get_by_role('button',name=name,exact=True)
 dock.locator('.move').filter(has_text='e2 → e4').wait_for()
 first=page.evaluate("calls.filter(c=>c.type==='move')")
 assert len(first)==1 and first[0]['hasKey'] and first[0]['body']['pipeline_version']=='multipv_reweight'
 assert 'session_id' not in first[0]['body']
 assert first[0]['body']['instant_book'] and first[0]['body']['time_control']=='rapid'
 wait_button('Settings').click()
 wait_button('Bullet').click()
 wait_button('Close').click()
 page.wait_for_function("calls.filter(x=>x.type==='move'&&x.body.personality==='hiraku').length===1")
 wait_button('Tal').click()
 page.wait_for_function("calls.filter(x=>x.type==='move'&&x.body.personality==='tal').length===2")
 page.evaluate("""() => document.querySelector('wc-chess-board').setAttribute('fen','rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1')""")
 dock.locator('.move').filter(has_text='Waiting').wait_for()
 assert page.evaluate("calls.filter(x=>x.type==='move')").__len__()==3
 wait_button('Settings').click()
 dock.get_by_label('Saved move').fill('g1f3')
 wait_button('Save').click()
 dock.locator('.move').filter(has_text='g1 → f3').wait_for()
 page.evaluate("""() => document.querySelector('wc-chess-board').setAttribute('fen','rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2')""")
 dock.locator('.caption').filter(has_text='Saved · play manually').wait_for()
 assert page.evaluate("calls.filter(x=>x.type==='move').length")==3
 wait_button('Settings').click()
 page.evaluate("reject=true")
 wait_button('Clear').click()
 wait_button('Close').click()
 dock.locator('.move').filter(has_text='Server busy').wait_for()
 page.wait_for_timeout(350)
 assert page.evaluate("calls.filter(x=>x.type==='move').length")==4
 wait_button('Caruana').click()
 page.evaluate("reject=false")
 def set_fen(fen):
  page.evaluate("(fen)=>document.querySelector('wc-chess-board').setAttribute('fen',fen)",fen)
 set_fen("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
 dock.locator('.caption').filter(has_text='Local · tap to save').wait_for(timeout=3000)
 page.locator('svg.bot-overlay line[stroke-dasharray]').wait_for(state='attached',timeout=3000)
 page.evaluate("reject=true")
 set_fen("rnbqkbnr/ppppppp1/8/7p/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
 page.wait_for_function("document.querySelector('#hk-panel').shadowRoot.querySelector('.output').title.includes('Server busy')")
 preview=page.locator('svg.bot-overlay line[stroke-dasharray]')
 red=page.locator('svg.bot-overlay line[stroke="#ff4242"]:not([stroke-dasharray])')
 assert preview.count()==1 and red.count()==0
 before="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
 set_fen(before)
 dock.locator('.output[title="Confirm and save this premove"]').wait_for(timeout=3000)
 panel=dock.locator('.output')
 panel.click()
 red.wait_for(state='attached',timeout=3000)
 assert preview.count()==0
 panel.click()
 preview.wait_for(state='attached',timeout=3000)
 panel.click()
 red.wait_for(state='attached',timeout=3000)
 saved=dock.locator('.move').inner_text()
 count=page.evaluate("calls.length")
 set_fen("rnbqkbnr/ppppppp1/8/7p/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
 dock.locator('.caption').filter(has_text='Saved · play manually').wait_for(timeout=3000)
 assert red.count()==1 and dock.locator('.move').inner_text()==saved and page.evaluate("calls.length")==count
 set_fen(before)
 preview.wait_for(state='attached',timeout=3000)
 # e5 is impossible after ...e5. Never promote a fallback to saved.
 wait_button('Settings').click()
 dock.get_by_label('Saved move').fill('e4e5')
 wait_button('Save').click()
 red.wait_for(state='attached',timeout=3000)
 set_fen("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
 preview.wait_for(state='attached',timeout=3000)
 assert red.count()==0 and dock.locator('.move').inner_text()!='e4 → e5'
 assert page.evaluate("calls.filter(x=>x.type==='move').at(-1).body.time_control")== 'bullet'
 page.evaluate("reject=false")
 wait_button('Settings').click()
 wait_button('Off').click()
 set_fen(before)
 dock.locator('.move').filter(has_text='Waiting').wait_for(timeout=3000)
 assert preview.count()==0
 set_fen(FEN)
 dock.locator('.caption').filter(has_text='Book + net').wait_for(timeout=3000)
 assert dock.locator('select').count()==0 and wait_button('Hikaru').count()==0
 for request in page.evaluate("calls.filter(c=>c.type==='move').map(c=>c.body)"):
  assert 'strength_mode' not in request and request['instant_book']
  assert request['target_elo']=={'tal':2720,'hiraku':3200}[request['personality']]
 wait_button('Close').click()
 total=page.evaluate("calls.filter(x=>x.type==='move').length")
 page.evaluate("history.pushState({},'','/play/online')")
 dock.wait_for(state='hidden')
 assert page.evaluate("calls.filter(x=>x.type==='move').length")==total
 page.goto('https://www.chess.com/play/online')
 page.add_script_tag(path=str(JS))
 assert page.locator('#hk-panel').count()==0 and page.evaluate('calls.length')==0
 assert not failures,failures
 print('Tal and Caruana only: API, private key, both profiles, reply-independent premoves, retained saved move, no busy retry, live-route guard PASS')
 b.close()
