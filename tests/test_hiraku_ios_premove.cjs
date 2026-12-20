// Run with node; exercise the real userscript in a minimal, offline DOM fixture.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createHash, randomUUID}=require('node:crypto');
const source = fs.readFileSync(path.join(__dirname, '../hiraku-ios.user.js'), 'utf8');
const end = '  syncKey();\n  loop();\n})();';
assert.ok(source.includes(end));
const instrumented = source.replace(end, `  Object.assign(test, {tick, gear, close, dialog, field, savedForm, savedInput, savedClear, regularForm, regularInput, regularClear, subtitle, output, moveLabel, connection, styleStatus, host, sheet, header, snapshot, genMoves, uci, buttons, preview:()=>regular});
  test.ready = syncKey();
  loop();
})();`);
const FEN = [
  '4kb2/8/8/8/8/8/8/4K1N1 b - - 0 1',
  '4k3/6b1/8/8/8/8/8/4K1N1 w - - 1 2',
  '4k3/8/8/8/1b6/8/8/4K1N1 w - - 1 2',
  '4k3/8/8/2b5/8/8/8/5KN1 w - - 3 3',
  'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
];
// Positions independently generated with python-chess, except e3 below tests
// a standard raw en-passant field when there is no legal capture.
const OPENING = [FEN[4],
  'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1',
  'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2',
  'rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2',
  'r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3',
  'r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3',
  'r1bqkbnr/1ppp1ppp/p1n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4',
  'r1bqkbnr/1ppp1ppp/p1n5/4p3/B3P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 1 4',
  'r1bqkb1r/1ppp1ppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 2 5',
  'r1bqkb1r/1ppp1ppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQ1RK1 b kq - 3 5',
  'r1bqk2r/1pppbppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQ1RK1 w kq - 4 6',
];
const OPENING_MOVES=['e2e4','e7e5','g1f3','b8c6','f1b5','a7a6','b5a4','g8f6','e1g1','f8e7'];
const PASSANT = [
  'rnbqkbnr/1ppppppp/p7/4P3/8/8/PPPP1PPP/RNBQKBNR b KQkq - 0 2',
  'rnbqkbnr/1pp1pppp/p7/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3',
  'rnbqkbnr/1pp1pppp/p2P4/8/8/8/PPPP1PPP/RNBQKBNR b KQkq - 0 3',
  'rnbqkbnr/1pp2ppp/p2p4/8/8/8/PPPP1PPP/RNBQKBNR w KQkq - 0 4',
];
let html;
class Element {
  constructor(tagName) {
    this.tagName=tagName; this.children=[]; this.dataset={}; this.attrs={}; this.parentElement=null;
    this.textContent=''; this.value=''; this.className=''; this.firstChild=null; this.open=false; this.hidden=false; this._pointers=new Set();
    this.style={setProperty(){}};
    this.classList={contains: x=>this.className.split(' ').includes(x), toggle() {}};
  }
  get isConnected() {return this===html || !!this.parentElement?.isConnected;}
  mutate(record){for(let el=this;el;el=el.parentElement)el.onMutation?.(record);}
  append(...els){
    for(const el of els){this.children.push(el);el.parentElement=this}
    this.firstChild=this.children[0]||null;
    if(els.length)this.mutate({target:this,type:'childList',addedNodes:els,removedNodes:[]});
  }
  appendChild(el){this.append(el);return el;}
  replaceChildren(...els){
    const removedNodes=this.children.slice();
    for(const el of removedNodes)el.parentElement=null;
    this.children=[];this.append(...els);
    if(removedNodes.length)this.mutate({target:this,type:'childList',addedNodes:[],removedNodes});
  }
  insertBefore(el){
    this.children.unshift(el);el.parentElement=this;this.firstChild=this.children[0];
    this.mutate({target:this,type:'childList',addedNodes:[el],removedNodes:[]});
  }
  attachShadow(){const el=new Element('shadow');el.parentElement=this;return el}
  setAttribute(k,v){this.attrs[k]=String(v);if(k==='class')this.className=String(v);
    if(k.startsWith('data-'))this.dataset[k.slice(5).replace(/-([a-z])/g,(_,x)=>x.toUpperCase())]=String(v);
    this.mutate({target:this,type:'attributes',attributeName:k});
  }
  getAttribute(k){return this.attrs[k]??null}
  removeAttribute(k){
    delete this.attrs[k];
    if(k.startsWith('data-'))delete this.dataset[k.slice(5).replace(/-([a-z])/g,(_,x)=>x.toUpperCase())];
    this.mutate({target:this,type:'attributes',attributeName:k});
  }
  contains(el){return this===el||this.children.some(c=>c.contains(el))}
  querySelector(sel){return this.children.find(x=>sel==='svg.bot-overlay'?x.className==='bot-overlay':x.tagName===sel)||null}
  querySelectorAll(sel){
    if(sel!=='.piece')return [];
    return this.children.flatMap(el=>[...(el.classList.contains('piece')?[el]:[]),...el.querySelectorAll(sel)]);
  }
  closest(sel){
    if(sel!=='[class*="square-"]')return null;
    for(let n=this;n;n=n.parentElement)if(n.className.includes('square-'))return n;
    return null;
  }
  getBoundingClientRect(){return {width:360,height:360}}
  setCustomValidity(){}
  reportValidity(){}
  showModal(){this.open=true;this.setAttribute('open','')}
  close(){this.open=false;this.removeAttribute('open')}
  focus(){this.focused=(this.focused||0)+1}
  setPointerCapture(id){this._pointers.add(id)}
  hasPointerCapture(id){return this._pointers.has(id)}
  click(){throw new Error('Forbidden automated board click')}
  dispatchEvent(){throw new Error('Forbidden synthetic board event')}
  submit(){throw new Error('Forbidden external form submit')}
}
const memory=()=>{const m=new Map();return {getItem:k=>m.get(k)??null,setItem:(k,v)=>m.set(k,String(v)),removeItem:k=>m.delete(k),dump:()=>Object.fromEntries(m)}};
const fixtureCrypto={randomUUID,getRandomValues:array=>{require('node:crypto').randomFillSync(array);return array},
  subtle:{digest:async(algo,bytes)=>{
    assert.equal(algo,'SHA-256');return Uint8Array.from(createHash('sha256').update(bytes).digest()).buffer;
  }}};
const node=(tag,attrs={},text='')=>{
  const result=new Element(tag);
  for(const [k,v] of Object.entries(attrs))result.setAttribute(k,v);
  result.textContent=text;return result;
};
// Chess.com's light-DOM piece encoding; no fake FEN is inferred by the fixture.
function renderPieces(board, fen) {
  const ranks=fen.split(' ')[0].split('/');
  const pieces=[];
  ranks.forEach((rank,r)=>{
    let f=1;
    for(const symbol of rank){
      if(/[1-8]/.test(symbol)){f+=Number(symbol);continue;}
      const side=symbol===symbol.toUpperCase()?'w':'b';
      pieces.push(node('div',{class:'piece '+side+symbol.toLowerCase()+' square-'+f+(8-r)}));
      f++;
    }
  });
  const retained=board.children.filter(el=>!el.classList.contains('piece'));
  board.replaceChildren(...retained,...pieces);
}
const sleep=()=>new Promise(resolve=>setImmediate(resolve));
const settles=async()=>{await sleep();await sleep();await sleep()};
async function fixture({allowKey=true, session=memory(), local=memory(), pathname='/play/computer', gameId='',
                        origin='https://www.chess.com', search='', framed=false, dom={}, boardAttrs={}, localInit={},
                        bracketHealth={}, responseExtras={}, omitReply=[], now, beforeTick, renderedFen, clockSide, autoPreview='off', perfNow,
                        initialFen=FEN[0], mode='bullet', historyCap, historyAck=true, chooseLegal=false,
                        orientation='white', backend='maia-native-v1', responseBackend=backend,
                        responseTimeControl, responseSrc, usesStockfish=false, candidates, responseStatus=200}={}) {
  html=new Element('html');let board=new Element('wc-chess-board');html.append(board);
  board.setAttribute('orientation',orientation);board.setAttribute('fen',initialFen);board.dataset.gameId=gameId;
  for(const [k,v] of Object.entries(boardAttrs))board.setAttribute(k,v);
  if(renderedFen)renderPieces(board,renderedFen);
  const localStorage=local, test={}, calls=[], requests=[], eventHandlers={};let held, hold=false;
  for(const [k,v] of Object.entries(localInit))localStorage.setItem(k,v);
  const selected=s=>typeof dom==='function'?dom(s):typeof dom[s]==='function'?dom[s]():dom[s];
  localStorage.setItem('hk_mode',mode);
  if(autoPreview!==undefined&&!localStorage.getItem('hk_autoPreview'))localStorage.setItem('hk_autoPreview',autoPreview);
  const location={origin,pathname,search};
  const document={documentElement:html,hidden:false,getElementById:()=>null,
    querySelector:s=>selected(s)?.[0]??selected(s)??(s.includes('wc-chess-board')?board:
      s.includes('.clock-player-turn')&&clockSide?node('div',{class:'clock-player-turn '+clockSide}):null),
    querySelectorAll:s=>{
      const el=selected(s)??(s.includes('.clock-player-turn')&&clockSide?
        node('div',{class:'clock-player-turn '+clockSide}):null);
      return el==null?[]:Array.isArray(el)?el:[el];
    },
    createElement:t=>new Element(t),createElementNS:(_,t)=>new Element(t),
    addEventListener:(name,fn)=>eventHandlers[name]=fn};
  const win={addEventListener(){},crypto:fixtureCrypto};win.top=framed?{}:win;
  const response=(body)=>({ok:true,json:async()=>body});
  vm.runInNewContext(instrumented,{test,location,document,window:win,localStorage,sessionStorage:session,
    GM:{getValue:async()=>allowKey?'fixture-key':'',setValue:async()=>{},deleteValue:async()=>{}},
    getComputedStyle:()=>({position:'relative'}), MutationObserver: class {
      constructor(){this.records=[];this.watched=[];}
      observe(target,opts){this.watched.push(target);target.onMutation=record=>{
        if(record.type==='childList'&&opts.childList||record.type==='attributes'&&opts.attributes&&
          (!opts.attributeFilter||opts.attributeFilter.includes(record.attributeName)))this.records.push(record);
      };}
      disconnect(){for(const target of this.watched)delete target.onMutation;this.watched=[];this.records=[];}
      takeRecords(){return this.records.splice(0);}
    },
    setTimeout:()=>0,clearTimeout(){},setInterval:()=>0,requestAnimationFrame:()=>0,
    performance:perfNow?{now:perfNow}:performance,URLSearchParams,AbortController,DOMException,crypto:fixtureCrypto,TextEncoder,
    ...(now?{Date:class FixtureDate extends Date {static now(){return now()}}}:{}),
    WebSocket:class {constructor(){throw new Error('Forbidden socket')}},
    fetch:async(url,opts)=>{
      requests.push(url);
      if(url.endsWith('/health'))return response({ok:true, selector:backend,uses_stockfish:usesStockfish,history_max_plies:historyCap,...bracketHealth});
      assert.ok(url.endsWith('/move'));assert.equal(opts.headers['X-Move-Key'],'fixture-key');
      const body=JSON.parse(opts.body);calls.push(body);
      const state=chooseLegal?test.snapshot()?.state:null;
      const legal=state?test.genMoves(state)[0]:null;
      if(hold)await new Promise(resolve=>held=resolve);
      const status=typeof responseStatus==='function'?responseStatus(body):responseStatus;
      if(status!==200)return {ok:false,status};
      const dsc=responseBackend==='chessds-dsc-v1';
      const result={selector:'profiles-v2',src:responseSrc??(dsc?'chessds':'maia'),personality:body.personality,
        model:dsc?'dsc-23m':body.personality==='tal'?'tal.half.pt':'hikaru.half.pt',
        style_version:'tuned-v1',uci:legal?test.uci(legal):'e1f1',backend_selector:responseBackend,
        uses_stockfish:false,search_calls:0,mode:body.mode};
      if(dsc){result.time_control=responseTimeControl??body.time_control;result.candidates=typeof candidates==='function'?candidates(body):candidates;}
      if(historyCap>0&&historyAck)result.history_plies=body.history?.moves.length??0;
      Object.assign(result,responseExtras);for(const field of omitReply)delete result[field];
      return response(result);
    }
  });
  await test.ready;await sleep();
  const setFen=async value=>{board.setAttribute('fen',value);beforeTick?.(board);await test.tick();await sleep()};
  const fen=i=>setFen(FEN[i]);
  const save=async(move='g1f3')=>{test.savedInput.value=move;test.savedForm.onsubmit({preventDefault(){}});await sleep()};
  const queue=async move=>{test.regularInput.value=move;test.regularForm.onsubmit({preventDefault(){}});await sleep()};
  const arrows=()=>board.querySelector('svg.bot-overlay')?.children.filter(el=>el.tagName==='line')??[];
  return {test,calls,requests,local,session,location,document,fen,setFen,save,queue,eventHandlers,board:()=>board,hold:()=>hold=true,release:()=>{hold=false;held()},
    replace:(i,id='')=>{board=new Element('wc-chess-board');html.replaceChildren(board);board.setAttribute('orientation',orientation);board.setAttribute('fen',FEN[i]??i);board.dataset.gameId=id},
    render:(fen)=>renderPieces(board,fen),clock:(side)=>{clockSide=side},
    arrows,arrow:()=>arrows()[0],red:()=>arrows().find(a=>a.getAttribute('stroke')==='#ff453a'),
    caption:()=>test.subtitle.textContent};
}
(async()=>{
  const ui=await fixture(); const {gear,dialog,field,close}=ui.test;
  gear.onclick();assert.equal(dialog.open,true);assert.equal(gear.getAttribute('aria-expanded'),'true');
  assert.equal(close.focused,1);
  field.value='temporary draft';dialog.onkeydown({key:'Escape',preventDefault(){}});
  assert.equal(dialog.open,false);assert.equal(field.value,'');assert.equal(gear.focused,1);
  dialog.showModal=undefined;dialog.close=undefined;
  gear.onclick();assert.equal(dialog.getAttribute('open'),'');
  close.onclick();assert.equal(dialog.getAttribute('open'),null);
  assert.equal(gear.getAttribute('aria-expanded'),'false');
  assert.match(ui.test.output.getAttribute('aria-label')||'',/settings/i);
  assert.equal(ui.test.styleStatus.hidden,true);
  // Real handler execution, without claiming native touch geometry or CSS/browser timing.
  const touch=({target=ui.test.header,type='pointerdown',clientY=100,pointerId=7}={})=>
    ({target,type,clientY,pointerId,isPrimary:true});
  gear.onclick();
  ui.test.header.onpointerdown(touch({target:close.firstChild||close}));
  assert.equal(ui.test.header.hasPointerCapture(7),false,'drag handler must not intercept taps on Close');
  close.onclick();assert.equal(dialog.getAttribute('open'),null);
  gear.onclick();
  ui.test.header.onpointerdown(touch());
  ui.test.header.onpointermove(touch({type:'pointermove',clientY:183}));
  assert.equal(ui.test.sheet.style.transform,'translateY(83px)');
  ui.test.header.onpointercancel(touch({type:'pointercancel',clientY:183}));
  assert.equal(dialog.getAttribute('open'),'','canceled drag must not dismiss');
  assert.equal(ui.test.sheet.style.transform,'');
  ui.test.header.onpointerdown(touch({pointerId:8}));
  ui.test.header.onpointerup(touch({pointerId:8,type:'pointerup',clientY:183}));
  assert.equal(dialog.getAttribute('open'),null,'deliberate downward drag should dismiss');
  assert.equal(gear.getAttribute('aria-expanded'),'false');
  const session=memory();
  const main=await fixture({session,chooseLegal:true});await main.save();
  assert.ok(main.red()?.getAttribute('stroke-dasharray'));assert.equal(main.calls.length,0);
  main.board().dataset.gameId='current-practice';
  await main.fen(1);assert.ok(main.red());assert.equal(main.red().getAttribute('stroke-dasharray'),null);
  assert.equal(main.caption(),'Saved premove · play it manually');assert.equal(main.calls.length,1);
  assert.equal(main.arrows().length,2); // saved red does not hide a distinct ordinary suggestion
  await main.fen(2);assert.match(main.caption(),/Premove blocked/);assert.equal(main.calls.length,2);
  assert.equal(main.arrows().length,2);assert.ok(main.red()?.getAttribute('stroke-dasharray'));
  assert.notEqual(main.arrow().getAttribute('stroke'),'#ff453a');
  assert.equal(main.calls[1].fen,FEN[2]);assert.equal(main.calls[1].mode,'raw');assert.equal(main.calls[1].personality,'hiraku');
  assert.equal(main.calls[1].time_control,undefined);
  await main.fen(3);assert.equal(main.caption(),'Saved premove · play it manually');assert.equal(main.calls.length,3);
  let reload=await fixture({session,gameId:'current-practice',allowKey:false});
  assert.ok(reload.red()?.getAttribute('stroke-dasharray'));
  await reload.fen(1);assert.equal(reload.caption(),'Saved premove · play it manually');
  await reload.fen(2);assert.match(reload.caption(),/Premove blocked/);assert.ok(reload.red()?.getAttribute('stroke-dasharray'));
  await reload.fen(4);assert.equal(reload.test.savedInput.value,'');assert.equal(reload.arrow(),undefined);
  const swap=await fixture({gameId:'same',allowKey:false});await swap.save();swap.replace(1,'same');await swap.test.tick();
  assert.equal(swap.caption(),'Saved premove · play it manually');swap.replace(0,'new');await swap.test.tick();assert.equal(swap.arrow(),undefined);
  const played=await fixture({gameId:'manual',allowKey:false});await played.save();await played.fen(1);
  await played.setFen('4k3/6b1/8/8/8/5N2/8/4K3 b - - 2 2');
  assert.equal(played.test.savedInput.value,'');assert.equal(played.red(),undefined);assert.equal(played.calls.length,0);
  const captured=await fixture({initialFen:'k2r4/8/8/8/8/8/3Q4/4K3 b - - 0 1',allowKey:false});
  await captured.save('d2d3');assert.ok(captured.red());
  await captured.setFen('k7/8/8/8/8/8/3r4/4K3 w - - 0 2');
  assert.equal(captured.red(),undefined);assert.equal(captured.test.output.dataset.premove,'queued');
  assert.equal(captured.test.savedInput.value,'d2d3');assert.match(captured.caption(),/Premove blocked/);
  captured.test.savedClear.onclick();await sleep();assert.equal(captured.test.output.dataset.premove,'');
  const black=await fixture({initialFen:OPENING[0],orientation:'black',allowKey:false});
  await black.save('g8f6');assert.equal(black.red()?.getAttribute('x1'),'67.5');
  assert.equal(black.red()?.getAttribute('y1'),'337.5');assert.ok(black.red()?.getAttribute('stroke-dasharray'));
  await black.setFen(OPENING[1]);assert.equal(black.red()?.getAttribute('stroke-dasharray'),null);
  const stale=await fixture();stale.hold();stale.board().setAttribute('fen',FEN[2]);const pending=stale.test.tick();await sleep();
  assert.equal(stale.calls.length,1);stale.document.hidden=true;stale.eventHandlers.visibilitychange();stale.release();await pending;
  assert.equal(stale.arrow(),undefined);stale.location.pathname='/play/online';await stale.test.tick();assert.equal(stale.calls.length,1);
  for(const pathname of ['/play/online','/live','/game/live/42','/play/computer/preview']){
    const offsite=await fixture({pathname});assert.equal(offsite.test.tick,undefined);assert.equal(offsite.calls.length,0);assert.equal(offsite.requests.length,0);
  }
  for(const [mode,personality,wireMode] of [['bullet','hiraku','raw'],['rapid','tal','signature']]){
    const connected=await fixture({historyCap:7,initialFen:OPENING[0],chooseLegal:true,gameId:'first',mode});
    assert.equal(connected.calls.length,1);assert.equal(connected.calls[0].history,undefined);
    await connected.setFen(OPENING[1]);
    await connected.setFen(OPENING[1].replace(' e3 ',' - ')); // equivalent canonical FEN, no ply change
    for(const fen of OPENING.slice(2))await connected.setFen(fen);
    assert.equal(connected.calls.length,6);
    assert.deepEqual(connected.calls[1].history,{root_fen:OPENING[0],moves:OPENING_MOVES.slice(0,2)});
    const call=connected.calls.at(-1);
    assert.equal(call.personality,personality);assert.equal(call.mode,wireMode);
    assert.deepEqual(call.history,{root_fen:OPENING[3],moves:OPENING_MOVES.slice(3)});
    assert.ok(connected.arrow());
    // Same board FEN doesn't trigger a second request; replacing the DOM board
    // or changing game identity flushes history without dropping the new FEN.
    await connected.setFen(OPENING[10]);assert.equal(connected.calls.length,6);
    connected.replace(OPENING[10],'first');await connected.test.tick();await sleep();
    assert.equal(connected.calls.at(-1).history,undefined);
    connected.board().dataset.gameId='second';await connected.setFen(OPENING[8]);
    assert.equal(connected.calls.at(-1).history,undefined);
  }
  const old=await fixture({initialFen:OPENING[0],chooseLegal:true});
  await old.setFen(OPENING[1]);await old.setFen(OPENING[2]);
  assert.equal(old.calls.length,2);assert.equal(old.calls[1].history,undefined);assert.ok(old.arrow());
  assert.equal(old.calls[1].time_control,undefined);
  const legacyRegular=await fixture();await legacyRegular.queue('e1f1');
  assert.equal(legacyRegular.arrow()?.getAttribute('stroke'),'#d5dde7');
  assert.ok(legacyRegular.arrow()?.getAttribute('stroke-dasharray'));assert.equal(legacyRegular.calls.length,0);
  await legacyRegular.fen(1);
  assert.equal(legacyRegular.calls.length,1);assert.equal(legacyRegular.caption(),'Regular premove · confirmed');
  assert.equal(legacyRegular.arrow()?.getAttribute('stroke'),'#87e4d2');
  const shortlist=await fixture({backend:'chessds-dsc-v1',candidates:['e1f1','g1f3']});
  await shortlist.save('e1d2');await shortlist.queue('g1f3');
  assert.equal(shortlist.arrows().length,2);assert.equal(shortlist.calls.length,0);
  assert.equal(shortlist.arrow().getAttribute('stroke'),'#d5dde7');
  await shortlist.fen(1);
  assert.equal(shortlist.calls.length,1);assert.equal(shortlist.caption(),'Red ready · regular checked');
  assert.equal(shortlist.test.regularInput.value,'g1f3');
  assert.equal(shortlist.arrows().length,2);
  assert.equal(shortlist.arrow().getAttribute('stroke'),'#87e4d2');assert.equal(shortlist.red()?.getAttribute('stroke-dasharray'),null);
  shortlist.test.regularClear.onclick();await sleep();assert.equal(shortlist.calls.length,1);assert.ok(shortlist.red());
  const rejected=await fixture({backend:'chessds-dsc-v1',candidates:['e1f1']});
  await rejected.save('g1f3');await rejected.queue('e1d2');await rejected.fen(1);
  assert.equal(rejected.calls.length,1);assert.equal(rejected.test.regularInput.value,'');
  assert.equal(rejected.arrows().length,2);assert.equal(rejected.red()?.getAttribute('stroke-dasharray'),null);
  const illegal=await fixture({backend:'chessds-dsc-v1',candidates:['g1f3','e1f1']});
  await illegal.queue('g1f3');await illegal.fen(2);
  assert.equal(illegal.calls.length,1);assert.equal(illegal.test.regularInput.value,'');
  assert.notEqual(illegal.caption(),'Regular premove · confirmed');
  const quick=await fixture({backend:'chessds-dsc-v1',historyCap:7,initialFen:OPENING[0],
                            chooseLegal:true,candidates:['g1f3']});
  await quick.queue('g1f3');
  assert.ok(quick.arrows().some(a=>a.getAttribute('stroke')==='#d5dde7'&&a.getAttribute('stroke-dasharray')));
  quick.hold();quick.board().setAttribute('fen',OPENING[2]);const quickRequest=quick.test.tick();await sleep();
  assert.equal(quick.calls.length,2);
  assert.deepEqual(quick.calls[1].history,{root_fen:OPENING[0],moves:OPENING_MOVES.slice(0,2)});
  const gray=quick.arrows().find(a=>a.getAttribute('stroke')==='#d5dde7');
  assert.ok(gray?.getAttribute('stroke-dasharray'));assert.ok(Number(gray.getAttribute('stroke-width'))>=7);
  assert.equal(gray.getAttribute('stroke-linecap'),'butt');
  assert.match(quick.caption(),/Checking regular/);
  await quick.setFen('');assert.equal(quick.arrows().length,0);
  assert.equal(quick.test.regularInput.value,'g1f3');quick.release();await sleep();
  assert.equal(quick.calls.length,2);assert.equal(quick.arrows().length,0);
  await quick.setFen(OPENING[2]);await quickRequest;await sleep();
  assert.equal(quick.calls.length,2);assert.equal(quick.caption(),'Regular premove · confirmed');
  assert.equal(quick.arrow()?.getAttribute('stroke-dasharray'),null);
  const busy=await fixture({backend:'chessds-dsc-v1',candidates:['e1f1'],responseStatus:429});
  await busy.queue('e1f1');await busy.fen(1);await busy.test.tick();
  assert.equal(busy.calls.length,1);assert.equal(busy.test.regularInput.value,'e1f1');
  assert.equal(busy.arrow()?.getAttribute('stroke'),'#d5dde7');assert.ok(busy.arrow()?.getAttribute('stroke-dasharray'));
  assert.match(busy.test.moveLabel.textContent,/Server busy/);
  assert.match(busy.test.output.getAttribute('aria-label')||'',/retry|reconnect/i);
  assert.equal(busy.test.styleStatus.hidden,true);
  // The phone can update the clock, FEN attribute and actual piece layout
  // on different frames. Neither a clock flip nor malformed piece DOM proves a move.
  const realDom=await fixture({gameId:'render-current',initialFen:FEN[0],renderedFen:FEN[0],
    historyCap:7, clockSide:'black', boardAttrs:{'data-turn':'b'}});
  assert.equal(realDom.calls.length,0);assert.match(realDom.caption(),/Black to move/i);
  realDom.clock('white');await realDom.test.tick();await settles();
  assert.equal(realDom.calls.length,0);
  // A duplicate square is a transient/invalid render, not our turn.
  realDom.render(FEN[1]);
  realDom.board().append(node('div',{class:'piece wn square-71'}));
  await realDom.test.tick();await settles();assert.equal(realDom.calls.length,0);
  realDom.render(FEN[1]);await realDom.test.tick();await settles();
  await realDom.test.tick();await settles();
  assert.equal(realDom.calls.length,1,'verified rendered reply must escape stale Black waiting');
  assert.equal(realDom.calls[0].fen,FEN[1]);
  assert.deepEqual(realDom.calls[0].history,{root_fen:FEN[0],moves:['f8g7']});
  assert.doesNotMatch(realDom.caption(),/Black to move/i);
  assert.ok(realDom.arrow());
  await realDom.test.tick();assert.equal(realDom.calls.length,1);

  const coherentData=await fixture({gameId:'render-data',initialFen:FEN[0],renderedFen:FEN[0],
    boardAttrs:{'data-turn':'b'}});
  coherentData.render(FEN[1]);coherentData.board().setAttribute('data-fen',FEN[1]);
  await coherentData.test.tick();await settles();
  assert.equal(coherentData.calls.length,1);assert.equal(coherentData.calls[0].fen,FEN[1]);

  const metadataAhead=await fixture({gameId:'render-ahead',initialFen:FEN[0],renderedFen:FEN[0],
    clockSide:'white',boardAttrs:{'data-turn':'w'}});
  metadataAhead.board().setAttribute('fen',FEN[1]);
  await metadataAhead.test.tick();await settles();await metadataAhead.test.tick();
  assert.equal(metadataAhead.calls.length,0,'new metadata should not beat the still-rendered old board');
  metadataAhead.render(FEN[1]);await metadataAhead.test.tick();await settles();
  assert.equal(metadataAhead.calls.length,1);
  assert.equal(metadataAhead.calls[0].fen,FEN[1]);

  const noAnchor=await fixture({initialFen:'',renderedFen:FEN[1],clockSide:'white'});
  await noAnchor.test.tick();await settles();assert.equal(noAnchor.calls.length,0);

  const renderedFast=await fixture({gameId:'render-two-ply',initialFen:OPENING[0],renderedFen:OPENING[0],
    historyCap:7,chooseLegal:true,boardAttrs:{'data-turn':'w'}});
  assert.equal(renderedFast.calls.length,1);
  renderedFast.render(OPENING[2]);await renderedFast.test.tick();await settles();
  assert.equal(renderedFast.calls.length,2);
  assert.equal(renderedFast.calls[1].fen.replace(' e6 ',' - '),OPENING[2]); // e6 is noncapturable
  assert.deepEqual(renderedFast.calls[1].history,{root_fen:OPENING[0],moves:OPENING_MOVES.slice(0,2)});

  const viewedFromBlack=await fixture({gameId:'orientation-lock',initialFen:OPENING[0],chooseLegal:true});
  assert.equal(viewedFromBlack.calls.length,1);
  viewedFromBlack.board().setAttribute('orientation','black');
  await viewedFromBlack.test.tick();await settles();
  assert.equal(viewedFromBlack.calls.length,1);
  assert.equal(viewedFromBlack.test.snapshot().side,'w','rotating the view must not change who plays');
  await viewedFromBlack.setFen(OPENING[1]);await settles();
  assert.equal(viewedFromBlack.calls.length,1);
  await viewedFromBlack.setFen(OPENING[2]);await settles();
  assert.equal(viewedFromBlack.calls.length,2);
  assert.equal(viewedFromBlack.calls.at(-1).side,'w');

  const autoSettings={backend:'chessds-dsc-v1',gameId:'auto-start',initialFen:OPENING[0],
    orientation:'black',chooseLegal:true,autoPreview:'on',perfNow:()=>0};
  let acceptedAuto=[];
  const auto=await fixture({...autoSettings,candidates:()=>acceptedAuto});
  const autoUci=auto.test.preview()?.uci;
  const dashed=a=>a.getAttribute('stroke-dasharray')!==null;
  assert.ok(autoUci && auto.test.preview().automatic,'expected one locally picked auto preview');
  assert.equal(auto.calls.length,0,'bot turn preview must not request the model');
  assert.equal(auto.requests.length,0,'bot turn preview itself must not make any GET or POST');
  assert.ok(auto.arrows().some(dashed));
  assert.equal(auto.board().getAttribute('fen'),OPENING[0], 'preview must not play the move');
  acceptedAuto=[autoUci];auto.hold();auto.board().setAttribute('fen',OPENING[1]);
  const autoPending=auto.test.tick();await settles();
  assert.equal(auto.calls.length,1);
  assert.equal(auto.calls[0].fen,OPENING[1]);
  assert.ok(auto.arrows().some(dashed),'auto preview must remain neutral until current reply');
  auto.release();await autoPending;await settles();
  assert.equal(auto.test.preview()?.uci,autoUci);
  assert.equal(auto.test.preview()?.stage,'confirmed');
  assert.ok(auto.arrows().some(a=>!dashed(a) && a.getAttribute('stroke')!=='#ff453a'));
  assert.equal(auto.board().getAttribute('fen'),OPENING[1]);
  auto.replace(OPENING[2],'auto-next-game');await auto.test.tick();await settles();
  assert.equal(auto.calls.length,1);
  assert.notEqual(auto.test.preview()?.stage,'confirmed','new game cannot reuse the prior confirmation');

  const excludedAuto=[], rejectedReply={};
  const autoRejected=await fixture({...autoSettings,gameId:'auto-rejected',
    candidates:()=>excludedAuto,responseExtras:rejectedReply});
  const rejectedUci=autoRejected.test.preview()?.uci;
  assert.ok(rejectedUci);
  rejectedReply.uci=rejectedUci==='e7e5'?'a7a6':'e7e5';
  excludedAuto.push(rejectedReply.uci);
  await autoRejected.setFen(OPENING[1]);await settles();
  assert.equal(autoRejected.calls.length,1);
  assert.equal(autoRejected.test.preview(),null);
  assert.ok(!autoRejected.arrows().some(dashed),'omit rejected preview; ordinary move remains');

  const manualOverAuto=await fixture({...autoSettings,gameId:'manual-priority'});
  const generated=manualOverAuto.test.preview()?.uci;
  assert.ok(generated);
  const manualUci=generated==='a7a6'?'b7b6':'a7a6';
  await manualOverAuto.save('h7h6');await manualOverAuto.queue(manualUci);
  assert.equal(manualOverAuto.test.preview()?.uci,manualUci);
  assert.ok(!manualOverAuto.test.preview()?.automatic);
  assert.ok(manualOverAuto.red() && dashed(manualOverAuto.red()));
  assert.equal(manualOverAuto.calls.length,0);
  assert.equal(manualOverAuto.board().getAttribute('fen'),OPENING[0]);
  const disabledAuto=await fixture({...autoSettings,gameId:'no-auto',autoPreview:'off'});
  assert.equal(disabledAuto.test.preview(),null);
  assert.equal(disabledAuto.arrows().length,0);assert.equal(disabledAuto.calls.length,0);

  let transientStatus=429;
  const busyTransient=await fixture({backend:'chessds-dsc-v1',gameId:'transient-busy',
    candidates:['e1f1'],responseStatus:()=>transientStatus});
  await busyTransient.queue('e1f1');busyTransient.hold();
  busyTransient.board().setAttribute('fen',FEN[1]);
  const pendingBusy=busyTransient.test.tick();await settles();
  assert.equal(busyTransient.calls.length,1);
  await busyTransient.setFen('');
  assert.equal(busyTransient.arrows().length,0);
  busyTransient.release();await settles();
  await busyTransient.setFen(FEN[1]);await pendingBusy;await settles();
  assert.equal(busyTransient.calls.length,1,'do not auto-retry a transport failure');
  assert.equal(busyTransient.test.regularInput.value,'e1f1');
  assert.ok(busyTransient.arrow()?.getAttribute('stroke-dasharray'));
  assert.match(busyTransient.test.moveLabel.textContent,/Server busy/);
  transientStatus=200;
  busyTransient.test.output.onclick();await settles();
  assert.equal(busyTransient.calls.length,2);
  assert.equal(busyTransient.calls[1].fen,FEN[1]);
  assert.equal(busyTransient.caption(),'Regular premove · confirmed');

  const sameMatch=await fixture({gameId:'same',allowKey:false});
  await sameMatch.queue('e1f1');sameMatch.replace(0,'same');await sameMatch.test.tick();
  assert.ok(sameMatch.arrow()?.getAttribute('stroke-dasharray'));
  sameMatch.replace(0,'different');await sameMatch.test.tick();assert.equal(sameMatch.arrow(),undefined);
  const safeAnon=await fixture({allowKey:false});await safeAnon.save();safeAnon.replace(0);
  await safeAnon.test.tick();assert.ok(safeAnon.red());safeAnon.replace(1);await safeAnon.test.tick();
  assert.equal(safeAnon.red(),undefined);assert.equal(safeAnon.test.savedInput.value,'');
  const quickRed=await fixture({initialFen:OPENING[0],allowKey:false});await quickRed.save('e2e4');
  assert.ok(quickRed.red());await quickRed.setFen(OPENING[2]);
  assert.equal(quickRed.test.savedInput.value,'');assert.equal(quickRed.red(),undefined);assert.equal(quickRed.calls.length,0);
  for(const [mode,personality,wireMode] of [['bullet','hiraku','raw'],['rapid','tal','signature']]){
    const dsc=await fixture({backend:'chessds-dsc-v1',historyCap:7,initialFen:OPENING[0],chooseLegal:true,mode});
    await dsc.setFen(OPENING[1]);await dsc.setFen(OPENING[2]);
    assert.equal(dsc.calls.length,2);assert.equal(dsc.calls[1].time_control,mode);
    assert.equal(dsc.calls[1].mode,wireMode);assert.equal(dsc.calls[1].personality,personality);
    assert.deepEqual(dsc.calls[1].history,{root_fen:OPENING[0],moves:OPENING_MOVES.slice(0,2)});
    assert.ok(dsc.arrow());assert.match(dsc.test.connection.textContent,/DSC/);
  }
  // Optional backend style evidence is presentation-only, never a new network
  // request, a replacement for validated current FEN, or a condition for arrows.
  const styleVersion='dsc-middlegame-v1';
  const baseStyle={backend:'chessds-dsc-v1',initialFen:FEN[1],gameId:'style-status',
    candidates:['e1f1','g1f3'],bracketHealth:{personality_style:styleVersion}};
  const appliedStyle={personality_style:styleVersion,
    style_evidence:{source:'features',eligible_candidates:2,adjusted_candidates:1}};
  for(const [mode,profile,source] of [['rapid','Tal','features'],['bullet','Hikaru','features-plus-maia'],['bullet','Hikaru','maia']]){
    const verified=await fixture({...baseStyle,mode,responseExtras:{...appliedStyle,style_evidence:{source}}});
    assert.equal(verified.calls.length,1);assert.equal(verified.requests.length,2);
    assert.ok(verified.arrow());assert.equal(verified.test.styleStatus.hidden,false);
    assert.equal(verified.test.styleStatus.textContent,profile+' style');
    assert.match(verified.test.connection.textContent,/DSC/);
    await verified.setFen('');assert.equal(verified.test.styleStatus.hidden,true);
    assert.equal(verified.arrow(),undefined,'board animation must not show old advice');
    await verified.setFen(FEN[1]);
    assert.ok(verified.arrow());assert.equal(verified.test.styleStatus.hidden,false);
    assert.equal(verified.test.styleStatus.textContent,profile+' style');
    assert.equal(verified.calls.length,1,'same verified position restores status without another lookup');
    await verified.setFen(FEN[0]);
    assert.equal(verified.calls.length,1);assert.equal(verified.test.styleStatus.hidden,true);
  }
  for(const change of [
    {}, // health metadata is capability, not evidence for the move
    {responseExtras:{...appliedStyle,personality_style:'future-style-v3'}},
    {responseExtras:{...appliedStyle,style_evidence:{source:'unknown'}}},
    {responseExtras:{...appliedStyle,style_evidence:{source:'historical-opening'}}},
    {responseExtras:{...appliedStyle,selector:'book',style_evidence:{source:'session-book'}}},
    {responseExtras:{...appliedStyle,timing:{opening_hit:true}}},
    {responseExtras:{...appliedStyle,profile_source:'dsc-historical-opening'}},
    {responseExtras:{...appliedStyle,style_evidence:{source:'features',eligible_candidates:1}}},
    {responseExtras:appliedStyle,candidates:['e1f1']},
    {responseExtras:appliedStyle,candidates:['e1f1','e1f1']},
    {responseExtras:appliedStyle,candidates:['e1f1','z9z8']},
    {responseExtras:appliedStyle,backend:'maia-native-v1'},
  ]) {
    const unverified=await fixture({...baseStyle,...change});
    assert.equal(unverified.calls.length,1);
    assert.ok(unverified.arrow(),'optional or unknown metadata must not suppress a valid move');
    assert.equal(unverified.test.styleStatus.hidden,true);
  }
  const rejectedStyle=await fixture({...baseStyle,responseExtras:appliedStyle,responseSrc:'maia'});
  assert.equal(rejectedStyle.calls.length,1);assert.equal(rejectedStyle.arrow(),undefined);
  assert.equal(rejectedStyle.test.styleStatus.hidden,true);
  // Controls respond synchronously even while a move lookup is pending, and
  // a late response from computer practice cannot appear on the live route.
  const heldStyle=await fixture({...baseStyle,initialFen:FEN[0],responseExtras:appliedStyle});
  assert.equal(heldStyle.requests.length,0);
  heldStyle.hold();heldStyle.board().setAttribute('fen',FEN[1]);
  const stylePending=heldStyle.test.tick();await settles();
  assert.equal(heldStyle.calls.length,1);assert.equal(heldStyle.test.styleStatus.hidden,true);
  heldStyle.test.gear.onclick();
  assert.equal(heldStyle.test.dialog.open,true);
  heldStyle.test.close.onclick();
  assert.equal(heldStyle.test.dialog.open,false);
  heldStyle.test.output.onclick();
  assert.equal(heldStyle.test.dialog.open,true);
  assert.equal(heldStyle.calls.length,1);assert.equal(heldStyle.requests.length,2);
  assert.equal(heldStyle.test.styleStatus.hidden,true);
  heldStyle.location.pathname='/play/online';await heldStyle.test.tick();
  assert.equal(heldStyle.test.dialog.open,false);assert.equal(heldStyle.test.host.hidden,true);
  heldStyle.release();await stylePending;await settles();
  assert.equal(heldStyle.test.styleStatus.hidden,true);
  assert.equal(heldStyle.arrow(),undefined);assert.equal(heldStyle.calls.length,1);
  const sameRouteIframe=await fixture({...baseStyle,framed:true,responseExtras:appliedStyle});
  assert.equal(sameRouteIframe.requests.length,0);assert.equal(sameRouteIframe.test.tick,undefined);
  for(const change of [{responseTimeControl:'rapid'},{responseSrc:'maia'},{responseBackend:'maia-native-v1'}]){
    const bad=await fixture({backend:'chessds-dsc-v1',initialFen:OPENING[0],chooseLegal:true,...change});
    assert.equal(bad.calls.length,1);assert.equal(bad.arrow(),undefined);
    assert.match(bad.test.moveLabel.textContent,/API (profile mismatch|changed)/);
  }
  for(const change of [{backend:'unknown'},{usesStockfish:true}]){
    const bad=await fixture({initialFen:OPENING[0],chooseLegal:true,...change});
    assert.equal(bad.calls.length,0);assert.equal(bad.arrow(),undefined);
  }
  const bounded=await fixture({historyCap:1,initialFen:OPENING[0],chooseLegal:true});
  await bounded.setFen(OPENING[1]);await bounded.setFen(OPENING[2]);
  assert.deepEqual(bounded.calls.at(-1).history,{root_fen:OPENING[1],moves:['e7e5']});
  await bounded.setFen(OPENING[6]);assert.equal(bounded.calls.at(-1).history,undefined); // skipped plies
  await bounded.setFen(OPENING[2]);assert.equal(bounded.calls.at(-1).history,undefined); // rewind
  await bounded.setFen(OPENING[3]);await bounded.setFen(OPENING[4].replace(' - 2 3',' - 3 3'));
  assert.equal(bounded.calls.at(-1).history,undefined); // same placement, wrong halfmove clock
  const passant=await fixture({initialFen:PASSANT[0],historyCap:7,chooseLegal:true});
  for(const fen of PASSANT.slice(1))await passant.setFen(fen);
  assert.deepEqual(passant.calls.at(-1).history,{root_fen:PASSANT[0],moves:['d7d5','e5d6','e7d6']});
  const pinnedFen='4r1k1/3p4/8/4P3/8/8/8/4K3 b - - 0 1';
  const pinned=await fixture({initialFen:pinnedFen,historyCap:7,chooseLegal:true});
  await pinned.setFen('4r1k1/8/8/3pP3/8/8/8/4K3 w - d6 0 2');
  assert.deepEqual(pinned.calls.at(-1).history,{root_fen:pinnedFen,moves:['d7d5']});
  const promotionFen='4k3/P6p/8/8/8/8/8/4K3 w - - 0 1';
  const promotion=await fixture({initialFen:promotionFen,historyCap:7,chooseLegal:true});
  await promotion.setFen('N3k3/7p/8/8/8/8/8/4K3 b - - 0 1');
  await promotion.setFen('N7/3k3p/8/8/8/8/8/4K3 w - - 1 2');
  assert.deepEqual(promotion.calls.at(-1).history,{root_fen:promotionFen,moves:['a7a8n','e8d7']});
  const strict=await fixture({initialFen:OPENING[0],historyCap:7,historyAck:false,chooseLegal:true});
  await strict.setFen(OPENING[1]);await strict.setFen(OPENING[2]);
  assert.ok(strict.calls.at(-1).history);assert.equal(strict.arrow(),undefined);
  assert.equal(strict.test.moveLabel.textContent,'API history mismatch');
  // Clamped presets and context are negotiated; older servers still get their old schema.
  const PRESETS=[1600,1800,2000,2200,2400,2600,2720,3200];
  const controlled={backend:'chessds-dsc-v1',bracketHealth:{practice_controls_version:1},
                    chooseLegal:true,initialFen:OPENING[0],gameId:'preset-fixture'};
  const preset=await fixture(controlled);
  const targetButtons=preset.test.buttons.filter(b=>b.k==='target');
  assert.deepEqual(Array.from(targetButtons, b=>Number(b.v)),PRESETS);
  assert.equal(preset.calls[0].target_elo,1800);assert.equal(preset.calls[0].strength_mode,'clamped');
  assert.equal(targetButtons.find(x=>Number(x.v)===1800).b.getAttribute('aria-pressed'),'true');
  for(const selection of targetButtons){
    selection.b.onclick();
    await sleep();await preset.test.tick();await sleep();
    assert.equal(preset.calls.at(-1).target_elo,Number(selection.v));
    assert.equal(preset.calls.at(-1).strength_mode,'clamped');
    assert.equal(preset.local.getItem('hk_target'),String(selection.v));
    assert.equal(selection.b.getAttribute('aria-pressed'),'true');
  }
  assert.equal(new Set(preset.calls.map(c=>c.session_id)).size,1);
  assert.ok(preset.calls.every(c=>c.session_game_number===1));
  assert.ok(preset.arrow(),'optional response metadata is not required');
  const persisted=await fixture({...controlled,local:preset.local,session:preset.session});
  assert.equal(persisted.calls[0].target_elo,3200);assert.equal(persisted.calls[0].session_id,preset.calls[0].session_id);
  const legacyPreset=await fixture({...controlled,backend:'maia-native-v1'});
  assert.equal(legacyPreset.calls[0].target_elo,3200); // default Bullet personality remains Hikaru
  assert.ok(!Object.hasOwn(legacyPreset.calls[0],'strength_mode'));
  assert.ok(!Object.hasOwn(legacyPreset.calls[0],'account_rating'));
  const unsupported=await fixture({...controlled,bracketHealth:{practice_controls_version:99}});
  assert.equal(unsupported.calls[0].target_elo,3200);assert.ok(!Object.hasOwn(unsupported.calls[0],'strength_mode'));

  // Only the identified player's rating and clock are exported. No opponent data.
  const ownRating=node('span',{class:'user-tagline-rating'},'1,873?');
  const otherRating=node('span',{class:'user-tagline-rating'},'2700');
  const ownClock=node('div',{class:'clock-bottom clock-black'},'0:59');
  const opponentName='SampleOpponent_0406';
  const opponent=node('a',{'data-username':opponentName},opponentName);
  const ownNode=node('div',{class:'player-component player-bottom player-black'});
  ownNode.append(ownRating);
  ownNode.querySelector=s=>s.includes('rating')?ownRating:null;
  const dom=s=>s.includes('top')&&s.includes('rating')?otherRating:
    s.includes('top')&&s.includes('username')?opponent:
    s.includes('bottom')&&s.includes('rating')?ownRating:
    s.includes('clock-bottom')?ownClock:s.includes('bottom')&&s.includes('player')?ownNode:null;
  const meta=await fixture({...controlled,orientation:'black',initialFen:FEN[0],dom,
                          responseExtras:{account_rating:1873,clock_ms:59000,served_target:1800}});
  assert.ok(meta.arrow());
  assert.equal(meta.calls[0].account_rating,1873);
  assert.equal(meta.calls[0].clock_ms,59000);
  assert.equal(meta.calls[0].side,'b');
  assert.ok(!JSON.stringify(meta.calls).includes(opponentName));
  assert.ok(!JSON.stringify(meta.calls).includes('2700'));
  assert.ok(!JSON.stringify(meta.local.dump()).toLowerCase().includes(opponentName.toLowerCase()));
  assert.ok(!JSON.stringify(meta.session.dump()).toLowerCase().includes(opponentName.toLowerCase()));
  const malformed=await fixture({...controlled,dom:s=>
      s.includes('top')&&s.includes('rating')?otherRating:
      s.includes('bottom')&&s.includes('rating')?node('span',{},'New member · 1873 games'):
      s.includes('clock-bottom')?node('span',{},'turn 0:80.2') :null});
  assert.ok(!Object.hasOwn(malformed.calls[0],'account_rating'));
  assert.ok(!Object.hasOwn(malformed.calls[0],'clock_ms'));
  const missing=await fixture(controlled);
  assert.ok(!Object.hasOwn(missing.calls[0],'account_rating'));
  assert.ok(!Object.hasOwn(missing.calls[0],'clock_ms'));
  const uncertainClock=await fixture({...controlled,dom:{'.clock-bottom':node('span',{},'0:59.8')}});
  assert.ok(!Object.hasOwn(uncertainClock.calls[0],'clock_ms'));

  // Session bookkeeping measures games, not requests, and detects no-ID new-game FEN.
  const seq=await fixture({...controlled,historyCap:7,gameId:'seq-first'});
  await seq.setFen(OPENING[1]);await seq.setFen(OPENING[2]);
  assert.equal(seq.calls.length,2);
  assert.ok(seq.calls.every(c=>c.session_game_number===1));
  assert.ok(seq.calls.at(-1).history);
  seq.replace(OPENING[2],'seq-second');await seq.test.tick();await sleep();
  assert.equal(seq.calls.at(-1).session_game_number,2);
  assert.ok(!Object.hasOwn(seq.calls.at(-1),'history'));
  assert.equal(seq.calls.at(-1).session_id,seq.calls[0].session_id);
  const noId=await fixture({...controlled,gameId:''});
  await noId.setFen(OPENING[1]);await noId.setFen(OPENING[2]);await noId.setFen(OPENING[0]);
  assert.deepEqual(noId.calls.map(c=>c.session_game_number),[1,1,2]);

  const quota=await fixture({...controlled,gameId:'cap-1'});
  for(let n=2;n<=30;n++){
    quota.replace(OPENING[0],'cap-'+n);await quota.test.tick();await sleep();
    assert.equal(quota.calls.at(-1).session_game_number,n);
  }
  quota.replace(OPENING[0],'cap-31');await quota.test.tick();await sleep();
  assert.equal(quota.calls.length,30);
  assert.equal(quota.test.moveLabel.textContent,'Session cap');
  await quota.test.tick();await sleep();assert.equal(quota.calls.length,30);
  const quotaReload=await fixture({...controlled,gameId:'cap-31',session:quota.session,local:quota.local});
  assert.equal(quotaReload.calls.length,0);assert.equal(quotaReload.test.moveLabel.textContent,'Session cap');
  const quotaFreshTab=await fixture({...controlled,gameId:'cap-32',local:quota.local});
  assert.equal(quotaFreshTab.calls.length,0);assert.equal(quotaFreshTab.test.moveLabel.textContent,'Session cap');
  const firstAllowedMs=Number(quota.local.getItem('hk_sess_start'));
  assert.ok(Number.isSafeInteger(firstAllowedMs)&&firstAllowedMs>0);
  const quotaExpired=await fixture({...controlled,gameId:'cap-33',local:quota.local,now:()=>firstAllowedMs+6*60*60*1000+1});
  assert.equal(quotaExpired.calls.length,1);

  const repeatLocal=memory();
  let stamp=Date.UTC(2026,11,20,19), active='SampleOpponent_0406';
  const repeatedDom=s=>s.includes('top')&&s.includes('username')?
    node('a',{'data-username':active},active):null;
  const repeated=await fixture({...controlled,gameId:'op-1',dom:repeatedDom,local:repeatLocal,now:()=>stamp});
  repeated.replace(OPENING[0],'op-2');await repeated.test.tick();await sleep();
  assert.equal(repeated.calls.length,2);
  // Case does not create a new opponent identity.
  active=active.toLowerCase();
  repeated.replace(OPENING[0],'op-3');await repeated.test.tick();await sleep();
  assert.equal(repeated.calls.length,2);assert.equal(repeated.test.moveLabel.textContent,'Opponent limit');
  active='DifferentOpponent_0407';
  repeated.replace(OPENING[0],'op-other');await repeated.test.tick();await sleep();
  assert.equal(repeated.calls.length,3);
  assert.notEqual(repeated.calls[2].session_game_number,repeated.calls[1].session_game_number);
  const namedExpiry=await fixture({...controlled,gameId:'op-4',dom:repeatedDom,local:repeatLocal,
    now:()=>stamp+24*60*60*1000+1});
  // Start another same-name game after the 24h ledger window.
  active='SampleOpponent_0406';
  namedExpiry.replace(OPENING[0],'op-5');await namedExpiry.test.tick();await sleep();
  assert.equal(namedExpiry.calls.length,2);
  const localLedger=JSON.stringify(repeatLocal.dump());
  assert.match(localLedger,/[0-9a-f]{64}/i);
  assert.ok(!localLedger.toLowerCase().includes('sampleopponent'));
  assert.ok(!localLedger.toLowerCase().includes('differentopponent'));
  for(const call of repeated.calls){
    const wire=JSON.stringify(call);
    assert.ok(!/opponent|[0-9a-f]{64}/i.test(wire));
  }

  for(const [pathname,origin] of [['/play/online','https://www.chess.com'],
      ['/play/computer-preview','https://www.chess.com'],['/play/computer','https://chess.com.example.org']]){
    const excluded=await fixture({...controlled,pathname,origin});
    assert.equal(excluded.test.tick,undefined);
    assert.equal(excluded.requests.length,0);
  }
  console.log('Hiraku iOS: red persistent queue and manual consumption, ordinary arrows, exact Play Bots guard, negotiated Maia/DSC, verified history, negotiated practice controls, tap/retry, and optional style status: PASS');
})().catch(err=>{console.error(err);process.exitCode=1});
