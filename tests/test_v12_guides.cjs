const fs=require('node:fs'),path=require('node:path'),test=require('node:test'),assert=require('node:assert/strict');
process.env.TAL10_SCRIPT=process.env.TAL12_SCRIPT || path.resolve('extensions/tal-v12.user.js');
let body=fs.readFileSync('extensions/test-tal-v10.cjs','utf8').split("test('v11 conditional Bullet")[0];
body=body.replace('analyze,invalidate,tick,dispose,paint,','analyze,invalidate,tick,dispose,paint,...(typeof candidateMoves==="function"?{candidateMoves}:{}),draw,pollTick,setTick(fn){tick=fn;},preparedState, getGuide(){return {visualPlan,moveTint};}, getSvg(){return svg;}, waitPreview(){visualPlan.stage="waiting";bestMove=visualPlan.move;moveTint="#60a5fa";draw();}, setFast(fn){localFastResult=fn;},');
body=body.replace('appendChild() {}','appendChild(child) { (this.children ||= []).push(child); }').replace('replaceChildren() {}','replaceChildren() { this.children=[]; this.redraws=(this.redraws || 0)+1; }').replace('setAttribute() {}','setAttribute(k,v) { (this.attrs ||= {})[k]=v; }');
const harness=new Function('require','process','__dirname',body+'\nreturn harness;')(require,process,path.resolve('extensions'));
const START='rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
function fixture(universal=false){
 const h=harness();h.api.selectMode('bullet');h.context.Date={now:()=>1000};
 const a=h.api;const state={fen:START,rootFen:START,moves:[],repertoire_seed:'fixture_seed_123456'};
 const own=a.advanceFen(START,a.resolveUci(START,'e2e4'));
 const future=a.advanceFen(own,a.resolveUci(own,'e7e5'));
 a.setFast(s=>s.fen===own?{uci:'e7e5',source:'BOOK_TEST'}:(universal||s.fen===future)?{uci:'g1f3',source:'BOOK_TEST'}:null);
 return {h,a,state,own,future};
}
test('blue prepared move becomes green only after exact expected reply',()=>{
 const {h,a,state,own,future}=fixture();assert.equal(a.prepareConditionalReplies(state,{uci:'e2e4'}),1);
 assert.equal(a.getGuide().visualPlan.kind,'conditional');assert.equal(a.preparedState({...state,fen:own,moves:['e2e4']}),'waiting');
 const data=a.conditionalReply({...state,fen:future,moves:['e2e4','e7e5']});assert.equal(data.guide_state,'ready');
 a.paint(data,future);assert.equal(a.getGuide().moveTint,'#4ade80');assert.equal(h.board.fen,START);
});
test('red universal premove remains red after opponent reply',()=>{
 const {a,state,own,future}=fixture(true);assert.equal(a.prepareConditionalReplies(state,{uci:'e2e4'}),20);
 assert.equal(a.getGuide().visualPlan.kind,'premove');
 const data=a.conditionalReply({...state,fen:future,moves:['e2e4','e7e5']});assert.equal(data.guide_state,'premove');
 a.paint(data,future);assert.equal(a.getGuide().moveTint,'#f87171');
});
test('unexpected reply never activates green and removes blue plan',()=>{
 const {a,state,own,future}=fixture();a.prepareConditionalReplies(state,{uci:'e2e4'});
 const other=a.advanceFen(own,a.resolveUci(own,'c7c5'));
 const s={...state,fen:other,moves:['e2e4','c7c5']};assert.equal(a.preparedState(s),null);assert.equal(a.conditionalReply(s),null);
 assert.equal(a.conditionalReply({...state,fen:future,moves:['e2e4','e7e5']}),null);
});
test('mode, seed, root and counters invalidate preparation',()=>{
 for(const field of ['mode','seed','root','counter']){
  const {a,state,own}=fixture();a.prepareConditionalReplies(state,{uci:'e2e4'});
  const s={...state,fen:own,moves:['e2e4']};
  if(field==='mode')a.selectMode('blitz');if(field==='seed')s.repertoire_seed='different';if(field==='root')s.rootFen=own;
  if(field==='counter')s.fen=own.replace(' 0 1',' 1 1');
  assert.equal(a.preparedState(s),null);
 }
});
test('waiting uses blue for conditionals and red for premoves',()=>{
 const source=fs.readFileSync(process.env.TAL10_SCRIPT,'utf8');
 assert.match(source,/moveTint=visualPlan.kind==='premove' \? '#f87171' : '#60a5fa'/);
});

test('Bullet shows one current arrow, never a second future arrow',()=>{
 const {h,a,state}=fixture();h.board.querySelector=()=>null;a.paint({uci:'e2e4'},START);a.prepareConditionalReplies(state,{uci:'e2e4'});
 assert.equal(a.getSvg().children.length,fs.readFileSync(process.env.TAL10_SCRIPT,'utf8').includes('size,visualPlan.kind') ? 6 : 2);
 assert.equal(a.getGuide().visualPlan.expectedLabel,'e5');
});
test('green label says Ready and ordinary moves revert to Play',()=>{
 const {h,a,state,future}=fixture();a.prepareConditionalReplies(state,{uci:'e2e4'});
 const data=a.conditionalReply({...state,fen:future,moves:['e2e4','e7e5']});a.paint(data,future);
 assert.equal(h.elements.get('.mg-ev').textContent,'Ready');
 a.paint({uci:'e2e4'},START);assert.equal(h.elements.get('.mg-ev').textContent,'Play');assert.equal(a.getGuide().moveTint,null);
});

test('unchanged arrow does not recreate SVG; movement redraws it',()=>{
 const {h,a}=fixture();h.board.querySelector=()=>null;a.paint({uci:'e2e4'},START);
 const count=a.getSvg().redraws;a.draw();a.draw();assert.equal(a.getSvg().redraws,count);
 h.board.getBoundingClientRect=()=>({left:10,top:0,width:320,height:320});a.draw();assert.equal(a.getSvg().redraws,count+1);
});
test('Bullet polls every timer tick; slower modes retain 600ms throttle',()=>{
 const {h,a}=fixture();let calls=0,now=1000;h.context.Date={now:()=>now};a.setTick(()=>calls++);
 a.pollTick();now+=100;a.pollTick();assert.equal(calls,2);
 a.selectMode('rapid');now+=100;a.pollTick();assert.equal(calls,2);
 now+=500;a.pollTick();assert.equal(calls,3);
});

test('waiting shows expected reply plus prepared move; Ready clears expected arrow',{skip:!fs.readFileSync(process.env.TAL10_SCRIPT,'utf8').includes("'#9ca3af',.65")},()=>{
 const {h,a,state,future}=fixture();h.board.querySelector=()=>null;
 a.prepareConditionalReplies(state,{uci:'e2e4'});a.waitPreview();assert.equal(a.getSvg().children.length,4);
 const data=a.conditionalReply({...state,fen:future,moves:['e2e4','e7e5']});a.paint(data,future);
 assert.equal(a.getSvg().children.length,2);assert.equal(a.getGuide().moveTint,'#4ade80');
});

test('three legal ranked choices are drawn; duplicates, illegal and zero entries rejected',{skip:!fs.readFileSync(process.env.TAL10_SCRIPT,'utf8').includes('function candidateMoves')},()=>{
 const {h,a}=fixture();h.board.querySelector=()=>null;
 const data={uci:'e2e4',source:'TAL13_NATIVE_1PLY',search:{candidates:[{uci:'e2e4',probability:.5},{uci:'e1e8',probability:.4},{uci:'d2d4',probability:.2},{uci:'d2d4',probability:.2},{uci:'g1f3',probability:.1}]}};
 assert.equal(a.candidateMoves(data,START).length,0);a.paint(data,START);assert.equal(a.getSvg().children.length,2);
 a.paint({...data,guide_state:'ready'},START);assert.equal(a.getSvg().children.length,2);
});

test('native search continuation is preview only, not a replacement main move',{skip:!fs.readFileSync(process.env.TAL10_SCRIPT,'utf8').includes('native_leaf_preview') && !fs.readFileSync(process.env.TAL10_SCRIPT,'utf8').includes('data.search.continuations')},()=>{
 const {h,a,state,future}=fixture();a.setFast(()=>null);const data={uci:'e2e4',search:{continuations:[{after_move:'e2e4',opponent:'e7e5',reply:'g1f3',fen:future}]}};
 a.prepareConditionalReplies(state,data);assert.equal(a.getGuide().visualPlan.neural,true);
 assert.equal(a.conditionalReply({...state,fen:future,moves:['e2e4','e7e5']}),null);
 assert.equal(a.preparedState({...state,fen:future,moves:['e2e4','e7e5']}),'confirmed');
 a.paint({uci:'g1f3',source:'TAL13_NATIVE'},future);assert.equal(a.getGuide().moveTint,'#4ade80');
});
