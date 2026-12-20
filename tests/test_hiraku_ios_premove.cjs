// Run with node; exercise the real userscript in a minimal, offline DOM fixture.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../hiraku-ios.user.js'), 'utf8');
const end = '  syncKey();\n  loop();\n})();';
assert.ok(source.includes(end));
const instrumented = source.replace(end, `  Object.assign(test, {tick, gear, savedForm, savedInput, savedClear, subtitle, moveLabel});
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
async function fixture({allowKey=true, session=memory(), pathname='/play/computer', gameId=''}={}) {
  html=new Element('html');let board=new Element('wc-chess-board');html.append(board);
  board.setAttribute('orientation','white');board.setAttribute('fen',FEN[0]);board.dataset.gameId=gameId;
  const localStorage=memory(), test={}, calls=[], eventHandlers={};let held, hold=false;
  localStorage.setItem('hk_mode','bullet');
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
      if(url.endsWith('/health'))return response({ok:true, selector:'maia-native-v1',uses_stockfish:false});
      assert.ok(url.endsWith('/move'));assert.equal(opts.headers['X-Move-Key'],'fixture-key');
      const body=JSON.parse(opts.body);calls.push(body);
      if(hold)await new Promise(resolve=>held=resolve);
      return response({selector:'profiles-v2',src:'maia',personality:body.personality,model:'hikaru.half.pt',
        style_version:'tuned-v1',uci:'e1f1',backend_selector:'maia-native-v1',uses_stockfish:false,search_calls:0,mode:body.mode});
    }
  });
  await test.ready;await sleep();
  const fen=async i=>{board.setAttribute('fen',FEN[i]);await test.tick();await sleep()};
  const save=async()=>{test.savedInput.value='g1f3';test.savedForm.onsubmit({preventDefault(){}});await sleep()};
  return {test,calls,location,document,fen,save,eventHandlers,board:()=>board,hold:()=>hold=true,release:()=>held(),
    replace:(i,id='')=>{board=new Element('wc-chess-board');html.replaceChildren(board);board.setAttribute('orientation','white');board.setAttribute('fen',FEN[i]);board.dataset.gameId=id},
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
  console.log('Hiraku iOS 5.3.2: local arrow, blocked/recovery, native raw routing, game hydration/reload/reset, hidden and Play Bots guard: PASS');
})().catch(err=>{console.error(err);process.exitCode=1});
