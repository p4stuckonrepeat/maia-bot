"""Run from the repo with Python Playwright and its installed Chromium."""
import os
import chess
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
    if(url.endsWith('/premoves')){
      calls.push({type:'plan',body,hasKey:opts.headers['X-Move-Key']==='test-key-only'});
      if(window.slow)await new Promise(r=>setTimeout(r,600));
      if(window.offline)throw Error('offline');
      return new Response(JSON.stringify({player:'caruana',plan_version:2,fen:body.fen,lines:window.empty?[]:window.endLines||[
        {trigger:'a1a8',move:'e2e8',reason:'mate'},{trigger:'c7c5',move:'g1f3',reason:'book'},{trigger:'e7e5',move:'f1c4',reason:'book'}
      ]}),{status:200});
    }
    calls.push({type:'move',body,hasKey:opts.headers['X-Move-Key']==='test-key-only'});
    if(window.slowMove)await new Promise(r=>setTimeout(r,1100));
    if(window.rejectOnce){window.rejectOnce=false;return new Response('{}',{status:429,headers:{'Retry-After':'1'}})}
    if(reject)return new Response('{}',{status:429});
    const uci=body.fen.includes('4p3/4P3')||body.fen.includes(' w KQkq - 0 2')?'g1f3':'e2e4';
    const player=body.personality==='tal'?'tal':'caruana';
    const meta=body.strength_mode==='custom'?
      {backend_selector:'chessds-dsc-v1',effective_target:body.target_elo}:
      {backend_selector:'player-onnx-v1',player,backend_model:player+'/net.onnx',book_count:42};
    return new Response(JSON.stringify({...meta,personality:body.personality,style_version:'tuned-v1',uci}),{status:200});
 };
 ''')
 # Only the new sanitized script is executed. Expose its local shadow DOM for assertions.
 page.add_init_script("const shadow=Element.prototype.attachShadow;Element.prototype.attachShadow=function(o){return shadow.call(this,{...o,mode:'open'})};")
 page.set_default_timeout(4500)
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
 dock.locator('.caption').filter(has_text='Saved · play').wait_for()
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
 before="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
 e5="rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
 preview=page.locator('svg.bot-overlay line[stroke-dasharray]')
 def caption(text):
  dock.locator('.caption').filter(has_text=text).wait_for(timeout=3000)
 set_fen(before)
 caption('If c7c5')
 assert preview.count()==1
 assert 'Book' in dock.locator('.caption').inner_text()
 assert page.evaluate("calls.at(-1).type==='plan' && calls.at(-1).hasKey")
 wait_button('Next prepared line').click()
 caption('If e7e5')
 assert dock.locator('.move').inner_text()=='f1 → c4'
 wait_button('Next prepared line').click()
 caption('If c7c5')
 count=page.evaluate("calls.filter(c=>c.type==='move').length")
 set_fen(e5)
 caption('Prepared · e7e5')
 assert dock.locator('.move').inner_text()=='f1 → c4'
 assert page.evaluate("calls.filter(c=>c.type==='move').length")==count
 # Prepare during our own turn. An opponent response may be rendered in
 # the same frame as the human move, with no intermediate board event.
 set_fen(FEN)
 caption('Book + net')
 page.wait_for_function("calls.at(-1).type==='plan' && calls.at(-1).body.fen.includes(' b KQkq - 0 1')")
 assert page.evaluate('calls.at(-1).body.history.moves')==['e2e4']
 count=page.evaluate("calls.filter(c=>c.type==='move').length")
 set_fen(e5)
 caption('Prepared · e7e5')
 assert page.evaluate("calls.filter(c=>c.type==='move').length")==count
 set_fen(FEN)
 caption('Book + net')
 count=page.evaluate("calls.filter(c=>c.type==='plan').length")
 set_fen(before.replace(' - 0 1',' e3 0 1'))
 caption('If c7c5')
 assert page.evaluate("calls.filter(c=>c.type==='plan').length")==count
 set_fen(e5.replace('0 2','0 8'))
 caption('Book + net')
 set_fen(before)
 caption('If c7c5')
 dock.locator('.move').click()
 caption('Saved if c7c5')
 set_fen(e5)
 caption('Book + net')
 assert dock.locator('.move').inner_text()=='g1 → f3'
 page.evaluate("window.slow=true")
 set_fen(before)
 dock.locator('.move').filter(has_text='Preparing').wait_for(timeout=3000)
 set_fen(e5)
 caption('Book + net')
 page.wait_for_timeout(750)
 assert preview.count()==0 and dock.locator('.move').inner_text()=='g1 → f3'
 # A valid conditional line can beat a slower normal lookup, but never override it later.
 page.evaluate("window.slowMove=true")
 set_fen(before)
 dock.locator('.move').filter(has_text='Preparing').wait_for()
 set_fen(e5)
 caption('Prepared · e7e5')
 page.wait_for_timeout(1150)
 assert dock.locator('.move').inner_text()=='f1 → c4'
 # Empty forecasts and errors must never trigger a client-side replacement.
 page.evaluate("window.slow=false;window.slowMove=false;window.empty=true")
 set_fen(before)
 caption('No clear premove')
 assert preview.count()==0 and page.locator('svg.bot-overlay line').count()==0
 page.evaluate("window.empty=false;window.offline=true")
 set_fen(before.replace('0 1','0 4'))
 caption('Preview unavailable')
 assert preview.count()==0
 page.evaluate("""window.offline=false;window.endLines=[
    {trigger:'a6a5',move:'c7c8q',reason:'promotion'},
    {trigger:'a6a7',move:'c7c8r',reason:'promotion'}]""")
 set_fen("8/2P5/k1K5/8/8/8/8/8 b - - 0 52")
 caption('If a6a5 · Promotion')
 assert dock.locator('.move').inner_text()=='c7 → c8=Q'
 count=page.evaluate("calls.filter(c=>c.type==='move').length")
 set_fen("8/k1P5/2K5/8/8/8/8/8 w - - 1 53")
 caption('Prepared · a6a7')
 assert dock.locator('.move').inner_text()=='c7 → c8=R'
 assert page.evaluate("calls.filter(c=>c.type==='move').length")==count
 # A pinned line can continue after a promotion, including a skipped
 # animation frame. A stale sibling or an illegal continuation cannot win.
 page.evaluate("""window.endLines=[{trigger:'a6a5',move:'c7c8q',reason:'promotion',next:[
   {trigger:'a5b4',move:'c8h3',reason:'conversion',next:[
    {trigger:'b4a5',move:'h3a3',reason:'mate'},
    {trigger:'b4a4',move:'h3h8',reason:'bogus'}]}]}]""")
 chain=chess.Board("8/2P5/k1K5/8/8/8/8/8 b - - 0 52")
 set_fen(chain.fen())
 caption('If a6a5 · Promotion · ×3')
 assert page.evaluate("calls.at(-1).body.plan_depth")==3
 tooltip=dock.locator('.output').get_attribute('title')
 assert 'b4a5 → h3a3' in tooltip and 'b4a4' not in tooltip
 dock.locator('.move').click()
 caption('Saved if a6a5')
 count=page.evaluate("calls.length")
 chain.push_uci('a6a5')
 set_fen(chain.fen())
 caption('Saved · play')
 chain.push_uci('c7c8q')
 set_fen(chain.fen())
 caption('If a5b4 · Winning endgame · ×2')
 chain.push_uci('a5b4')
 set_fen(chain.fen())
 caption('Prepared · a5b4')
 assert dock.locator('.move').inner_text()=='c8 → h3'
 chain.push_uci('c8h3')
 chain.push_uci('b4a5')
 set_fen(chain.fen())
 caption('Prepared · b4a5')
 assert dock.locator('.move').inner_text()=='h3 → a3'
 assert page.evaluate("calls.length")==count
 page.evaluate("""window.endLines=null;const clock=document.createElement('div');
 clock.className='clock-bottom clock-white';clock.textContent='0:09.2';document.body.append(clock)""")
 set_fen(before)
 caption('If c7c5')
 assert page.evaluate("calls.at(-1).body.plan_depth")==3
 page.evaluate("document.querySelector('.clock-bottom').textContent='0:11.0'")
 set_fen(before.replace('0 1','0 3'))
 caption('If c7c5')
 page.wait_for_function("calls.at(-1).body.plan_depth===2")
 wait_button('Settings').click()
 wait_button('Off').click()
 count=page.evaluate("calls.length")
 set_fen(before)
 dock.locator('.move').filter(has_text='Waiting').wait_for(timeout=3000)
 assert preview.count()==0 and page.evaluate("calls.length")==count
 set_fen(FEN)
 dock.locator('.caption').filter(has_text='Book + net').wait_for(timeout=3000)
 assert dock.locator('select').count()==0 and wait_button('Hikaru').count()==0
 for request in page.evaluate("calls.filter(c=>c.type==='move').map(c=>c.body)"):
  assert 'strength_mode' not in request and request['instant_book']
  assert request['target_elo']=={'tal':2720,'hiraku':3200}[request['personality']]
 wait_button('Close').click()
 # Caruana retries one transient 429 without duplicating requests on polling ticks.
 page.evaluate("window.rejectOnce=true")
 count=page.evaluate("calls.filter(c=>c.type==='move').length")
 set_fen(e5)
 caption('Player busy')
 page.wait_for_timeout(350)
 assert page.evaluate("calls.filter(c=>c.type==='move').length")==count+1
 caption('Book + net')
 assert page.evaluate("calls.filter(c=>c.type==='move').length")==count+2
 # A changed board cancels the scheduled retry.
 page.evaluate("window.rejectOnce=true")
 set_fen(FEN)
 caption('Player busy')
 set_fen(before)
 dock.locator('.move').filter(has_text='Waiting').wait_for()
 count=page.evaluate("calls.length")
 page.wait_for_timeout(1150)
 assert page.evaluate("calls.length")==count
 set_fen(FEN)
 caption('Book + net')
 # Reproduce a full observed trail, then a takeback, a branch and a reset.
 board=chess.Board()
 for san in 'e4 e5 Nf3 Nc6 Bc4 Bc5 O-O Nf6 d3 d6'.split():
  board.push_san(san)
  set_fen(board.fen())
  if board.turn:
   page.wait_for_function("fen=>calls.at(-1).body.fen===fen",arg=board.fen())
  else:
   dock.locator('.move').filter(has_text='Waiting').wait_for()
 assert page.evaluate('calls.at(-1).body.history')==dict(root_fen=FEN,moves=[m.uci() for m in board.move_stack])
 board.pop()
 set_fen(board.fen())
 dock.locator('.move').filter(has_text='Waiting').wait_for()
 board.push_san('O-O')
 set_fen(board.fen())
 page.wait_for_function("fen=>calls.at(-1).body.fen===fen",arg=board.fen())
 assert page.evaluate('calls.at(-1).body.history.moves')==['e8g8']
 set_fen(FEN)
 page.wait_for_function("fen=>calls.at(-1).body.fen===fen",arg=FEN)
 assert page.evaluate('!calls.at(-1).body.history')
 total=page.evaluate("calls.filter(x=>x.type==='move').length")
 page.evaluate("history.pushState({},'','/play/online')")
 dock.wait_for(state='hidden')
 assert page.evaluate("calls.filter(x=>x.type==='move').length")==total
 page.goto('https://www.chess.com/play/online')
 page.add_script_tag(path=str(JS))
 assert page.locator('#hk-panel').count()==0 and page.evaluate('calls.length')==0
 assert not failures,failures
 print('Tal and Caruana only: API, private key, both profiles, conditional premoves, retained saved move, bounded Bullet retry, live-route guard PASS')
 b.close()
