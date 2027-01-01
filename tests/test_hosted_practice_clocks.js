const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const s=fs.readFileSync('players/src/board.html','utf8').split('<script>')[1].split('</script>')[0];
const elements=Object.create(null),element=id=>elements[id]??=( {value:'',textContent:'',style:{},hidden:false} );
let now=10000,clipboard='';
const ctx=vm.createContext({document:{getElementById:element},URLSearchParams,location:{search:''},addEventListener:()=>{},setInterval:()=>{},performance:{now:()=>now},localStorage:{getItem:()=>null},navigator:{clipboard:{writeText:s=>{clipboard=s}}},console});
vm.runInContext(s,ctx);
function evaluate(code){return vm.runInContext(code,ctx)}
for(const bot of ['tal','hikaru'])for(const human of ['w','b']){
 const their=human==='w'?'b':'w',base=bot==='tal'?600:60,inc=bot==='tal'?10:1;
 evaluate(`G={bot:'${bot}',me:'${human}',base:${base},inc:${inc},clk:{w:20,b:30},moves:['e2e4'],last:{w:1,b:2},t0:7500,s:{turn:'${their}',san:['e4'],fen:'8/8/8/8/8/8/8/8 w - - 0 1'}}`);
 const start=their==='w'?20:30,other=human==='w'?20:30;
 let p=evaluate(`payload(G,'${their}')`);
 assert.equal(p.clock,start-2.5); assert.equal(p.opponentClock,other); assert.equal(p.base,base);assert.equal(p.increment,inc);
 evaluate('G.submitted=8500');p=evaluate(`payload(G,'${their}')`);assert.equal(p.clock,start-1);
 evaluate(`G.submitted=null;G.s.turn='${human}'`);p=evaluate(`payload(G,'${their}')`);
 assert.equal(p.clock,start);assert.equal(p.opponentClock,other-2.5);
 evaluate(`G.s.turn='${their}';G.clk['${their}']=1`);assert.equal(evaluate(`payload(G,'${their}').clock`),0);
 evaluate('G.moves=[]');assert.equal(evaluate(`payload(G,'${their}').clock`),1);
 element('bot').value=bot==='tal'?'hikaru':'tal';evaluate('pick()');
 assert.equal(element('title').textContent,bot==='tal'?'Mikhail Tal':'Hikaru Nakamura');
 evaluate("$('pgn').onclick()");
 assert.ok(clipboard.includes(bot==='tal'?'Mikhail Tal bot':'Hikaru Nakamura bot'));
 assert.ok(clipboard.includes('[TimeControl "'+base+'+'+inc+'"]'));
}
console.log('PASS active/paused/preparing/flagged/first-turn clock payloads, both modes and colors, active opponent label and PGN');
