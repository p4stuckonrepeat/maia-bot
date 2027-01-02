const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path'),{execFileSync}=require('node:child_process');
const src=execFileSync('unzip',['-p',path.join(__dirname,'../downloads/Toby-Alter-Ego-6.13.0-Chrome.zip'),'content.js'],{encoding:'utf8'});
const candidate=true;
function between(a,b){const i=src.indexOf(a),j=src.indexOf(b,i);assert(i>=0&&j>i,a);return src.slice(i,j)}
const parse=between('  function parsePosition(','  function updateSession(');
const body=between('  function moveBody(','  function snapshot(');
const helper=between('  const square =','  let previous;');
const make=new Function('document','color','openingMemory','remaining','settings','profiles',`const FILES='abcdefgh';let previous=null,plan=null;const opp=s=>s==='w'?'b':'w';${helper}\n${parse}\n${body}\nreturn {parsePosition,moveBody,reset:()=>previous=null}`);
const doc={querySelectorAll:()=>[],querySelector:()=>null};
const settings={mode:'bullet'};
const profiles={tal:{target:2720},hiraku:{target:3200}};
const api=make(doc,()=>null,()=>undefined,()=>40000,settings,profiles);
const parseState=fen=>api.parsePosition({},'fixture',fen);
function payload(state,profile){settings.mode=profile==='tal'?'rapid':'bullet';return api.moveBody({state,side:state.side},profile)}
const fixtures=JSON.parse(fs.readFileSync(__dirname+'/chrome_ep_fixtures.json','utf8'));
const outputs=[];
for(const fixture of fixtures){
  api.reset();for(const f of fixture.trail)parseState(f);
  const a=parseState(fixture.raw);
  assert.equal(a.trail.length,fixture.trail.length);
  const b=parseState(fixture.canonical);
  assert.equal(b.fen,fixture.canonical);
  assert.equal(b.trail.length,candidate?fixture.trail.length:0);
  const profile=fixture.side==='w'?'tal':'hiraku';
  const after=payload(b,profile);
  assert.equal(after.extension_policy,'chrome-ideas-1');
  assert.equal(after.side,fixture.side);
  outputs.push({...fixture,before:payload(a,profile),after});
  // Repeated same-ply raw/canonical changes do not append duplicate positions.
  const c=parseState(fixture.raw),d=parseState(fixture.canonical);
  assert.equal(c.trail.length,candidate?fixture.trail.length:0);
  assert.equal(d.trail.length,candidate?fixture.trail.length:0);
  assert.equal(d.trail.filter(f=>f===fixture.raw||f===fixture.canonical).length,0);
  // A contradictory non-dash target square is not a spelling change.
  api.reset();for(const f of fixture.trail)parseState(f);
  parseState(fixture.raw);
  const conflict=fixture.raw.split(' ');
  conflict[3]=(conflict[3][0]==='a'?'b':'a')+conflict[3][1];
  assert.equal(parseState(conflict.join(' ')).trail.length,0);
  // Different castling rights at same ply never carry history.
  api.reset();for(const f of fixture.trail)parseState(f);
  parseState(fixture.raw);
  const castle=fixture.raw.split(' ');castle[2]=castle[2]==='-'?'K':'-';
  assert.equal(parseState(castle.join(' ')).trail.length,0);
  api.reset();for(const f of fixture.trail)parseState(f);
  parseState(fixture.raw);
  // Major board metadata changes at same ply never carry history.
  const bits=fixture.canonical.split(' ');bits[4]='1';
  const bad=parseState(bits.join(' '));assert.equal(bad.trail.length,0);
  console.log(fixture.name,fixture.side,'EP spelling, prior plies',a.trail.length,'fresh payload',after.observed_positions.length);
}
for (const fixture of [
 {name:'legal EP',before:'4k3/3p4/8/4P3/8/8/8/4K3 b - - 0 1',raw:'4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2',canonical:'4k3/8/8/3pP3/8/8/8/4K3 w - - 0 2',expectNative:false},
 {name:'pinned EP',before:'k3r3/3p4/8/4P3/8/8/8/4K3 b - - 0 1',raw:'k3r3/8/8/3pP3/8/8/8/4K3 w - d6 0 2',canonical:'k3r3/8/8/3pP3/8/8/8/4K3 w - - 0 2',expectNative:true}
]){
 api.reset();parseState(fixture.before);
 const raw=parseState(fixture.raw);assert.equal(raw.trail.length,1);
 const corrected=parseState(fixture.canonical);assert.equal(corrected.trail.length,candidate?1:0);
 assert.equal(corrected.fen,fixture.canonical);assert.equal(raw.fen,fixture.raw);
 outputs.push({...fixture,before:payload(raw,'tal'),after:payload(corrected,'tal')});
}
console.log('PASS generated Chrome browser payload and raw metadata preservation; no network calls');
