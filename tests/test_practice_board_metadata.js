const assert=require('node:assert/strict'),fs=require('node:fs');
const s=fs.readFileSync('hiraku.user.js','utf8');
const range=(a,b)=>s.slice(s.indexOf(a),s.indexOf(b,s.indexOf(a)+1));
let ply=0;
const document={querySelectorAll:()=>Array.from({length:ply}),querySelector:()=>null};
const helper=range('  const square =','  let previous;');
const parse=range('  function parsePosition(','  function updateSession(');
const api=new Function('document','color',`const FILES='abcdefgh';let previous=null,plan=null;const opp=s=>s==='w'?'b':'w';${helper}\n${parse}\n return {parsePosition,reset:()=>previous=null}`)(document,()=>null);
function board(fen){
 const [layout,turn]=fen.split(' ');const tiles=[];
 layout.split('/').forEach((row,r)=>{let f=0;for(const p of row){if(/[1-8]/.test(p)){f+=+p;continue;}tiles.push({className:(p===p.toUpperCase()?'w':'b')+p.toLowerCase(),closest:()=>({className:'square-'+(f+1)+(8-r)})});let t=tiles.at(-1);const square='square-'+(f+1)+(8-r);t.closest=()=>({className:square});f++;}});
 return {dataset:{turn},getAttribute:()=>turn,querySelectorAll:()=>tiles};
}
const start='rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const e4='rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1';
const e5='rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2';
const nf3='rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2';
assert.equal(api.parsePosition(board(start),'x',null).fen,start);
ply=1;assert.equal(api.parsePosition(board(e4),'x',e4.split(' ').slice(0,2).join(' ')).fen,e4);
ply=3;assert.equal(api.parsePosition(board(nf3),'x',null),undefined);
assert.equal(api.parsePosition(board(nf3),'x',nf3).fen,nf3);
api.reset();ply=2;assert.equal(api.parsePosition(board(e5),'x',e5.split(' ').slice(0,2).join(' ')),undefined);
api.reset();ply=0;assert.equal(api.parsePosition(board(start),'x',start).fen,start);
ply=2;assert.equal(api.parsePosition(board(e5),'x',null),undefined);
console.log('PASS exact start, partial metadata one legal observed move, missed board updates rejected, exact recovery');
