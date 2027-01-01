// Isolated pure-function test of the actual Play Bots request payload; no web requests.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const src = fs.readFileSync(require('node:path').join(__dirname, '../hiraku.user.js'),'utf8');
const extract = (start, end) => src.slice(src.indexOf(start), src.indexOf(end, src.indexOf(start)+1));
const remaining = extract('  function remaining(side){','  // Remember observed moves only.');
const moveBody = extract('  function moveBody(snap,personality){','  function snapshot(){');
assert(remaining.includes('getClientRects') && moveBody.includes('clock_ms:remaining'));
let visible = [];
const document = {querySelectorAll:()=>visible};
const color = ()=>null, opp = s=>s==='w'?'b':'w', openingMemory = ()=>undefined;
const settings={mode:'bullet'}, profiles={tal:{target:2720},hiraku:{target:3200}};
const f=new Function('document','color','opp','openingMemory','settings','profiles',remaining+moveBody+';return moveBody;')(document,color,opp,openingMemory,settings,profiles);
const clock=(team,text,shown=true)=>({dataset:{clockColor:team},getClientRects:()=>shown?[{}]:[],querySelector:()=>null,textContent:text});
const snap={side:'w',state:{fen:'fixture',trail:[]}};
for(const mode of ['bullet','rapid'])for(const persona of ['tal','hiraku']){
 settings.mode=mode;visible=[clock('white','0:00'),clock('black','12:34')];snap.side='w';let b=f(snap,persona);
 assert.equal(b.time_control,mode);assert.equal(b.clock_ms,0);assert.equal(b.opponent_clock_ms,754000);
 assert.equal(b.initial_clock_ms,undefined);assert.equal(b.increment_ms,undefined);
 snap.side='b';b=f(snap,persona);assert.equal(b.clock_ms,754000);assert.equal(b.opponent_clock_ms,0);
 visible=[clock('white','0:00'),clock('black','12:34',false)];snap.side='w';b=f(snap,persona);assert.equal(b.clock_ms,0);assert.equal(b.opponent_clock_ms,undefined);
 visible=[];b=f(snap,persona);assert.equal(b.clock_ms,undefined);assert.equal(b.opponent_clock_ms,undefined);
}
console.log('Play Bots clocks: both profiles, modes, sides, zero, hidden/missing passed');
