import { Chess } from "chess.js@1.4.0";
const archive="https://www.pgnmentor.com/players/Tal.pgn";
const book=new Map<string,Map<string,any>>();let games=0,skips=0,bookStatus="loading",bookError="";
const key=(fen:string)=>new Chess(fen).fen().split(" ").slice(0,4).join(" ");
const isTal=(s:string)=>/^(?:tal(?:\s*,\s*|\s+)(?:mikhail|michail|mihail|mikh\.?|m\.?)|(?:mikhail|michail|mihail|m\.?)\s+tal|tal)$/i.test((s||"").trim());
const startKey=key(new Chess().fen());
async function loadBook(){
try{
 const r=await fetch(archive,{signal:AbortSignal.timeout(30000)});
 if(!r.ok)throw Error("Archive HTTP "+r.status);
 const raw=await r.text();if(raw.length>20000000)throw Error("Archive too large");
 const chunks=raw.replace(/^\uFEFF/,"").replace(/\r\n?/g,"\n").split(/(?=^\[Event\s+")/m).filter(s=>/\[White\s+"/.test(s)&&/\[Black\s+"/.test(s));
 const seen=new Set<string>();
 for(const [i,pgn] of chunks.entries()){
 try{
 const g=new Chess();g.loadPgn(pgn);const h=g.getHeaders(),w=isTal(h.White),b=isTal(h.Black);if(w===b)throw Error("Not Tal");
 const hist=g.history({verbose:true});if(!hist.length)throw Error("Empty game");
 const side=w?"w":"b",origin=key(hist[0].before),fingerprint=origin+"|"+side+"|"+hist.map(m=>m.from+m.to+(m.promotion||"")).join(" ");
 if(seen.has(fingerprint))continue;seen.add(fingerprint);games++;
 for(const [ply,m] of hist.entries()){if(m.color!==side)continue;const k=key(m.before),u=m.from+m.to+(m.promotion||"");let choices=book.get(k);if(!choices){choices=new Map();book.set(k,choices);}
 const e=choices.get(u)||{uci:u,count:0,opening:0,example:(h.White||"")+" – "+(h.Black||"")+" ("+(h.Date||"unknown")+")"};e.count++;if(origin===startKey&&ply<30)e.opening++;choices.set(u,e);}
 }catch(_){skips++;}
 if(i%20===0)await Bun.sleep(1);
 }
 bookStatus=games?"ready":"error";if(!games)bookError="No Tal games parsed";
}catch(e){bookStatus="error";bookError=String(e);}
}
const V:any={p:100,n:320,b:335,r:500,q:950,k:0};
function evalPos(g:Chess){let score=0,phase=0;const board=g.board();let wk=[7,4],bk=[0,4];for(const [r,row] of board.entries())for(const [f,p] of row.entries())if(p){phase+=({n:1,b:1,r:2,q:4} as any)[p.type]||0;if(p.type==="k"){if(p.color==="w")wk=[r,f];else bk=[r,f];}}phase=Math.min(1,phase/24);
for(const [r,row] of board.entries())for(const [f,p] of row.entries()){if(!p)continue;const center=7-Math.abs(r-3.5)-Math.abs(f-3.5);let v=V[p.type];if(p.type==="p")v+=8*(p.color==="w"?6-r:r-1)+center*3;if(p.type==="n"||p.type==="b")v+=center*(p.type==="n"?12:7);if(p.type==="k")v+=(1-phase)*center*9-phase*center*8;const k=p.color==="w"?bk:wk;if(p.type!=="k"&&p.type!=="p")v+=phase*Math.max(0,5-Math.max(Math.abs(r-k[0]),Math.abs(f-k[1])))*(p.type==="q"?8:5);score+=(p.color==="w"?v:-v);}
return g.turn()==="w"?score:-score;}
function ordered(g:Chess){return g.moves({verbose:true}).sort((a,b)=>((b.captured?10*V[b.captured]-V[b.piece]:0)+(b.promotion?V[b.promotion]:0))-((a.captured?10*V[a.captured]-V[a.piece]:0)+(a.promotion?V[a.promotion]:0)));}
function fallback(g:Chess){const all=ordered(g);if(!all.length)return null;let best=all[0],depth=0,nodes=0,score=0;const deadline=Date.now()+550;const stop={};function search(d:number,a:number,b:number,ply:number):number{if(++nodes>14000||Date.now()>deadline)throw stop;const moves=ordered(g);if(!moves.length)return g.isCheck()?-100000+ply:0;if(d<=0)return evalPos(g);let v=-Infinity;for(const m of moves){g.move(m);let n;try{n=-search(d-1,-b,-a,ply+1);}finally{g.undo();}v=Math.max(v,n);a=Math.max(a,n);if(a>=b)break;}return v;}
for(let d=1;d<=4;d++){try{let local=-Infinity,pick=best;for(const m of all){g.move(m);let s;try{const bonus=(g.isCheck()?18:0)+(m.captured?6:0);s=-search(d-1,-Infinity,Infinity,1);if(Math.abs(s)<90000)s+=bonus;}finally{g.undo();}if(s>local){local=s;pick=m;}}best=pick;depth=d;score=local;if(Math.abs(score)>90000||Date.now()>deadline-100)break;}catch(e){if(e!==stop)throw e;break;}}return {best:best.san,uci:best.from+best.to+(best.promotion||""),source:"ENGINE",depth,bookGames:games};}
function analyze(fen:string){const g=new Chess(fen);const moves=g.moves({verbose:true});const candidates=book.get(key(fen));if(candidates){const legal=new Map(moves.map(m=>[m.from+m.to+(m.promotion||""),m]));const e=[...candidates.values()].filter(e=>legal.has(e.uci)).sort((a,b)=>b.count-a.count||a.uci.localeCompare(b.uci))[0];if(e)return {best:legal.get(e.uci)!.san,uci:e.uci,source:e.opening?"BOOK":"TAL",count:e.count,example:e.example,bookGames:games};}return fallback(g)||{best:null,source:"END",bookGames:games};}
const hits=new Map<string,{t:number,n:number}>();
Bun.serve({port:Number(Bun.env.PORT||3000),hostname:"0.0.0.0",fetch(req){const url=new URL(req.url),origin=req.headers.get("origin");const allowed=origin==="https://www.chess.com"||origin==="https://chess.com";const headers:Record<string,string>={"Cache-Control":"no-store","Vary":"Origin"};if(allowed)headers["Access-Control-Allow-Origin"]=origin!;headers["Access-Control-Allow-Methods"]="GET, OPTIONS";
const json=(obj:any,status=200)=>Response.json(obj,{status,headers});if(req.method==="OPTIONS")return new Response(null,{status:204,headers});if(req.method!=="GET")return json({error:"GET only"},405);
if(url.pathname==="/"||url.pathname==="/health")return json({ok:true,games,positions:book.size,skips,bookStatus,bookError,mode:"standalone analysis and practice"});
if(url.pathname!=="/analyze")return json({error:"Unknown route"},404);if(origin&&!allowed)return json({error:"Origin not allowed"},403);
const ip=req.headers.get("x-forwarded-for")?.split(",")[0]||"unknown",now=Date.now();if(hits.size>2000)hits.clear();let h=hits.get(ip);if(!h||now-h.t>60000){h={t:now,n:0};hits.set(ip,h);}if(++h.n>60)return json({error:"Rate limited"},429);
const fen=url.searchParams.get("fen");if(!fen||fen.length>150||fen.trim().split(/\s+/).length!==6)return json({error:"Full FEN required"},400);try{return json(analyze(fen));}catch(e){return json({error:"Invalid or unsupported position"},400);}
}});void loadBook();