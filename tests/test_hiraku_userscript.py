"""Run from the repo with Python Playwright and its installed Chromium."""
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from profiles.practice_http import PremoveRequest
from profiles.server_plans import manual_plan, endgame_queue
from fastapi import HTTPException
import chess
from playwright.sync_api import sync_playwright
from pathlib import Path
JS=Path(__file__).resolve().parents[1] / 'hiraku.user.js'
FEN='rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE'),headless=True,args=['--no-sandbox','--no-zygote','--single-process','--disable-dev-shm-usage'])
 page=b.new_page(viewport={'width':1024,'height':768})
 failures=[]
 def server(body,line):
  req=PremoveRequest(**body)
  assert req.plan_version==5
  pos=chess.Board(req.fen)
  if req.plan_mode=='auto':
   if req.fen.startswith(('2k5/p1n5/', '8/1R1b3r/1p4P1/')):
    return endgame_queue({},req,pos,float('inf'))
   if pos.occupied.bit_count()<=4:
    queues={'a2':'a2a4 a4a5 a5a6 a6a7 a7a8q','a5':'a5a6 a6a7 a7a8q',
            'a1':'h1a1 a1a7 a7c7','h1':'h1h7 h7d7'}
    for sq,moves in queues.items():
     if pos.piece_at(chess.parse_square(sq)):
      req.plan_mode='queue'
      req.plan_moves=moves.split()
      break
   if req.plan_mode=='auto':
    if not line:return []
    return [dict(kind='white',positions=[req.fen],trigger=line['trigger'],move=line['reply']),
            dict(kind='play',positions=[line['fen']],move=line['reply'])]
  try:return manual_plan(req,pos)
  except HTTPException as e:return e.detail
 page.expose_function('mockServer',server)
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
      window.prep=body;
      window.planCalls=(window.planCalls||0)+1;
      if(window.holdPlan){
        window.holdPlan=false;
        await new Promise(resolve=>window.releasePlan=resolve);
      }
      if(window.planFailure){
        const {status,detail}=window.planFailure;
        window.planFailure=null;
        return Response.json({detail},{status});
      }
      if(window.emptyOnce){
        window.emptyOnce=false;
        return Response.json({player:'tal',fen:body.fen,plan_version:5,frames:[]});
      }
      if(window.delay)await new Promise(r=>setTimeout(r,500));
      const frames=await mockServer(body,window.line||null);
      if(typeof frames==='string')return Response.json({detail:frames},{status:422});
      return Response.json({player:body.personality==='tal'?'tal':'hikaru',plan_version:5,fen:body.fen,frames});
    }
    calls.push({type:'move',body,hasKey:opts.headers['X-Move-Key']==='test-key-only'});
    if(window.moveFailure){
      const code=window.moveFailure;
      window.moveFailure=null;
      if(code==='network')throw new TypeError('connection lost');
      return Response.json({detail:'test failure'},{status:code});
    }
    if(window.slowMove)await new Promise(r=>setTimeout(r,1100));
    if(window.rejectOnce){window.rejectOnce=false;return new Response('{}',{status:429,headers:{'Retry-After':'1'}})}
    if(reject)return new Response('{}',{status:429});
    const ahead=body.plan_ahead&&body.fen===window.earlyFen?window.early:null;
    const uci=ahead?(ahead.testMove||'a4a5'):body.fen.startsWith('8/6k1/8/P7/')?'e1d2':body.fen.includes('/3pP3/5N2/')?'c2c3':body.fen.endsWith(' w KQkq - 0 3')?'d2d4':body.fen.includes('4p3/4P3')||body.fen.includes(' w KQkq - 0 2')?'g1f3':'e2e4';
    const player=body.personality==='tal'?'tal':'hikaru';
    const meta=body.strength_mode==='custom'?
      {backend_selector:'chessds-dsc-v1',effective_target:body.target_elo}:
      {backend_selector:'alter-ego-v1',player,backend_model:'toby-2.1',book_count:42};
    const history_reset=!!window.resetHistory;window.resetHistory=false;
    return new Response(JSON.stringify({...meta,ahead,history_reset,personality:body.personality,style_version:'tuned-v1',uci}),{status:200});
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
 assert 'opponent_clock_ms' not in first[0]['body']
 assert first[0]['body']['instant_book'] and first[0]['body']['time_control']=='rapid'
 wait_button('Settings').click()
 # A display or preview preference must never reroll a live decision.
 for name in ('Off','On','Bottom','Top'):
  wait_button(name).click()
 assert page.evaluate("calls.filter(c=>c.type==='move').length")==1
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
 red=page.locator('svg.bot-overlay line[stroke="#ff4242"]:not([stroke-dasharray])')
 white=page.locator('svg.bot-overlay line[stroke="#ffffff"][stroke-dasharray]')
 red.wait_for(state='attached')
 assert white.count()==0
 page.evaluate("""() => document.querySelector('wc-chess-board').setAttribute('fen','rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2')""")
 dock.locator('.caption').filter(has_text='Saved · play').wait_for()
 assert page.evaluate("calls.filter(x=>x.type==='move').length")==3
 wait_button('Settings').click()
 page.evaluate("reject=true")
 wait_button('Clear').click()
 wait_button('Close').click()
 dock.locator('.move').filter(has_text='Server busy').wait_for()
 page.wait_for_timeout(350)
 assert page.evaluate("calls.filter(x=>x.type==='move').length")==5
 wait_button('Hikaru').click()
 page.evaluate("reject=false")
 def set_fen(fen):
  page.evaluate("(fen)=>document.querySelector('wc-chess-board').setAttribute('fen',fen)",fen)
 before="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
 e5="rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
 preview=page.locator('svg.bot-overlay line[stroke-dasharray]')
 def caption(text):
  dock.locator('.caption').filter(has_text=text).wait_for(timeout=3000)
 set_fen(before)
 dock.locator('.move').filter(has_text='Waiting').wait_for()
 assert preview.count()==0
 set_fen(FEN)
 caption('Gaby')
 assert wait_button('Hikaru').count()==1
 # Hikaru retries one transient 429 without duplicating requests on polling ticks.
 page.evaluate("window.rejectOnce=true")
 count=page.evaluate("calls.filter(c=>c.type==='move').length")
 set_fen(e5)
 caption('Player busy')
 page.wait_for_timeout(350)
 assert page.evaluate("calls.filter(c=>c.type==='move').length")==count+1
 caption('Gaby')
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
 caption('Gaby')
 # History errors do not silently drop observations or reroll a decision.
 page.evaluate("window.planFailure={status:422,detail:'Invalid position history'}")
 start_plans=page.evaluate('planCalls')
 set_fen(before)
 dock.locator('.move').filter(has_text='Check history').wait_for()
 assert page.evaluate('planCalls')==start_plans+1
 assert page.evaluate('prep.observed_positions')==[FEN]
 assert 'Server unavailable' not in dock.locator('.caption').inner_text()
 page.evaluate("window.resetHistory=true")
 set_fen(e5)
 caption('Gaby')
 assert page.evaluate('calls.at(-1).body.observed_positions')==[FEN,before]
 next_pos=chess.Board(e5)
 next_pos.push_san("Nf3")
 set_fen(next_pos.fen())
 page.wait_for_function('fen=>prep.fen===fen',arg=next_pos.fen())
 assert page.evaluate('prep.observed_positions')==[FEN,before,e5]
 set_fen(FEN)
 caption('Gaby')
 for code in (503,'network'):
  count=page.evaluate("calls.filter(x=>x.type==='move').length")
  page.evaluate('code=>window.moveFailure=code',code)
  set_fen(e5)
  page.wait_for_function("n=>calls.filter(x=>x.type==='move').length===n+2",arg=count)
  caption('Gaby')
  assert page.evaluate('calls.at(-1).body.observed_positions')==[FEN]
  set_fen(FEN)
  caption('Gaby')
 for status,detail,label in [(422,'Invalid board position','Check board'),(401,'Invalid key','Check key'),(422,'Game over','Game over')]:
  page.evaluate('o=>window.planFailure=o',dict(status=status,detail=detail))
  count=page.evaluate('planCalls')
  set_fen(before)
  dock.locator('.move').filter(has_text=label).wait_for()
  page.wait_for_timeout(350)
  assert page.evaluate('planCalls')==count+1
  set_fen(FEN)
  caption('Gaby')
 # Reproduce a full observed trail, then a takeback, a branch and a reset.
 page.evaluate('window.prep=null')
 board=chess.Board()
 prior=[]
 for san in 'e4 e5 Nf3 Nc6 Bc4 Bc5 O-O Nf6 d3 d6'.split():
  prior.append(board.fen())
  board.push_san(san)
  set_fen(board.fen())
  if board.turn:
   page.wait_for_function("fen=>calls.at(-1).body.fen===fen",arg=board.fen())
  else:
   page.wait_for_function('fen=>window.prep?.fen===fen',arg=board.fen())
 assert page.evaluate('calls.at(-1).body.observed_positions')==prior
 board.pop()
 page.evaluate('window.prep=null')
 set_fen(board.fen())
 page.wait_for_function('fen=>window.prep?.fen===fen',arg=board.fen())
 board.push_san('O-O')
 set_fen(board.fen())
 page.wait_for_function("fen=>calls.at(-1).body.fen===fen",arg=board.fen())
 assert page.evaluate('calls.at(-1).body.observed_positions')==[prior[-1]]
 set_fen(FEN)
 page.wait_for_function("fen=>calls.at(-1).body.fen===fen",arg=FEN)
 assert page.evaluate('!calls.at(-1).body.history && !calls.at(-1).body.observed_positions.length')
 # An exact saved line advances only after the user and computer both follow it.
 wait_button('Settings').click()
 dock.get_by_label('Saved move').fill('e2e4 c7c5 g1f3 d7d6 d2d4')
 wait_button('Save').click()
 caption('Saved · play')
 ordinary=page.locator('svg.bot-overlay line[stroke="#87e4d2"]')
 ordinary.wait_for(state='attached')
 assert red.count()==0
 white.wait_for(state='attached')
 assert page.locator('svg.bot-overlay line').count()==2
 assert float(ordinary.get_attribute('y1')) > float(ordinary.get_attribute('y2'))
 assert ordinary.get_attribute('x1')==ordinary.get_attribute('x2')
 count=page.evaluate('calls.length')
 board=chess.Board()
 for san,expected in [('e4','Saved if c7c5'),('c5','Saved · play'),('Nf3','Saved if d7d6')]:
  board.push_san(san)
  set_fen(board.fen())
  caption(expected)
  assert white.count()==1 and red.count()==0
 assert page.evaluate('calls.length')==count
 board.push_san('Nc6')
 set_fen(board.fen())
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=board.fen())
 set_fen(FEN)
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=FEN)
 # An automatic preview must yield to the real decision even on an exact hit.
 board=chess.Board()
 for san in 'e4 c5 Nf3 d6'.split(): board.push_san(san)
 base=board.fen()
 board.push_san('d4')
 trigger=board.fen()
 board.push_san('cxd4')
 after=board.fen()
 page.evaluate("""fen=>{
    window.line={trigger:'c5d4',fen,reply:'f3d4'};
    const el=document.createElement('span');el.dataset.clockColor='white';el.textContent='0:04.5';
    const black=document.createElement('span');black.dataset.clockColor='black';black.textContent='0:11.2';
    document.body.append(el,black);
 }""",after)
 set_fen(base)
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=base)
 caption('Gaby')
 set_fen(trigger)
 caption('Only if c5d4')
 assert white.count()==1 and red.count()==0 and page.evaluate('prep.plan_version')==5
 assert white.get_attribute('data-move')=='f3d4'

 assert preview.count()==1 and page.evaluate('prep.clock_ms')==4500
 assert page.evaluate('prep.opponent_clock_ms')==11200
 assert page.evaluate('calls.at(-1).body.opponent_clock_ms')==11200
 count=page.evaluate('calls.length')
 set_fen(after)
 caption('Gaby')
 assert red.count()==0 and ordinary.count()==1
 assert preview.count()==0 and page.evaluate('calls.length')==count+1
 assert ordinary.get_attribute('data-move')=='c2c3'
 # A different move must use the live policy, even when Nxd4 looks possible.
 set_fen(base)
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=base)
 caption('Gaby')
 set_fen(trigger)
 caption('Only if c5d4')
 board.pop()
 board.push_san('Nf6')
 set_fen(board.fen())
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=board.fen())
 assert preview.count()==0
 # Late speculative responses must never overwrite a new turn.
 page.evaluate('window.delay=true;window.prep=null')
 set_fen(base)
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=base)
 caption('Gaby')
 set_fen(trigger)
 page.wait_for_function('!!window.prep')
 set_fen(FEN)
 caption('Gaby')
 page.wait_for_timeout(650)
 assert preview.count()==0
 # While the server is outstanding the client never invents an arrow.
 set_fen(trigger)
 page.wait_for_timeout(120)
 assert red.count()==white.count()==0
 caption("Only if c5d4")
 assert white.get_attribute("data-move")=="f3d4"
 set_fen(FEN)
 caption("Gaby")
 page.evaluate("window.delay=false;window.line=null")
 wait_button('Settings').click()
 wait_button('Rapid').click()
 wait_button('Close').click()
 caption('Gaby')
 page.evaluate("window.emptyOnce=true")
 page.evaluate("fen=>window.line={trigger:'e7e5',reply:'g1f3',fen}",e5)
 set_fen(before)
 caption('Only if e7e5')
 page.wait_for_function("prep?.personality==='tal'&&prep?.time_control==='rapid'")
 page.wait_for_timeout(100)
 assert white.count()==1 and white.get_attribute('data-move')=='g1f3' and red.count()==0
 page.keyboard.press('Escape')
 caption('Black to move')
 assert white.count()==0 and red.count()==0
 set_fen(FEN)
 caption('Gaby')
 set_fen(before)
 caption('Only if e7e5')
 page.wait_for_function("prep?.personality==='tal'&&prep?.time_control==='rapid'")
 page.wait_for_timeout(100)
 assert white.count()==1 and white.get_attribute('data-move')=='g1f3' and red.count()==0
 count=page.evaluate('calls.length')
 set_fen(e5)
 caption('Gaby')
 assert red.count()==0 and white.count()==0 and page.evaluate('calls.length')==count+1
 # A replacement board with the same FEN must drop the old prepared move.
 page.evaluate("""() => {
   const b=document.querySelector('wc-chess-board');
   b.replaceWith(b.cloneNode(false));
 }""")
 caption('Gaby')
 assert red.count()==0 and white.count()==0
 set_fen(FEN)
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=FEN)
 wait_button('Settings').click()
 dock.get_by_label('Saved move').fill('e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1 f8e7 f1e1')
 wait_button('Save').click()
 caption('Saved · play')
 assert white.count()==1 and red.count()==0
 # Both plies completed inside one polling interval.
 set_fen(e5)
 dock.locator('.move').filter(has_text='g1 → f3').wait_for()
 assert red.count()==0 and white.count()==1
 page.keyboard.press('Escape')
 caption('Gaby')
 assert white.count()==0 and red.count()==0
 # A single legal opponent move leaves no alternative branch.
 forced=chess.Board('7k/8/6K1/8/8/8/8/7R b - - 0 42')
 assert forced.legal_moves.count()==1
 # The server sends a two-step barrier.
 set_fen(forced.fen())
 caption('2 premoves')
 assert red.count()==2 and white.count()==0
 page.keyboard.press('Escape')
 caption('Black to move')
 # Even with another enemy piece, use the longer sequence supplied by the server.
 forced.set_piece_at(chess.A1,chess.Piece(chess.KNIGHT,chess.BLACK))
 # The rook is already checking, so only the king can move.
 assert forced.is_valid() and forced.legal_moves.count()==1
 initial=forced.fen()
 forced.push_uci('h8g8')
 page.evaluate("fen=>window.line={trigger:'h8g8',reply:'h1h7',fen}",forced.fen())
 set_fen(initial)
 caption('3 premoves')
 assert red.count()==3 and white.count()==0
 assert red.first.get_attribute('data-move')=='h1a1'
 # The trigger matches but an invalid projected halfmove count must be ignored.
 page.keyboard.press('Escape')
 set_fen(FEN)
 caption('Gaby')
 page.evaluate("fen=>window.line={trigger:'e7e5',reply:'g1f3',fen}",e5.replace(' - 0 2',' - 1 2'))
 set_fen(before)
 caption('Only if e7e5')
 page.wait_for_timeout(300)
 assert red.count()==0 and white.count()==1
 set_fen(e5)
 caption('Gaby')
 # The invalid server forecast did not get cached on the matching board.
 assert page.evaluate('calls.at(-1).body.fen')==e5
 # An endgame request can be pending before the player moves. A verified
 # first step must appear even if we hold the deeper response indefinitely.
 early=chess.Board('7k/8/8/8/P7/8/8/4K3 w - - 0 42')
 root=early.fen()
 early.push_uci('a4a5')
 req=PremoveRequest(personality='tal',target_elo=2720,fen=early.fen(),side='w',
                    plan_mode='queue',plan_version=5,plan_moves=['a5a6'])
 inline=dict(positions=[early.fen()],frames=manual_plan(req,early))
 for case in ('extend','deviate','cancel'):
  page.evaluate("""([fen,first])=>{
    window.earlyFen=fen;window.early=first;window.holdPlan=true;
    window.releasePlan=null;window.prep=null;
  }""",[root,inline])
  count=page.evaluate('planCalls')
  set_fen(root)
  page.wait_for_function('()=>!!window.releasePlan')
  assert page.evaluate('prep.fen')==early.fen()
  assert page.evaluate('prep.observed_positions.at(-1)')==root
  assert page.evaluate('prep.preview_clock_ms')==4500
  assert page.evaluate('prep.clock_ms')==4500
  assert page.evaluate('prep.opponent_clock_ms')==11200
  assert page.evaluate('calls.at(-1).body.clock_ms')==4500
  assert page.evaluate('calls.at(-1).body.opponent_clock_ms')==11200
  assert page.evaluate('calls.at(-1).body.plan_ahead')
  assert red.count()==0 and page.locator('svg.bot-overlay line[stroke="#ffbc88"]').get_attribute('data-move')=='a4a5'
  if case=='deviate':
   other=chess.Board(root)
   other.push_uci('e1d1')
   set_fen(other.fen())
   page.wait_for_function('fen=>prep.fen===fen',arg=other.fen())
   page.evaluate('window.releasePlan()')
   page.wait_for_timeout(300)
   assert red.count()==0
  else:
   set_fen(early.fen())
   caption('1 premove')
   assert red.count()==1 and red.first.get_attribute('data-move')=='a5a6'
   if case=='cancel':page.keyboard.press('Escape')
   page.evaluate('window.releasePlan()')
   if case=='extend':
    caption('3 premoves')
    assert red.count()==3
   else:
    page.wait_for_timeout(300)
    assert red.count()==0
   assert page.evaluate('planCalls')==count+1
  set_fen(FEN)
  page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=FEN)
 # An amber premove must be visibly distinct, optional and cleared by a miss.
 amber=page.locator('svg.bot-overlay line[stroke="#ffb000"]')
 risk=chess.Board('2k5/p1n5/2K5/8/P7/8/8/8 b - - 4 49')
 set_fen(risk.fen())
 caption('Risk · 9/10 replies')
 assert amber.count()==1 and amber.get_attribute('data-move')=='a4a5'
 assert white.count()==red.count()==0
 wait_button('Settings').click()
 wait_button('Hide').click()
 page.wait_for_function('()=>window.prep.speculative_endgames===false')
 assert amber.count()==0
 wait_button('Show').click()
 wait_button('Close').click()
 caption('Risk · 9/10 replies')
 risk.push_uci('a7a5')
 set_fen(risk.fen())
 page.wait_for_function('fen=>calls.at(-1).body.fen===fen',arg=risk.fen())
 assert amber.count()==red.count()==white.count()==0
 # The prefetched first arrow must remain amber while the rest arrives.
 source=chess.Board('8/1R1b3r/1p6/2k2pP1/3N4/4P3/8/6K1 w - - 0 43')
 root=source.fen()
 source.push_uci('g5g6')
 req=PremoveRequest(personality='tal',target_elo=2720,speculative_endgames=True,
                    fen=source.fen(),side='w',plan_version=5)
 frames=endgame_queue({},req,source,float('inf'),depth=1)
 inline=dict(positions=[source.fen()],frames=frames,testMove='g5g6')
 page.evaluate("""([fen,first])=>{
   window.earlyFen=fen;window.early=first;window.holdPlan=true;
   window.releasePlan=null;window.prep=null;
 }""",[root,inline])
 count=page.evaluate('planCalls')
 set_fen(root)
 page.wait_for_function('()=>!!window.releasePlan')
 assert page.evaluate('calls.at(-1).body.speculative_endgames && prep.speculative_endgames')
 assert amber.count()==0
 set_fen(source.fen())
 caption('Risk · 12/22 replies')
 assert amber.count()==1 and red.count()==0
 page.evaluate('window.releasePlan()')
 amber.nth(1).wait_for(state='attached')
 assert amber.count()==2 and red.count()==0
 assert page.evaluate('planCalls')==count+1
 assert page.locator('svg.bot-overlay [data-premove]').evaluate_all('ns=>ns.map(n=>n.dataset.premove)')==['g6h7','h7h8q']
 source.push_uci('d7e8')
 source.push_uci('g6h7')
 set_fen(source.fen())
 caption('1 premove')
 assert amber.count()==0 and red.count()==1 and red.first.get_attribute('data-move')=='h7h8'
 assert page.evaluate('planCalls')==count+1
 page.keyboard.press('Escape')
 caption('Black to move')
 # A pawn race queues three moves on the opponent turn, never on our turn.
 race=chess.Board('7k/8/8/P7/8/8/8/4K3 b - - 0 42')
 set_fen(race.fen())
 caption('3 premoves')
 marks=page.locator('svg.bot-overlay [data-premove]')
 assert marks.evaluate_all('ns=>ns.map(n=>n.dataset.premove)')==['a5a6','a6a7','a7a8q']
 assert red.count()==3
 race.push_san('Kg7')
 set_fen(race.fen())
 caption('Gaby')
 assert page.locator('svg.bot-overlay line').get_attribute('data-move')=='e1d2'
 assert red.count()==0
 race.push_san('a6')
 set_fen(race.fen())
 caption('2 premoves')
 assert red.count()==2
 race.push_san('Kf6')
 race.push_san('a7')
 set_fen(race.fen())
 caption('1 premove')
 assert red.count()==1
 page.keyboard.press('Escape')
 caption('Black to move')
 assert red.count()==0
 # The browser can miss both plies and expose only piece tiles.
 set_fen('7k/8/8/P7/8/8/8/4K3 b - - 0 42')
 caption('3 premoves')
 count=page.evaluate('calls.length')
 page.evaluate("""() => {
   const board=document.querySelector('wc-chess-board');
   board.removeAttribute('fen');
   board.dataset.turn='black';
   board.innerHTML='<i class="piece bk square-77"></i><i class="piece wp square-16"></i><i class="piece wk square-51"></i>';
 }""")
 caption('2 premoves')
 assert red.count()==2 and red.first.get_attribute('data-move')=='a6a7'
 assert page.evaluate('calls.length')==count
 page.keyboard.press('Escape')
 caption('Black to move')
 # A user-specified straight queue cannot skip a possible king blockade.
 set_fen('8/8/3k4/P7/8/8/8/4K3 b - - 0 42')
 wait_button('Settings').click()
 dock.get_by_label('Saved move').fill('a5a6 a6a7 a7a8q')
 wait_button('Queue').click()
 page.wait_for_function("""() => document.querySelector('#hk-panel').shadowRoot.querySelector('#hk-saved').validationMessage.includes('Cannot guarantee')""")
 assert 'Cannot guarantee' in dock.get_by_label('Saved move').evaluate('el=>el.validationMessage')
 wait_button('Close').click()
 set_fen('7k/8/8/P7/8/8/8/4K3 b - - 0 42')
 caption('3 premoves')
 wait_button('Settings').click()
 dock.get_by_label('Saved move').fill('a5a6 a6a7 a7a8n')
 wait_button('Queue').click()
 dock.locator('dialog').wait_for(state='hidden')
 caption('3 premoves')
 assert marks.last.get_attribute('data-premove')=='a7a8n'
 page.keyboard.press('Escape')
 caption('Black to move')
 # A longer manual queue can specify a single step and an underpromotion.
 set_fen('7k/8/8/8/8/8/P7/7K b - - 0 42')
 caption('5 premoves')
 wait_button('Settings').click()
 dock.get_by_label('Saved move').fill('a2a3 a3a4 a4a5 a5a6 a6a7 a7a8q')
 wait_button('Queue').click()
 dock.locator('dialog').wait_for(state='hidden')
 caption('6 premoves')
 assert red.count()==marks.count()==6
 page.keyboard.press('Escape')
 caption('Black to move')
 total=page.evaluate("calls.filter(x=>x.type==='move').length")
 page.evaluate("history.pushState({},'','/play/online')")
 dock.wait_for(state='hidden')
 assert page.evaluate("calls.filter(x=>x.type==='move').length")==total
 page.goto('https://www.chess.com/play/online')
 page.add_script_tag(path=str(JS))
 assert page.locator('#hk-panel').count()==0 and page.evaluate('calls.length')==0
 assert not failures,failures
 print('Tal and Hikaru only: API, private key, both profiles, Alter Ego, retained saved move, bounded Bullet retry, live-route guard PASS')
 b.close()
