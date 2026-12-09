const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

const file = __dirname+'/tal-v10.user.js';
const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1';
const E5 = 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2';

function harness(fetcher = async () => ({ok:true, json:async () => ({api_version:'10.0.0',modes:{bullet:{},blitz:{},rapid:{},classical:{}}})})) {
  const elements = new Map(), intervals = new Set(), timeouts = new Set();
  let serial = 0;
  class Element {
    constructor() { this.style = {}; this.className = ''; this.textContent = ''; this.handlers = {}; this.disabled = false;
      this.classList = {contains:() => false}; }
    appendChild() {} remove() { this.removed = true; } replaceChildren() {} setAttribute() {}
    getAttribute(name) { return name === 'fen' ? this.fen : null; }
    querySelector(selector) { if (!elements.has(selector)) elements.set(selector, new Element()); return elements.get(selector); }
    querySelectorAll() { return []; }
    addEventListener(name, fn) { this.handlers[name] = fn; } removeEventListener() {}
    getBoundingClientRect() { return {left:0,top:0,width:320,height:320}; }
  }
  const board = new Element(); board.fen = START;
  const document = {documentElement:new Element(), body:new Element(),
    createElement:() => new Element(),createElementNS:() => new Element(),
    querySelectorAll:(selector) => selector === 'wc-chess-board, chess-board' ? [board] : []};
  const context = {document, location:{pathname:'/analysis'}, localStorage:{getItem:() => null, setItem() {}},
    innerWidth:390,innerHeight:800,addEventListener() {},removeEventListener() {},
    setInterval(fn) { const id = ++serial; intervals.add(id); return id; }, clearInterval(id) { intervals.delete(id); },
    setTimeout(fn) { const id = ++serial; timeouts.add(id); return id; }, clearTimeout(id) { timeouts.delete(id); },
    fetch:fetcher, AbortController, console};
  context.window = context;
  let source = fs.readFileSync(file, 'utf8').replace("const API_KEY = '';", "const API_KEY = 'test-key-not-a-secret';");
  source = source.replace('  const timer = setInterval(tick, 600);', `
    window.testAPI = {validFen,canonicalFen,advanceFen,parseFen,legalMoves,attacked,resolveUci,trackDirect,readPosition,
      analyze,invalidate,tick,dispose,paint,
      selectMode(value) { mode=value; invalidate(); },
      setLast(value) { last=value; },
      state() { return {last,busy,retryAt,bestMove,tracked}; }};
    const timer = setInterval(tick, 600);`);
  vm.createContext(context); vm.runInContext(source, context);
  return {api:context.testAPI, elements, board, intervals, timeouts, context};
}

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
  assert.equal(h.elements.get('.mg-mv').textContent,'offline');
  h.api.dispose();
  assert.equal(h.intervals.size,0);
  assert.equal(h.timeouts.size,0);
});

test('public template does not embed an API credential', () => {
  assert.match(fs.readFileSync(file,'utf8'), /const API_KEY = '';/);
});
