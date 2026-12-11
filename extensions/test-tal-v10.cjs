const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

const file = process.env.TAL10_SCRIPT || __dirname+'/tal-v10.user.js';
const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1';
const E5 = 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2';

function harness(fetcher = async () => ({ok:true, json:async () => ({api_version:'10.0.0',modes:{bullet:{},blitz:{},rapid:{},classical:{}}})}), options = {}) {
  const elements = new Map(), intervals = new Set(), timeouts = new Set();
  let serial = 0;
  class Element {
    constructor() { this.style = {}; this.className = ''; this.textContent = ''; this.handlers = {}; this.disabled = false;
      this.classList = {contains:() => false}; }
    appendChild() {} remove() { this.removed = true; } replaceChildren() {} setAttribute() {}
    getAttribute(name) { return name === 'fen' ? this.fen : null; }
    querySelector(selector) { if (!elements.has(selector)) elements.set(selector, new Element()); return elements.get(selector); }
    querySelectorAll() { return []; }
    focus() {} contains() { return false; }
    addEventListener(name, fn) { this.handlers[name] = fn; } removeEventListener() {}
    getBoundingClientRect() { return {left:0,top:0,width:320,height:320}; }
  }
  const board = new Element(); board.fen = START;
  const document = {documentElement:new Element(), body:new Element(),
    createElement:() => new Element(),createElementNS:() => new Element(),addEventListener() {},removeEventListener() {},
    querySelectorAll:(selector) => selector === 'wc-chess-board, chess-board' ? [board] : []};
  const context = {document, location:{pathname:'/analysis'}, localStorage:{getItem:() => null, setItem() {}},
    innerWidth:390,innerHeight:800,addEventListener() {},removeEventListener() {},
    setInterval(fn) { const id = ++serial; intervals.add(id); return id; }, clearInterval(id) { intervals.delete(id); },
    setTimeout(fn) { const id = ++serial; timeouts.add(id); return id; }, clearTimeout(id) { timeouts.delete(id); },
    fetch:fetcher, AbortController, console};
  context.window = context;
  let source = fs.readFileSync(file, 'utf8');
  if (options.key !== false) source = source.replace("const API_KEY = '';", "const API_KEY = 'test-key-not-a-secret';");
  if (!options.book) source = source.replace(/\/\*<tal-book>\*\/[\s\S]*?\/\*<\/tal-book>\*\//, '/*<tal-book>*/ {}; /*</tal-book>*/');
  source = source.replace(/  const timer = setInterval\((?:tick, 600|pollTick, 100)\);/, `
    window.testAPI = {validFen,canonicalFen,advanceFen,parseFen,legalMoves,attacked,resolveUci,trackDirect,readPosition,
      localFastResult,localBookMove,playableFen,uciOf,
      ...(typeof prepareConditionalReplies === 'function' ? {prepareConditionalReplies,conditionalReply,stateKey} : {}),
      analyze,invalidate,tick,dispose,paint,
      selectMode(value) { mode=value; invalidate(); },
      setLast(value) { last=value; },
      state() { return {last,busy,retryAt,bestMove,tracked,gameSeed}; }};
    const timer = setInterval(tick, 600);`);
  vm.createContext(context); vm.runInContext(source, context);
  return {api:context.testAPI, elements, board, intervals, timeouts, context};
}

test('v11 conditional Bullet replies verify the complete history and require no request', {skip:!process.env.TAL11_TEST}, async () => {
  let requests = 0;
  const h = harness(async () => { requests++; throw Error('unexpected network request'); });
  h.api.selectMode('bullet'); h.context.Date = {now:() => 1000};
  const root = '8/8/8/8/8/2k5/7r/K7 w - - 0 1';
  const state = {fen:root,rootFen:root,moves:[],repertoire_seed:'fixture_seed_123456'};
  assert.ok(h.api.prepareConditionalReplies(state,{uci:'a1b1'}) > 0);
  const first = h.api.advanceFen(root,h.api.resolveUci(root,'a1b1'));
  const fen = h.api.advanceFen(first,h.api.resolveUci(first,'h2h1'));
  const future = {...state,fen,moves:['a1b1','h2h1']};
  const key = h.api.stateKey(future); h.api.setLast(key);
  await h.api.analyze(future,key);
  assert.equal(requests,0);
  assert.equal(h.elements.get('.mg-ev').textContent,'Instant');
  assert.equal(h.api.uciOf(h.api.state().bestMove),'b1a2');
  assert.equal(h.board.fen,START); // Suggestions do not execute moves.
});

test('v11 rejects stale conditional replies after a different move, clock metadata, or mode', {skip:!process.env.TAL11_TEST}, () => {
  const h = harness(); h.api.selectMode('bullet'); h.context.Date = {now:() => 1000};
  const root = '8/8/8/8/8/2k5/7r/K7 w - - 0 1';
  const state = {fen:root,rootFen:root,moves:[],repertoire_seed:'fixture_seed_123456'};
  const first = h.api.advanceFen(root,h.api.resolveUci(root,'a1b1'));
  const good = {...state,fen:h.api.advanceFen(first,h.api.resolveUci(first,'h2h1')),moves:['a1b1','h2h1']};
  h.api.prepareConditionalReplies(state,{uci:'a1b1'});
  const wrong = {...state,fen:h.api.advanceFen(first,h.api.resolveUci(first,'h2h3')),moves:['a1b1','h2h3']};
  assert.equal(h.api.conditionalReply(wrong),null);
  assert.equal(h.api.conditionalReply(good),null);
  h.api.prepareConditionalReplies(state,{uci:'a1b1'});
  const parts = good.fen.split(' '); parts[4] = '99';
  assert.equal(h.api.conditionalReply({...good,fen:parts.join(' ')}),null);
  h.api.prepareConditionalReplies(state,{uci:'a1b1'});
  h.api.selectMode('rapid');
  assert.equal(h.api.conditionalReply(good),null);
  assert.equal(h.api.prepareConditionalReplies(state,{uci:'a1b1'}),0);
});

test('full FEN is required; incomplete metadata is never invented', () => {
  const h = harness();
  assert.equal(h.api.validFen(START), true);
  assert.equal(h.api.validFen(START.split(' ').slice(0,4).join(' ')), false);
  assert.equal(h.api.validFen('8/8/8/8/8/8/8/8 w - - 0 1'), false);
  h.board.fen = '8/8/8/8/8/8/8/8';
  assert.equal(h.api.readPosition(), null);
});

test('pawn attack directions and absent castling rooks are checked', () => {
  const h = harness(), pos = h.api.parseFen('4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1');
  assert.equal(h.api.attacked(pos.sq, 27, true), true);
  assert.equal(h.api.attacked(pos.sq, 36, false), true);
  assert.equal(h.api.attacked(pos.sq, 28, true), false);
  const b = h.api.parseFen('4k3/8/8/8/8/8/8/4K3 w KQ - 0 1');
  assert.equal(h.api.legalMoves(b).some(m => m.castle), false);
});

test('FEN transitions preserve counters, castling rights, en passant and promotion', () => {
  const h = harness();
  assert.equal(h.api.advanceFen(START, h.api.resolveUci(START, 'e2e4')), E4);
  assert.equal(h.api.advanceFen(E4, h.api.resolveUci(E4, 'e7e5')), E5);
  const castle = 'r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 8 20';
  assert.equal(h.api.advanceFen(castle, h.api.resolveUci(castle, 'e1g1')), 'r3k2r/8/8/8/8/8/8/R4RK1 b kq - 9 20');
  const ep = '4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 12';
  assert.equal(h.api.advanceFen(ep, h.api.resolveUci(ep, 'e5d6')), '4k3/8/3P4/8/8/8/8/4K3 b - - 0 12');
  const promote = '7k/P7/8/8/8/8/8/7K w - - 2 50';
  assert.equal(h.api.advanceFen(promote, h.api.resolveUci(promote, 'a7a8n')), 'N6k/8/8/8/8/8/8/7K b - - 0 50');
});

test('history follows positions forward and backward without accumulating moves twice', () => {
  const h = harness();
  h.api.trackDirect(START); h.api.trackDirect(E4);
  const current = h.api.trackDirect(E5);
  assert.deepEqual(Array.from(current.moves), ['e2e4','e7e5']);
  assert.equal(h.api.trackDirect(E4).moves.length, 1);
  assert.equal(h.api.trackDirect(E5).moves.length, 2);
});

test('request sends selected mode, initial FEN, causal history and expected current FEN', async () => {
  const calls = [];
  const h = harness(async (url, options) => {
    calls.push({url,options});
    if (url.endsWith('/health')) return {ok:true,json:async () => ({api_version:'10.0.0',modes:{blitz:{}}})};
    return {ok:true,json:async () => ({fen:E4,best:'e5',uci:'e7e5',api_version:'10.0.0'})};
  });
  h.api.trackDirect(START); const state = h.api.trackDirect(E4);
  h.api.selectMode('blitz'); h.api.setLast('test');
  await h.api.analyze(state,'test');
  assert.deepEqual(JSON.parse(calls.at(-1).options.body), {fen:START,moves:['e2e4'],expected_fen:E4,mode:'blitz'});
  assert.equal(h.elements.get('.mg-mv').textContent, 'e5');
});

test('late JSON response from an old position cannot overwrite the current arrow', async () => {
  let resolveFirst;
  const h = harness(async (url, options) => {
    if (url.endsWith('/health')) return {ok:true,json:async () => ({api_version:'10.0.0',modes:{rapid:{}}})};
    const body = JSON.parse(options.body);
    if (body.expected_fen === START) return {ok:true,json:() => new Promise(resolve => {resolveFirst=resolve;})};
    return {ok:true,json:async () => ({fen:E4,best:'e5',uci:'e7e5',api_version:'10.0.0'})};
  });
  h.api.setLast('first');
  const first = h.api.analyze({rootFen:START,moves:[],fen:START},'first');
  for (let i=0;i<10 && !resolveFirst;i++) await new Promise(setImmediate);
  assert.equal(typeof resolveFirst, 'function');
  h.api.setLast('second');
  await h.api.analyze({rootFen:START,moves:['e2e4'],fen:E4},'second');
  resolveFirst({fen:START,best:'e4',uci:'e2e4',api_version:'10.0.0'});
  await first;
  assert.equal(h.elements.get('.mg-mv').textContent, 'e5');
  assert.equal(h.api.state().bestMove.from, 12);
});

test('transient failures schedule a retry and closing removes timers', async () => {
  const h = harness(async () => { throw new Error('network'); });
  h.api.setLast('a');
  await h.api.analyze({rootFen:START,moves:[],fen:START},'a');
  assert.equal(h.api.state().busy, false);
  assert.ok(Number.isFinite(h.api.state().retryAt));
  assert.equal(h.elements.get('.mg-mv').textContent,'Offline');
  h.api.dispose();
  assert.equal(h.intervals.size,0);
  assert.equal(h.timeouts.size,0);
});

test('public template does not embed an API credential', () => {
  assert.match(fs.readFileSync(file,'utf8'), /const API_KEY = '';/);
});

test('packaged book answers locally without health, authentication or analysis requests', async () => {
  assert.ok(process.env.TAL10_SCRIPT, 'build the standalone script and set TAL10_SCRIPT');
  let requests = 0;
  const h = harness(async () => { requests++; throw new Error('must stay offline'); }, {book:true,key:false});
  const state = {rootFen:START,moves:[],fen:START};
  h.api.setLast('book');
  await h.api.analyze(state,'book');
  assert.equal(requests,0);
  assert.equal(h.elements.get('.mg-ev').textContent,/@name\s+(?:Tal v1[2345]|MaiaBot v16)\b/.test(fs.readFileSync(file,'utf8')) ? 'Play' : 'Book');
  const first = h.api.localFastResult(state);
  assert.equal(first.source,'BOOK_TAL_LOCAL');
  assert.ok(['e2e4','d2d4','g1f3','c2c4'].includes(first.uci));
  assert.equal(h.api.localFastResult(state).uci,first.uci);
  assert.equal(h.api.localBookMove({...state,fen:START.replace('0 1','0 13')},h.api.legalMoves(h.api.parseFen(START))),null);
});

test('sole legal move and mate in one are local even without a book', async () => {
  let requests = 0;
  const h = harness(async () => { requests++; throw new Error('must stay offline'); });
  for (const [fen,source] of [
    ['8/8/8/8/8/1k6/r7/K7 w - - 0 1','FORCED_LOCAL'],
    ['rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2','MATE_IN_ONE_LOCAL']]) {
    const state = {rootFen:fen,moves:[],fen};
    const data = h.api.localFastResult(state);
    assert.ok(data,fen); assert.equal(data.source,source);
    h.api.setLast(fen); await h.api.analyze(state,fen);
  }
  assert.equal(requests,0);
});

test('local shortcuts reject invalid metadata and defer ambiguous draw states', () => {
  const h = harness();
  for (const fen of ['7k/8/8/8/8/8/r7/K7 w KQ - 0 1',
                     '7k/8/8/8/8/8/r7/K7 w - - 100 52',
                     '7k/8/8/8/8/8/8/K7 w - - 0 1']) {
    assert.equal(h.api.localFastResult({rootFen:fen,moves:[],fen}),null);
  }
});

test('local legal moves and tactical shortcuts agree with python-chess', () => {
  assert.ok(process.env.TAL10_AUDIT, 'generate the audit fixtures and set TAL10_AUDIT');
  const records = JSON.parse(fs.readFileSync(process.env.TAL10_AUDIT,'utf8'));
  const h = harness(undefined,{book:true});
  for (const r of records) {
    const local = Array.from(h.api.legalMoves(h.api.parseFen(r.fen)),h.api.uciOf).sort();
    assert.deepEqual(local,r.legal,'legal set differs at '+r.fen);
    const state={rootFen:r.initial_fen,moves:r.moves,fen:r.fen,repertoire_seed:r.repertoire_seed};
    assert.equal(h.api.localBookMove(state,h.api.legalMoves(h.api.parseFen(r.fen))),r.book_choice,'server/client book mismatch at '+r.fen);
    const d = h.api.localFastResult(state);
    if (!d) continue;
    if (r.automatic_terminal) assert.equal(d.uci,null,'move after terminal position');
    if (d.uci) assert.ok(r.legal.includes(d.uci),'illegal fast move at '+r.fen);
    if (d.source === 'FORCED_LOCAL') assert.equal(r.legal.length,1);
    if (d.source === 'MATE_IN_ONE_LOCAL') assert.ok(r.mates.includes(d.uci),'false mate at '+r.fen);
  }
});

test('local fast-path latency diagnostic', () => {
  const h = harness(undefined,{book:true});
  const {performance} = require('node:perf_hooks');
  const samples = {};
  for (const [name,fen] of [['book',START],
     ['forced','8/8/8/8/8/1k6/r7/K7 w - - 0 1'],
     ['mate','rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2']]) {
    const elapsed = [];
    const state = {rootFen:fen,moves:[],fen};
    for (let i=0;i<100;i++) {
      const start = performance.now();
      assert.ok(h.api.localFastResult(state));
      elapsed.push(performance.now()-start);
    }
    elapsed.sort((a,b) => a-b);
    samples[name] = {samples:elapsed.length,p50_ms:elapsed[49],p95_ms:elapsed[94],max_ms:elapsed.at(-1)};
  }
  if (process.env.TAL10_LATENCY_OUT) fs.writeFileSync(process.env.TAL10_LATENCY_OUT,JSON.stringify(samples,null,2));
  console.log('LOCAL_LATENCY '+JSON.stringify(samples));
});

test('opening seed is stable within a game, separate across games and never sent as a page identifier', () => {
  const h=harness(undefined,{book:true});
  h.api.tick();
  const first=h.api.state().gameSeed, firstMove=h.elements.get('.mg-mv').textContent;
  assert.match(first,/^[a-f0-9]{32}$/);
  h.api.tick();
  assert.equal(h.api.state().gameSeed,first);
  assert.equal(h.elements.get('.mg-mv').textContent,firstMove);
  h.api.selectMode('blitz');h.api.tick();
  assert.equal(h.api.state().gameSeed,first);
  h.board.gameId='987654321';h.api.tick();
  assert.notEqual(h.api.state().gameSeed,first);
  const second=h.api.state().gameSeed;
  h.context.location.pathname='/analysis/game/live/987654321';h.api.tick();
  assert.equal(h.api.state().gameSeed,second);
  const other=harness(undefined,{book:true});other.api.tick();
  assert.notEqual(other.api.state().gameSeed,first);
});
