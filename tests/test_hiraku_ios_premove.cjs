// Run with node; exercise the real userscript in a minimal, offline DOM fixture.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../hiraku-ios.user.js'), 'utf8');
const end = '  syncKey();\n  loop();\n})();';
assert.ok(source.includes(end));
const instrumented = source.replace(end, `  Object.assign(test, {tick, gear, savedForm, savedInput, savedClear, subtitle, moveLabel, snapshot, genMoves, uci});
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
  contains(el){return this===el||this.children.some(c=>c.contains(el))}
  querySelector(sel){return this.children.find(x=>sel==='svg.bot-overlay'?x.className==='bot-overlay':x.tagName===sel)||null}
  querySelectorAll(){return []}
  closest(){return null}
  getBoundingClientRect(){return {width:360,height:360}}
  setCustomValidity(){}
  reportValidity(){}
  showModal(){this.open=true}
  close(){this.open=false}
}
const memory=()=>{const m=new Map();return {getItem:k=>m.get(k)??null,setItem:(k,v)=>m.set(k,v),removeItem:k=>m.delete(k)}};
const sleep=()=>new Promise(resolve=>setImmediate(resolve));
async function fixture({allowKey=true, session=memory(), pathname='/play/computer', gameId='',
                        initialFen=FEN[0], mode='bullet', historyCap, historyAck=true, chooseLegal=false}={}) {
  html=new Element('html');let board=new Element('wc-chess-board');html.append(board);
  board.setAttribute('orientation','white');board.setAttribute('fen',initialFen);board.dataset.gameId=gameId;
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
    fetch:async(url,opts)=>{
      if(url.endsWith('/health'))return response({ok:true, selector:'maia-native-v1',uses_stockfish:false,history_max_plies:historyCap});
      assert.ok(url.endsWith('/move'));assert.equal(opts.headers['X-Move-Key'],'fixture-key');
      const body=JSON.parse(opts.body);calls.push(body);
      if(hold)await new Promise(resolve=>held=resolve);
      const state=chooseLegal?test.snapshot()?.state:null;
      const legal=state?test.genMoves(state)[0]:null;
      const result={selector:'profiles-v2',src:'maia',personality:body.personality,
        model:body.personality==='tal'?'tal.half.pt':'hikaru.half.pt',
        style_version:'tuned-v1',uci:legal?test.uci(legal):'e1f1',backend_selector:'maia-native-v1',
        uses_stockfish:false,search_calls:0,mode:body.mode};
      if(historyCap>0&&historyAck)result.history_plies=body.history?.moves.length??0;
      return response(result);
    }
  });
  await test.ready;await sleep();
  const setFen=async value=>{board.setAttribute('fen',value);await test.tick();await sleep()};
  const fen=i=>setFen(FEN[i]);
  const save=async()=>{test.savedInput.value='g1f3';test.savedForm.onsubmit({preventDefault(){}});await sleep()};
  return {test,calls,location,document,fen,setFen,save,eventHandlers,board:()=>board,hold:()=>hold=true,release:()=>held(),
    replace:(i,id='')=>{board=new Element('wc-chess-board');html.replaceChildren(board);board.setAttribute('orientation','white');board.setAttribute('fen',FEN[i]??i);board.dataset.gameId=id},
    arrow:()=>board.querySelector('svg.bot-overlay')?.querySelector('line')||undefined,
    caption:()=>test.subtitle.textContent};
}
(async()=>{
  const session=memory();
  const main=await fixture({session});await main.save();
  assert.ok(main.arrow()?.getAttribute('stroke-dasharray'));assert.equal(main.calls.length,0);
  main.board().dataset.gameId='current-practice';
  await main.fen(1);assert.ok(main.arrow());assert.equal(main.arrow().getAttribute('stroke-dasharray'),null);
  assert.equal(main.caption(),'Saved · play it manually');assert.equal(main.calls.length,0);
  await main.fen(2);assert.match(main.caption(),/Saved line blocked/);assert.equal(main.calls.length,1);
  assert.equal(main.calls[0].fen,FEN[2]);assert.equal(main.calls[0].mode,'raw');assert.equal(main.calls[0].personality,'hiraku');
  await main.fen(3);assert.equal(main.caption(),'Saved · play it manually');assert.equal(main.calls.length,1);
  let reload=await fixture({session,gameId:'current-practice',allowKey:false});
  assert.ok(reload.arrow()?.getAttribute('stroke-dasharray'));
  await reload.fen(1);assert.equal(reload.caption(),'Saved · play it manually');
  await reload.fen(2);assert.equal(reload.test.moveLabel.textContent,'Arrow blocked');assert.equal(reload.arrow(),undefined);
  await reload.fen(4);assert.equal(reload.test.savedInput.value,'');assert.equal(reload.arrow(),undefined);
  const swap=await fixture({gameId:'same',allowKey:false});await swap.save();swap.replace(1,'same');await swap.test.tick();
  assert.equal(swap.caption(),'Saved · play it manually');swap.replace(0,'new');await swap.test.tick();assert.equal(swap.arrow(),undefined);
  const stale=await fixture();stale.hold();stale.board().setAttribute('fen',FEN[2]);const pending=stale.test.tick();await sleep();
  assert.equal(stale.calls.length,1);stale.document.hidden=true;stale.eventHandlers.visibilitychange();stale.release();await pending;
  assert.equal(stale.arrow(),undefined);stale.location.pathname='/play/online';await stale.test.tick();assert.equal(stale.calls.length,1);
  const offsite=await fixture({pathname:'/play/online'});assert.equal(offsite.test.tick,undefined);assert.equal(offsite.calls.length,0);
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
  console.log('Hiraku iOS: saved arrows, stale guards, legacy API, bounded history (Bullet/Rapid, castling and en passant), history mismatch: PASS');
})().catch(err=>{console.error(err);process.exitCode=1});
