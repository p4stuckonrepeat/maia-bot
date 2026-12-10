const fs=require('node:fs'),vm=require('node:vm'),test=require('node:test'),assert=require('node:assert/strict');
let prefix=fs.readFileSync('extensions/test-tal-v10.cjs','utf8').split("\ntest('")[0];
const ctx={require,process,console,AbortController,__dirname:process.cwd()+'/extensions'};
vm.createContext(ctx);
vm.runInContext(prefix+';globalThis.makeHarness=harness;globalThis.startFen=START;globalThis.afterE4=E4;',ctx);
function setup(){return ctx.makeHarness();}
test('DOM FEN remains usable when page-owned properties are absent',()=>{
 const h=setup();delete h.board.fen;h.board.getAttribute=n=>n==='fen'?ctx.startFen:null;
 assert.equal(h.api.readPosition().fen,ctx.startFen);
});
test('unavailable page-owned getters cannot prevent DOM FEN fallback',()=>{
 const h=setup();delete h.board.fen;h.board.getAttribute=n=>n==='fen'?ctx.startFen:null;
 Object.defineProperty(h.board,'game',{get(){throw Error('page-owned object unavailable')}});
 assert.equal(h.api.readPosition().fen,ctx.startFen);
});
test('page-owned provider getters are read only once',()=>{
 const h=setup();let reads=0;
 Object.defineProperty(h.board,'game',{get(){reads++;return {getFEN:()=>ctx.startFen}}});
 assert.equal(h.api.readPosition().fen,ctx.startFen);assert.equal(reads,1);
});
test('unavailable model properties never manufacture missing board metadata',()=>{
 const h=setup();delete h.board.fen;h.board.getAttribute=()=>null;
 assert.equal(h.api.readPosition(),null);
});
test('DOM FEN transitions preserve causal move history',()=>{
 const h=setup();delete h.board.fen;let fen=ctx.startFen;h.board.getAttribute=n=>n==='fen'?fen:null;
 h.api.readPosition();fen=ctx.afterE4;
 assert.deepEqual(Array.from(h.api.readPosition().moves),['e2e4']);
});
test('public source never contains a configured private API key',()=>assert.match(fs.readFileSync('extensions/tal-v11.user.js','utf8'),/const API_KEY = '';/));
