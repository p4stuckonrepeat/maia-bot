// Run with node; exercise the real userscript in a minimal, offline DOM fixture.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../hiraku-ios.user.js'), 'utf8');
const end = '  syncKey();\n  loop();\n})();';
assert.ok(source.includes(end));
const instrumented = source.replace(end, `  Object.assign(test, {tick, gear, close, dialog, field, savedForm, savedInput, savedClear, regularForm, regularInput, regularClear, subtitle, output, moveLabel, connection, snapshot, genMoves, uci});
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
    this.textContent=''; this.value=''; this.className=''; this.firstChild=null; this.open=false;
    this.style={setProperty(){}};
    this.classList={contains: x=>this.className.split(' ').includes(x), toggle() {}};
  }
  get isConnected() {return this===html || !!this.parentElement?.isConnected;}
  append(...els){for(const el of els){this.children.push(el);el.parentElement=this}this.firstChild=this.children[0]||null}
  appendChild(el){this.append(el);return el;}
  replaceChildren(...els){for(const el of this.children)el.parentElement=null;this.children=[];this.append(...els)}
  insertBefore(el){this.children.unshift(el);el.parentElement=this;this.firstChild=this.children[0];}
  attachShadow(){const el=new Element('shadow');el.parentElement=this;return el}
  setAttribute(k,v){this.attrs[k]=String(v);if(k==='class')this.className=String(v)}
  getAttribute(k){return this.attrs[k]??null}
  removeAttribute(k){delete this.attrs[k]}
  contains(el){return this===el||this.children.some(c=>c.contains(el))}
  querySelector(sel){return this.children.find(x=>sel==='svg.bot-overlay'?x.className==='bot-overlay':x.tagName===sel)||null}
  querySelectorAll(){return []}
  closest(){return null}
  getBoundingClientRect(){return {width:360,height:360}}
  setCustomValidity(){}
  reportValidity(){}
  showModal(){this.open=true;this.setAttribute('open','')}
  close(){this.open=false;this.removeAttribute('open')}
  focus(){this.focused=(this.focused||0)+1}
  click(){throw new Error('Forbidden automated board click')}
  dispatchEvent(){throw new Error('Forbidden synthetic board event')}
  submit(){throw new Error('Forbidden external form submit')}
}
const memory=()=>{const m=new Map();return {getItem:k=>m.get(k)??null,setItem:(k,v)=>m.set(k,v),removeItem:k=>m.delete(k)}};
const sleep=()=>new Promise(resolve=>setImmediate(resolve));
async function fixture({allowKey=true, session=memory(), pathname='/play/computer', gameId='',
                        initialFen=FEN[0], mode='bullet', historyCap, historyAck=true, chooseLegal=false,
                        orientation='white', backend='maia-native-v1', responseBackend=backend,
                        responseTimeControl, responseSrc, usesStockfish=false, candidates, responseStatus=200}={}) {
  html=new Element('html');let board=new Element('wc-chess-board');html.append(board);
  board.setAttribute('orientation',orientation);board.setAttribute('fen',initialFen);board.dataset.gameId=gameId;
  const localStorage=memory(), test={}, calls=[], eventHandlers={};let held, hold=false;
  localStorage.setItem('hk_mode',mode);
  const location={origin:'https://www.chess.com',pathname,search:''};
  const document={documentElement:html,hidden:false,getElementById:()=>null,
    querySelector:s=>s.includes('wc-chess-board')?board:null,querySelectorAll:()=>[],
    createElement:t=>new Element(t),createElementNS:(_,t)=>new Element(t),
    addEventListener:(name,fn)=>eventHandlers[name]=fn};
  const win={addEventListener(){}};win.top=win;
  const response=(body)=>({ok:true,json:async()=>body});
  vm.runInNewContext(instrumented,{test,location,document,window:win,localStorage,sessionStorage:session,
    GM:{getValue:async()=>allowKey?'fixture-key':'',setValue:async()=>{},deleteValue:async()=>{}},
    getComputedStyle:()=>({position:'relative'}), MutationObserver: class {observe(){} disconnect(){} takeRecords(){return []}},
    setTimeout:()=>0,clearTimeout(){},setInterval:()=>0,requestAnimationFrame:()=>0,
    performance,URLSearchParams,AbortController,DOMException,
    WebSocket:class {constructor(){throw new Error('Forbidden socket')}},
    fetch:async(url,opts)=>{
      if(url.endsWith('/health'))return response({ok:true, selector:backend,uses_stockfish:usesStockfish,history_max_plies:historyCap});
      assert.ok(url.endsWith('/move'));assert.equal(opts.headers['X-Move-Key'],'fixture-key');
      const body=JSON.parse(opts.body);calls.push(body);
      const state=chooseLegal?test.snapshot()?.state:null;
      const legal=state?test.genMoves(state)[0]:null;
      if(hold)await new Promise(resolve=>held=resolve);
      if(responseStatus!==200)return {ok:false,status:responseStatus};
      const dsc=responseBackend==='chessds-dsc-v1';
      const result={selector:'profiles-v2',src:responseSrc??(dsc?'chessds':'maia'),personality:body.personality,
        model:dsc?'dsc-23m':body.personality==='tal'?'tal.half.pt':'hikaru.half.pt',
        style_version:'tuned-v1',uci:legal?test.uci(legal):'e1f1',backend_selector:responseBackend,
        uses_stockfish:false,search_calls:0,mode:body.mode};
      if(dsc){result.time_control=responseTimeControl??body.time_control;result.candidates=candidates;}
      if(historyCap>0&&historyAck)result.history_plies=body.history?.moves.length??0;
      return response(result);
    }
  });
  await test.ready;await sleep();
  const setFen=async value=>{board.setAttribute('fen',value);await test.tick();await sleep()};
  const fen=i=>setFen(FEN[i]);
  const save=async(move='g1f3')=>{test.savedInput.value=move;test.savedForm.onsubmit({preventDefault(){}});await sleep()};
  const queue=async move=>{test.regularInput.value=move;test.regularForm.onsubmit({preventDefault(){}});await sleep()};
  const arrows=()=>board.querySelector('svg.bot-overlay')?.children.filter(el=>el.tagName==='line')??[];
  return {test,calls,location,document,fen,setFen,save,queue,eventHandlers,board:()=>board,hold:()=>hold=true,release:()=>{hold=false;held()},
    replace:(i,id='')=>{board=new Element('wc-chess-board');html.replaceChildren(board);board.setAttribute('orientation',orientation);board.setAttribute('fen',FEN[i]??i);board.dataset.gameId=id},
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
  const session=memory();
  const main=await fixture({session});await main.save();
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
    const offsite=await fixture({pathname});assert.equal(offsite.test.tick,undefined);assert.equal(offsite.calls.length,0);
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
  console.log('Hiraku iOS: red persistent queue and manual consumption, ordinary arrows, exact Play Bots guard, negotiated Maia/DSC, and verified history: PASS');
})().catch(err=>{console.error(err);process.exitCode=1});
