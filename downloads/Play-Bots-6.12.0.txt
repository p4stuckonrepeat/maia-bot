// ==UserScript==
// @name         Hiraku
// @description  Tal and Hikaru for Chess.com Play Bots.
// @namespace    local
// @version      6.12.0
// @match        https://www.chess.com/play/computer*
// @match        https://chess.com/play/computer*
// @noframes
// @run-at       document-idle
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_deleteValue
// ==/UserScript==

(function () {
  'use strict';
  const SERVER = 'https://maia-bot.fly.dev';
  const allowed = () => ['www.chess.com', 'chess.com'].includes(location.hostname) &&
    /^\/play\/computer\/?$/.test(location.pathname);
  if (!allowed() || window.top !== window || document.getElementById('hk-panel')) return;
  const KEY_NAME = 'hiraku.private.move-key.v1';
  const storedCredential = () => {
    try {
      return typeof GM_getValue === 'function' ? String(GM_getValue(KEY_NAME, '')) : '';
    } catch { return ''; }
  };
  const FILES = 'abcdefgh';
  const findBoard = () => document.querySelector('wc-chess-board, chess-board, wc-board') ||
    document.querySelector('.board, .board-layout-chessboard');
  const playerSel = '[class*="player" i]:not([class*="clock" i])';
  const bottom = '[class*="bottom" i]', self = '[class*="self" i]';
  const clockSel = '[class*="clock" i]';
  function color(el) {
    const s = el?.getAttribute('class') || '';
    return /white/i.test(s) === /black/i.test(s) ? null : /white/i.test(s) ? 'w' : 'b';
  }
  function flipped(board) {
    for (let node = board, i = 0; node && i <= 5; node = node.parentElement, i++)
      if (node.classList.contains('flipped') || node.getAttribute('flipped')==='true' || node.getAttribute('orientation')==='black') return true;
    return false;
  }
  function detectSide(board) {
    for (const mark of [self, bottom])
      for (const el of document.querySelectorAll(playerSel + mark)) if (color(el)) return color(el);
    for (const el of document.querySelectorAll(clockSel + bottom)) if (color(el)) return color(el);
    if (flipped(board)) return 'b';
    const orientation = board?.getAttribute('orientation');
    if (orientation === 'white' || orientation === 'black') return orientation[0];
    return 'auto';
  }

  const profiles = {
    tal:{name:'Tal',target:2720,player:'tal',color:'#ffbc88'},
    hiraku:{name:'Hikaru',target:3200,player:'hikaru',color:'#87e4d2'}
  };
  const choices = {mode:{rapid:'Rapid',bullet:'Bullet'},side:{auto:'Auto',w:'White',b:'Black'},
    prepare:{on:'On',off:'Off'},speculative:{on:'Show',off:'Hide'},position:{top:'Top',bottom:'Bottom'}};
  const settings = {side:'auto',mode:'rapid',personality:'tal',position:'top',prepare:'on',speculative:'on'};
  function restore(){
    for(const k of Object.keys(settings)){
      try {
        const v=localStorage.getItem('hk_'+k);
        if(Object.hasOwn(k==='personality'?profiles:choices[k],v)) settings[k]=v;
      } catch {}
    }

  }
  function restoreProfile(){
    const fallback=settings.mode==='rapid'?'tal':'hiraku';
    let saved;
    try{saved=localStorage.getItem('hk_profile_'+settings.mode)}catch{}
    settings.personality=Object.hasOwn(profiles,saved)?saved:fallback;
  }
  restore();
  restoreProfile();
  let credential=storedCredential(),pending=null,lastKey='',suggestion=null,drawing='',woke=false,failed=false,health=0;
  let busyWarm=null,lastGame='';
  function choose(k,v){
    if(settings[k]===v)return;
    settings[k]=v;
    if(k==='mode')restoreProfile();
    if(k==='personality'){
        try{localStorage.setItem('hk_profile_'+settings.mode,v)}catch{}
    }
    try{localStorage.setItem('hk_'+k,v)}catch{}
    if(['mode','personality','side'].includes(k)){stopPlan()}
    highlight();
    if(k==='position')return;
    discardAhead();
    if(k==='speculative'&&(ourTurn||plan?.manual||plan?.frames[0].kind==='red'))return;
    if(k==='prepare'||k==='speculative'){
      if(plan?.manual)return;
      stopPlan();
      if(ourTurn)return; // A preview preference must never reroll a live move.
    }
    mutedKey='';
    reset(); tick();
  }
  const host = document.createElement('div');
  host.id = 'hk-panel';
  document.body.append(host);
  const root = host.attachShadow({mode:'closed'});
  function add(parent, tag, cls = '', label = '') {
    const el = document.createElement(tag);
    el.className = cls; el.textContent = label;
    parent.append(el);
    return el;
  }
  function icon(parent, d) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns,'svg'), path = document.createElementNS(ns,'path');
    svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('aria-hidden','true');
    path.setAttribute('d', d); svg.append(path); parent.append(svg);
  }

  add(root,'style').textContent=`
    :host{all:initial;color-scheme:dark;--accent:#87e4d2;--bg:#181c22;--line:#ffffff16;--muted:#a9b2c0}
    *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
    .dock,dialog{font:500 14px/1.35 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#f5f7fb;font-variant-numeric:tabular-nums}
    button,input{appearance:none;touch-action:manipulation;font:inherit;color:inherit;border:0;background:none;margin:0;padding:0}
    button{cursor:pointer;font-weight:600;transition:background .15s,color .15s}
    button:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
    button:active{opacity:.76}
    .dock{position:fixed;z-index:2147483646;top:calc(8px + env(safe-area-inset-top));left:50%;transform:translateX(-50%);display:flex;align-items:center;gap:8px;
      background:#15191ff5;border:1px solid #ffffff24;border-radius:20px;box-shadow:0 6px 24px #0004,0 1px 3px #0003;padding:5px;width:min(342px,calc(100vw - 16px))}
    .dock.bottom{top:auto;bottom:calc(10px + env(safe-area-inset-bottom))}
    .group{display:flex;gap:3px;border-radius:13px;background:#0d1015;padding:3px}
    .group button{flex:1;min-width:0;color:var(--muted);height:36px;border-radius:10px;font-size:13px}
    .dock .group button{padding:0 12px;flex:auto}
    .group [aria-pressed=true]{color:var(--accent);background:color-mix(in srgb,var(--accent) 15%,#13171c)}
    .output{flex:1;min-width:0;display:grid;align-content:center;justify-items:center;gap:1px;min-height:42px}
    .caption{color:var(--muted);font-size:10px;display:flex;align-items:center;gap:5px;letter-spacing:.03em}
    .dot{width:6px;height:6px;border-radius:50%;background:#88909e}
    [data-state=ready] .dot{background:var(--accent)}
    [data-state=busy] .dot{background:#ffcf74}
    [data-state=error] .dot{background:#ff8b89}
    .move{font-size:15px;letter-spacing:.01em;white-space:nowrap;line-height:20px}
    .icon{display:grid;place-items:center;width:40px;height:40px;background:#ffffff0b;border-radius:14px}
    svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
    dialog{padding:0;position:fixed;inset:auto 0 0;margin:0 auto;width:min(100%,430px);max-width:100%;max-height:92dvh;background:var(--bg);border:1px solid #ffffff20;border-radius:26px 26px 0 0;overscroll-behavior:contain}
    dialog::backdrop{background:#05080c88;backdrop-filter:blur(4px)}
    .sheet{padding:8px 20px calc(22px + env(safe-area-inset-bottom))}
    header,.row,.summary,.entry{display:flex;align-items:center;justify-content:space-between;gap:10px}
    header{font-size:21px;font-weight:700;letter-spacing:-.03em;padding:6px 0 14px;touch-action:none}
    .handle{margin:auto;width:36px;height:4px;border-radius:4px;background:#ffffff35}
    .summary{border-radius:16px;background:#232932;padding:14px;margin-bottom:10px}
    .summary strong{font-size:16px;color:var(--accent)}
    .summary div:last-child{text-align:right}
    small,.note{display:block;color:var(--muted);font-size:12px;line-height:1.45}
    .row{padding:10px 0;border-bottom:1px solid var(--line);font-size:13px}
    .row .group{width:66%}
    .entry{margin:8px 0 10px}
    .entry input{width:0;flex:1;min-width:0;border:1px solid #ffffff24;border-radius:12px;padding:12px;background:#101419;font-size:16px}
    .entry button{border-radius:12px;background:var(--accent);color:#14181c;min-height:44px;padding:0 14px}
    .label{display:block;font-weight:600;margin-top:18px}
    .forget{color:var(--accent);padding:10px 0}
    [hidden]{display:none!important}
    @media(max-width:355px){.dock{gap:4px}.dock .group button{padding:0 8px}.sheet{padding-inline:14px}.row .group{width:68%}.move{font-size:14px}}
    :host{--bg:#1c1c1e;--muted:#aeaeb2;--line:#ffffff1a}
    .dock,dialog{font-family:-apple-system,BlinkMacSystemFont,system-ui,sans-serif;letter-spacing:-.02em}
    .dock{border-radius:28px;background:#1c1c1eea;backdrop-filter:blur(24px) saturate(160%);-webkit-backdrop-filter:blur(24px) saturate(160%);box-shadow:0 4px 16px #0003}
    .dock .group{border-radius:22px}
    .dock .group button,.icon{border-radius:20px}
    .group{background:#76768033}
    .group button{font-weight:500}
    .group [aria-pressed=true]{background:#545458;color:white;box-shadow:0 1px 3px #0003;font-weight:600}
    .move{font-size:16px;letter-spacing:-.02em}
    .caption{font-size:11px;letter-spacing:0}
    .sheet{padding-inline:18px}
    .summary{background:none;padding:2px 2px 16px;margin:0}
    .row{padding:9px 12px;background:#2c2c2e;font-size:14px}
    .note+.row{border-radius:14px 14px 0 0;margin-top:10px}
    .row:has(+.note){border-radius:0 0 14px 14px;border:0;margin-bottom:10px}
    .row .group{width:60%}
    .row button{height:32px}
    details{margin:16px 2px 0}
    summary{color:#69adff;cursor:pointer;padding:7px 0}
    .entry input{background:#76768026}
    @media(prefers-color-scheme:light){
      :host{color-scheme:light;--bg:#f2f2f7;--muted:#626268;--line:#0001}
      .dock,dialog{color:#171719}
      .dock{background:#fafafae8;border-color:#0001}
      .group [aria-pressed=true],.row{background:white;color:#141416}
      .icon,.handle{background:#76768022}
      .summary strong,summary,.forget{color:#0061cc}
    }
    @media(max-width:355px){.row{padding-inline:8px;font-size:12px}.row button{font-size:12px}.caption{font-size:10px}}
    .dock{gap:7px;border-radius:14px;box-shadow:0 6px 24px #0002}
    .caption{letter-spacing:.015em}
    .output{font-variant-numeric:tabular-nums}
    .sheet{border-radius:16px}
    .legend{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;font-weight:600;margin:12px 0 7px;
      padding:10px 12px;border-radius:10px;background:#282c32}
    .red,.output[data-kind=queue] .move{color:#ff7373}
    .amber,.output[data-kind=speculative] .move{color:#ffbf40}
    .output[data-kind=speculative] .dot{background:#ffb000}
    .white,.output[data-kind=preview] .move{color:#fff}
    .saved-entry{display:grid;grid-template-columns:1fr auto auto auto;gap:7px;margin:10px 0}
    .saved-entry label{grid-column:1/-1;color:var(--muted);font-size:12px}
    .saved-entry input,.saved-entry button{padding:7px 10px}
    @media(prefers-color-scheme:light){
      .summary{padding:10px 12px}
      .summary,.group{background:#e4e6eb}
      .group button{color:#454b54}
      .output[data-kind=preview] .move{background:#383e48;padding:0 6px;border-radius:6px}
      .output[data-kind=queue] .move{color:#bd2424}
      .output[data-kind=speculative] .move{color:#8f5100}
    }
    .saved-entry input{background:#8881}
    .saved-entry button[type=submit]{background:var(--accent);color:#10141a}
    .saved-entry input{min-width:0;width:100%;min-height:36px;border-radius:7px;border:1px solid var(--line);font:inherit}
    .saved-entry button{border:1px solid var(--line);border-radius:7px;font:inherit}
    .note{overflow-wrap:anywhere}
    .dock .group button{padding:0 8px}
    @media(max-width:370px){.dock .group button{padding:0 5px}.dock{gap:3px}}
    @media(prefers-reduced-motion:reduce){button{transition:none}}
  `;
  const dock=add(root,'div','dock'),buttons=[];
  function group(parent,label,k,items){
    const g=add(parent,'div','group');
    g.setAttribute('role','group');g.setAttribute('aria-label',label);
    for(const [v,title] of Object.entries(items)){
      const b=add(g,'button','',title);
      b.onclick=()=>choose(k,v);buttons.push({b,k,v});
    }
  }
  group(dock,'Profile','personality',{tal:'Tal',hiraku:'Hikaru'});
  const output=add(dock,'button','output'),cap=add(output,'span','caption');
  add(cap,'i','dot');
  const subtitle=add(cap,'span'),moveLabel=add(output,'span','move');
  output.setAttribute('aria-live','polite');
  function iconButton(parent,title,path){
    const b=add(parent,'button','icon');
    b.setAttribute('aria-label',title);icon(b,path);return b;
  }
  const gear=iconButton(dock,'Settings','M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0');
  const dialog=add(root,'dialog'),sheet=add(dialog,'div','sheet');
  dialog.setAttribute('aria-label','Practice settings');
  add(sheet,'div','handle');
  const header=add(sheet,'header','','Practice settings'),close=iconButton(header,'Close','M6 6l12 12M6 18L18 6');
  const summary=add(sheet,'div','summary'),left=add(summary,'div'),right=add(summary,'div');
  const active=add(left,'strong'),connection=add(left,'small','','Waiting for board');
  const games=add(right,'b'),elapsed=add(right,'small');
  const legend=add(sheet,'div','legend');
  add(legend,'span','red','➜  All replies');
  add(legend,'span','amber','➜  Speculative');
  add(legend,'span','white','⇢  Conditional');
  add(sheet,'small','note','Red works against every reply. Amber can cancel. 9/10 means the move is legal after nine of ten replies. White needs the shown reply. Play manually. Tap the move or press Esc to cancel.');
  for(const [k,title] of Object.entries({mode:'Time control',side:'Your color',position:'Toolbar',prepare:'Plan replies',speculative:'Speculative'})){
    const row=add(sheet,'div','row');add(row,'span','',title);group(row,title,k,choices[k]);
  }
  add(sheet,'small','note','Queue up to six of your own moves, e.g. a5a6 a6a7 a7a8q. Use Save for an exact line with both sides, e.g. e2e4 c7c5 g1f3.');
  const savedForm=add(sheet,'form','saved-entry');
  const savedLabel=add(savedForm,'label','','Saved move');savedLabel.htmlFor='hk-saved';
  const savedInput=add(savedForm,'input');savedInput.id='hk-saved';savedInput.placeholder='g1f3';savedInput.maxLength=100;
  savedInput.autocapitalize='none';savedInput.spellcheck=false;
  const savedSave=add(savedForm,'button','','Save');savedSave.type='submit';
  const queueSave=add(savedForm,'button','','Queue');queueSave.type='submit';
  const savedClear=add(savedForm,'button','','Clear');savedClear.type='button';
  savedForm.onsubmit=async e=>{
    e.preventDefault();
    const parts=savedInput.value.trim().toLowerCase().split(/\s+/);
    const invalid=message=>{
      savedInput.setCustomValidity(message);
      savedInput.reportValidity();
    };
    if(parts.length>12||!parts.every(tokenOK))return invalid('Use moves like g1f3, separated by spaces');
    const snap=snapshot();
    if(!snap||snap.side==='auto')return invalid('Check the board and choose your color');
    if(!credential)return invalid('Connect your Move Key first');
    const mode=e.submitter===queueSave||(parts.length===1&&!snap.mine)?'queue':'line';
    const id=++submission;
    try{
      const data=await fetchPlan(snap,mode,parts);
      if(id!==submission||!dialog.open)return;
      if(snapshot()?.key!==snap.key||findBoard()!==snap.board)return invalid('Board changed. Check the line again.');
      if(!bindPlan(snap,data,true))return invalid('Server could not verify the line');
      savedInput.value=parts.join(' ');mutedKey='';
      dismiss();drawPlan(snap);
    }catch(error){
      if(id===submission&&dialog.open)invalid(error.detail||'Could not verify with the server');
    }
  };
  savedInput.oninput=()=>{submission++;savedInput.setCustomValidity('')};
  savedClear.onclick=()=>{submission++;savedInput.setCustomValidity('');savedInput.value='';cancelPlan()};
  const account=add(sheet,'details');add(account,'summary','','Connection');
  const label=add(account,'label','label','Move key');label.htmlFor='access';
  const form=add(account,'form','entry'),input=add(form,'input'),save=add(form,'button','','Connect');
  input.id='access';input.type='password';input.autocomplete='off';input.required=true;
  input.placeholder='Existing move key';input.autocapitalize='none';input.spellcheck=false;
  const note=add(account,'span','note','The key is saved privately by your userscript manager when supported. It is not in this file. Practice arrows are available only on the computer game page.');
  const forget=add(account,'button','forget','Disconnect');
  function highlight(){
    for(const {b,k,v} of buttons)b.setAttribute('aria-pressed',String(settings[k]===v));
    const p=profiles[settings.personality];
    host.style.setProperty('--accent',p.color);
    active.textContent=p.name+' · '+choices.mode[settings.mode];
    dock.classList.toggle('bottom',settings.position==='bottom');
    forget.hidden=!credential;
    save.textContent=credential?'Update':'Connect';
  }
  function show(state,title,detail){
    output.dataset.state=state;
    output.dataset.kind=arrowKind;
    if(moveLabel.textContent!==title)moveLabel.textContent=title;
    if(subtitle.textContent!==detail)subtitle.textContent=detail;
    failed=state==='error';
  }
  function openSettings(){
    updateSession();account.open=!credential;dialog.showModal();if(!woke)warm();
  }
  function dismiss(){input.value='';dialog.close()}
  gear.onclick=openSettings;close.onclick=dismiss;
  dialog.oncancel=()=>{input.value=''};
  dialog.onclose=()=>{submission++};
  dialog.onclick=e=>{if(e.target===dialog)dismiss()};
  output.onclick=()=>{
    if(plan&&(plan.manual||plan.frames[0].kind!=='play')){cancelPlan();return}
    if(failed&&credential){reset();tick()}else openSettings();
  };
  form.onsubmit=e=>{
    e.preventDefault();if(!input.value.trim())return;
    discardAhead();credential=input.value.trim();
    try{if(typeof GM_setValue==='function')GM_setValue(KEY_NAME,credential)}catch{}
    dismiss();highlight();reset();tick();
  };
  forget.onclick=()=>{discardAhead();stopPlan();credential='';try{if(typeof GM_deleteValue==='function')GM_deleteValue(KEY_NAME)}catch{}failed=false;input.value='';connection.textContent='Disconnected';highlight();reset();tick()};
  highlight();
  let drag = null;
  header.onpointerdown = e => {
    if (!e.isPrimary || close.contains(e.target) || drag !== null) return;
    header.setPointerCapture(e.pointerId); drag = e.clientY; sheet.style.transition = 'none';
  };
  header.onpointermove = e => {
    if (drag !== null && header.hasPointerCapture(e.pointerId)) sheet.style.transform = `translateY(${Math.max(0,e.clientY-drag)}px)`;
  };
  header.onpointerup = header.onpointercancel = e => {
    if (drag === null) return;
    const down = e.clientY - drag;
    drag = null; sheet.style.transition = ''; sheet.style.transform = '';
    if (down > 64 && e.type === 'pointerup') dismiss();
  };

  const overlay = {
    svg: null, board: null,
    attach() {
      const board = findBoard();
      if (!board) return false;
      if (this.board === board && this.svg && this.svg.isConnected && board.contains(this.svg)) return true;
      const cs = getComputedStyle(board);
      if (cs.position === 'static') board.style.position = 'relative';
      let svg = board.querySelector('svg.bot-overlay');
      if (!svg) {
        svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', 'bot-overlay');
        Object.assign(svg.style, { position: 'absolute', inset: '0', width: '100%', height: '100%', pointerEvents: 'none', zIndex: '50' });
        board.insertBefore(svg, board.firstChild);
      }
      this.svg = svg; this.board = board;
      return true;
    },
    isFlipped() {
      return flipped(this.board) || this.board?.getAttribute('orientation') === 'black';
    },
    coord(sq) {
      const rect = this.board.getBoundingClientRect();
      const size = rect.width / 8;
      let f = sq & 7, r = sq >> 3;
      if (this.isFlipped()) { f = 7 - f; r = 7 - r; }
      return { x: (f + 0.5) * size, y: (r + 0.5) * size, size };
    },
    clear() { if (this.svg) this.svg.replaceChildren(); },
    badge(from,order,token,amber){
      const {x,y,size}=this.coord(from);
      const group=document.createElementNS(this.svg.namespaceURI,'g');
      group.setAttribute('transform','translate('+(x-size*.28)+' '+(y-size*.28)+')');
      group.setAttribute('data-premove',token);
      const circle=document.createElementNS(this.svg.namespaceURI,'circle');
      circle.setAttribute('r',Math.max(8,size*.16));
      circle.setAttribute('fill',amber?'#864600':'#ab1224');circle.setAttribute('stroke','#fff');
      const text=document.createElementNS(this.svg.namespaceURI,'text');
      text.setAttribute('text-anchor','middle');text.setAttribute('dy','.35em');
      text.setAttribute('fill','white');text.style.font='bold '+Math.max(11,size*.2)+'px system-ui';
      text.textContent=order;
      group.append(circle,text);this.svg.append(group);
    },
    arrow(from, to, color, { dashed = false, width = null } = {}) {
      if (!this.attach()) return;
      const f = this.coord(from), t = this.coord(to);
      const ns = 'http://www.w3.org/2000/svg';
      const id = 'ah' + Math.random().toString(36).slice(2, 9);
      const defs = document.createElementNS(ns, 'defs');
      const mk = document.createElementNS(ns, 'marker');
      mk.setAttribute('id', id); mk.setAttribute('markerWidth', '5'); mk.setAttribute('markerHeight', '5');
      mk.setAttribute('refX', '3.5'); mk.setAttribute('refY', '2.5'); mk.setAttribute('orient', 'auto');
      const pg = document.createElementNS(ns, 'polygon');
      pg.setAttribute('points', '0,0 5,2.5 0,5'); pg.setAttribute('fill', color);
      mk.appendChild(pg); defs.appendChild(mk); this.svg.appendChild(defs);
      const dx = t.x - f.x, dy = t.y - f.y, len = Math.hypot(dx, dy) || 1, trim = f.size * 0.42;
      const x2 = t.x - (dx / len) * trim, y2 = t.y - (dy / len) * trim;
      const ln = document.createElementNS(ns, 'line');
      ln.setAttribute('x1', f.x); ln.setAttribute('y1', f.y);
      ln.setAttribute('x2', x2);   ln.setAttribute('y2', y2);
      ln.setAttribute('stroke', color);
      ln.setAttribute('data-move',square(from)+square(to));
      ln.setAttribute('stroke-width', String(width ?? Math.max(5, f.size * 0.13)));
      ln.setAttribute('stroke-linecap', 'round');
      ln.setAttribute('marker-end', `url(#${id})`);
      ln.setAttribute('opacity', '0.9');
      if (dashed) ln.setAttribute('stroke-dasharray', [f.size*.16,f.size*.18].join(' '));
      ln.style.filter='drop-shadow(0 1px 2px #141820aa)';
      this.svg.appendChild(ln);
    }
  };

  const opp = c => (c === 'w' ? 'b' : 'w');
  const square = n => FILES[n & 7] + (8-(n >> 3));
  const index = s => (8-Number(s[1]))*8 + FILES.indexOf(s[0]);
  const start = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR';
  const pieceChar = p => !p ? '.' : p.c === 'w' ? p.p.toUpperCase() : p.p;
  const placement = b => b.map(pieceChar).join('').match(/.{8}/g).join('/').replace(/\.+/g,s=>s.length);
  let previous;

  let watched, parsed, wake;
  const observer=new MutationObserver(()=>{
    parsed=null;
    if(!wake&&!document.hidden)wake=requestAnimationFrame(()=>{wake=null;tick()});
  });
  function readPosition(board,id){
    if(watched!==board){
      observer.disconnect();
      watched=board; parsed=null; previous=null;
      observer.observe(board,{subtree:true,childList:true,attributes:true,
        attributeFilter:['class','fen','data-fen','turn','data-turn']});
    }
    const raw=boardFen(board);
    // Without exact metadata, only start tracking from the standard setup.
    // Never invent castling/en-passant state from a newly opened middlegame.
    if (!(typeof raw==='string' && /^[^ ]+ [wb] [KQkq-]+ [a-h1-8-]+ /.test(raw))
        && previous?.id !== id) {
      const tiles=board.querySelectorAll('.piece');
      if(tiles.length !== 32) return;
      const probe=parsePosition(board,id,raw);
      if(!probe || probe.layout!==start){previous=null;return;}
      parsed={id,stamp:null,state:probe};
      return probe;
    }
    // Quiet moves change squares without changing piece counts.
    const stamp=typeof raw==='string' && /^[^ ]+ [wb]\b/.test(raw) ? raw :
      [raw,board.dataset.turn,board.getAttribute('turn'),
       color(document.querySelector('.clock-player-turn,[class*="clock"][class*="turn"]')),
       document.querySelectorAll('wc-move-list .node,.move-list .node,.vertical-move-list .node').length].join('|');
    if(observer.takeRecords().length)parsed=null;
    if(parsed?.id===id&&parsed.stamp===stamp)return parsed.state;
    const state=parsePosition(board,id,raw);
    parsed=state?{id,stamp,state}:null;
    return state;
  }
  function boardFen(board){
    let raw = board.getAttribute('fen') || board.dataset.fen || board.fen;
    if (typeof raw !== 'string') { try { raw = board.game?.getFEN?.(); } catch {} }
    return raw;
  }
  function parsePosition(board,id,raw){
    const fields = typeof raw === 'string' ? raw.trim().split(/\s+/) : [];
    let [layout,side,castle,ep,half='0',full='1'] = fields;
    let b = [];
    if (fields.length===6 && layout && /^[wb]$/.test(side)) {
      const rows = layout.split('/').map(r => r.replace(/[1-8]/g,n=>'.'.repeat(+n)));
      if (rows.length !== 8 || rows.some(r=> !/^[prnbqk.]{8}$/i.test(r))) return;
      b = [...rows.join('')].map(p=>p === '.' ? null : {c:p === p.toLowerCase()?'b':'w',p:p.toLowerCase()});
    } else {
      b = Array(64).fill(null);
      for (const el of board.querySelectorAll('.piece')) {
        const pos = el.closest('[class*="square-"]')?.className.match(/\bsquare-([1-8])([1-8])\b/);
        const pc = el.className.match(/\b([wb])([prnbqk])\b/);
        if (!pos || !pc) continue;
        const n = (8-Number(pos[2]))*8+Number(pos[1])-1;
        if (b[n]) return;
        b[n] = {c:pc[1],p:pc[2]};
      }
      layout = placement(b);
      const ply = document.querySelectorAll('wc-move-list .node,.move-list .node,.vertical-move-list .node').length;
      const turn = board.dataset.turn || board.getAttribute('turn');
      side = ({w:'w',white:'w',b:'b',black:'b'})[turn] || color(document.querySelector('.clock-player-turn,[class*="clock"][class*="turn"]'));
      // A clock can flip a frame before the pieces. Don't record a phantom
      // turn with the same placement and lost castling rights.
      if(previous?.id===id&&previous.layout===layout){
        if(!side||side===previous.side)return previous;
        if(layout!==start)return;
      }
      // A premove can finish between two DOM updates. On boards without
      // full FEN metadata, recover the matching state supplied by the server.
      if(plan?.board===board&&plan.id===id){
        const matched=plan.frames.flatMap(f=>f.positions).filter(fen=>{
          if(!fen.startsWith(layout+' '))return false;
          const [,turn,,,,number]=fen.split(' ');
          return (!side||side===turn)&&(!ply||ply===2*(Number(number)-1)+Number(turn==='b'));
        });
        if(matched.length===1)return parsePosition(board,id,matched[0]);
      }
      const last = previous?.id === id ? previous : null;
      const move = last && observed(last,b);
      if (move) {
        const expectedPly=2*(last.full-1)+Number(last.side==='b')+1;
        if ((ply && ply!==expectedPly) || (side && side !== opp(last.side))) return;
        side = opp(last.side);
        castle = last.castle;
        if(move.piece==='k')castle=castle.replace(last.side==='w'?/[KQ]/g:/[kq]/g,'');
        for(const n of [move.from,move.to])castle=castle.replace(({63:'K',56:'Q',7:'k',0:'q'})[n]||'','');
        ep = move.piece==='p'&&Math.abs(move.from-move.to)===16?square((move.from+move.to)/2):'-';
        half = last.b[move.to] || move.piece === 'p' ? 0 : last.half+1;
        full = last.full + Number(last.side === 'b');
      } else {
        // A missed/unverified turn does not prove castling or EP rights.
        // Wait for a complete position or a verified standard start.
        if (layout!==start || ply || (side && side!=='w'))return;
        side='w';castle='KQkq';ep='-';half='0';full='1';
      }
    }
    if (!side || (layout.match(/K/g)||[]).length !== 1 || (layout.match(/k/g)||[]).length !== 1) return;
    if (!/^(K?Q?k?q?|-)$/.test(castle || '-') || !/^(-|[a-h][36])$/.test(ep || '-') ||
        !/^\d+$/.test(half) || !/^[1-9]\d*$/.test(full)) return;
    const fen = [layout,side,castle || '-',ep || '-',half,full].join(' ');
    if(previous?.id===id && previous.fen===fen)return previous;
    const trail=recentPositions(previous,{id,side,full:+full});
    return previous = {id,layout,fen,b,side,trail,castle:castle || '-',ep:ep && ep !== '-' ? index(ep) : null,half:+half,full:+full};
  }

  // Read only what changed on the board. The service replays and validates
  // the recorded history. Never enumerate possible moves in the browser.
  function observed(last,b){
    const from=[],to=[];
    for(let i=0;i<64;i++){
      if(pieceChar(last.b[i])===pieceChar(b[i]))continue;
      if(last.b[i]?.c===last.side)from.push(i);
      if(b[i]?.c===last.side)to.push(i);
    }
    const a=from.length===1?from[0]:from.find(i=>last.b[i].p==='k');
    const z=to.length===1?to[0]:to.find(i=>b[i].p==='k');
    if(a===undefined||z===undefined)return null;
    const piece=last.b[a].p;
    const promo=piece==='p'&&b[z].p!=='p'?b[z].p:'';
    return {from:a,to:z,piece,token:square(a)+square(z)+promo};
  }
  function recentPositions(last,now){
    if(!last||last.id!==now.id)return [];
    // The browser may miss one frame. Only the server can establish which
    // moves actually connect these observations.
    const gap=2*(now.full-last.full)+Number(now.side==='b')-Number(last.side==='b');
    if(gap<1||gap>2)return [];
    return [...last.trail,last.fen].slice(-600);
  }

  function updateSession(){
    try{
      const data=JSON.parse(sessionStorage.getItem('hk_tab_games')||'{}');
      const n=(data.ids||[]).length;
      games.textContent=n+' game'+(n===1?'':'s');
      elapsed.textContent=Math.floor((Date.now()-(data.since||Date.now()))/60000)+' min this tab';
    }catch{games.textContent='Session';elapsed.textContent='Private'}
  }
  function countGame(id){
    try{
      const data=JSON.parse(sessionStorage.getItem('hk_tab_games')||'null')||{since:Date.now(),ids:[]};
      if(!data.ids.includes(id)){data.ids.push(id);sessionStorage.setItem('hk_tab_games',JSON.stringify(data))}
    }catch{}
  }
  async function json(url, options, timeout, signal) {
    const controller = new AbortController(), abort = () => controller.abort();
    if (signal?.aborted) throw new DOMException('Cancelled','AbortError');
    signal?.addEventListener('abort',abort,{once:true});
    const timer = setTimeout(abort,timeout);
    try {
      const result = await fetch(url,{...options,signal:controller.signal,credentials:'omit',redirect:'error'});
      if (!result.ok) {
        const error=new Error(String(result.status));
        if(result.status===422){
          try{
            const detail=(await result.json()).detail;
            if(typeof detail==='string')error.detail=detail;
            if(Array.isArray(detail))error.field=detail[0]?.loc?.[1];
          }catch{}
        }
        if(result.status===429)error.retryAfter=result.headers.get('Retry-After');
        throw error;
      }
      return await result.json();
    } finally { clearTimeout(timer); signal?.removeEventListener('abort',abort); }
  }

  function failureLabel(err){
    if(err.message==='422'){
      if(err.detail==='Game over')return 'Game over';
      if(err.field==='history'||err.field==='observed_positions'||/history/i.test(err.detail||''))return 'Check history';
      if(err.detail==='Expected the computer to move')return 'Check color';
      return 'Check board';
    }
    return ({'401':'Check key','403':'Access denied','429':'Server busy','502':'Bad gateway',
      '503':'Player unavailable','504':'Gateway timeout','Profile mismatch':'Wrong profile',
      'Illegal move':'Illegal move'})[err.message]||(err.name==='AbortError'?'Timed out':
        err instanceof TypeError?'Network error':'Request failed');
  }
  function reportFailure(err){
    const reason=failureLabel(err);
    const code=/^[0-9]{3}$/.test(err.message)?' · '+err.message:'';
    connection.textContent=reason+code;
    output.title=reason+code;
    if(reason==='Game over')show('idle',reason,'Computer practice');
    else show('error',reason,'Tap to retry'+code);
  }
  function retryDelay(err){
    if(err.message==='429'){
      const wait=Number(err.retryAfter??1);
      return Number.isFinite(wait)&&wait>=0&&wait<=2?Math.max(250,wait*1000):null;
    }
    if(['500','502','503','504'].includes(err.message)||err instanceof TypeError||err.name==='AbortError')return 300;
    return null;
  }

  function warm(){
    if(!allowed() || busyWarm)return busyWarm;
    woke=true;
    const seq=++health;
    connection.textContent='Starting server…';
    busyWarm=json(SERVER+'/health',{cache:'no-store'},5000).then(info=>{
      if(seq===health && allowed())connection.textContent=info.ok?'Server ready':'Unavailable';
    }).catch(()=>{if(seq===health && allowed())connection.textContent='Server did not answer'}).finally(()=>{
      busyWarm=null;
      if(allowed())tick();
    });
    return busyWarm;
  }

  // Only trust an explicitly colored, visible clock. Some Play Bots games are untimed.
  function remaining(side){
    const clocks=document.querySelectorAll('.clock-component,.clock-player-turn,[data-clock-color]');
    for(const el of clocks){
      const team=el.dataset.clockColor||color(el);
      if(!el.getClientRects().length||![side,side==='w'?'white':'black'].includes(team))continue;
      const label=el.querySelector('.clock-time-monospace,.clock-time')||el;
      const match=label.textContent.trim().match(/^(?:(\d{1,2}):)?([0-5]?\d(?:\.\d{1,3})?)$/);
      if(match)return Math.round((Number(match[1]||0)*60+Number(match[2]))*1000);
    }
  }

  // Remember observed moves only. A preview, retry or canceled suggestion
  // must never consume the next game's opening choice.
  let seenOpening=null, recentBooks={};
  try{
    const cache=JSON.parse(localStorage.getItem('hk_openings50'));
    if(cache&&typeof cache==='object'&&!Array.isArray(cache))recentBooks=cache;
  }catch{}
  const bookId=(profile,fen)=>profile+' '+fen.split(' ').slice(0,4).join(' ');
  function observeOpening(snap){
    const prev=seenOpening;
    seenOpening=snap;
    if(!prev?.mine||prev.side==='auto'||prev.state.full>4||prev.side!==snap.side||
       prev.board!==snap.board||prev.state.id!==snap.state.id||prev.key===snap.key||
       prev.profile!==settings.personality)return;
    if(snap.state.trail.at(-1)!==prev.state.fen)return;
    const played=observed(prev.state,snap.state.b)?.token;
    if(!tokenOK(played)||played.length!==4)return;
    const keys=[bookId(prev.profile,prev.state.fen)];
    // The server can list both FEN spellings of a double pawn push.
    const normalized=prev.state.fen.replace(/ [a-h][36] /,' - ');
    if(plan?.frames[0].positions.includes(normalized))keys.push(bookId(prev.profile,normalized));
    for(const key of keys){delete recentBooks[key];recentBooks[key]=played}
    recentBooks=Object.fromEntries(Object.entries(recentBooks).slice(-128));
    try{localStorage.setItem('hk_openings50',JSON.stringify(recentBooks))}catch{}
  }
  function openingMemory(snap,profile){
    if(snap.state.full>4)return;
    const recent={};
    function prior(key,state){
      const move=recentBooks[bookId(profile,state.fen)];
      if(typeof move==='string'&&/^[a-h][1-8][a-h][1-8]$/.test(move))recent[key]=move;
    }
    if(snap.mine)prior('now',snap.state);
    return Object.keys(recent).length?recent:undefined;
  }
  function moveBody(snap,personality){
    return {fen:snap.state.fen,observed_positions:snap.state.trail,personality,opening_recent:openingMemory(snap,personality),instant_book:true,time_control:settings.mode,
      clock_ms:remaining(snap.side),
      opponent_clock_ms:remaining(opp(snap.side)),
      target_elo:profiles[personality].target,
      pipeline_version:'multipv_reweight',style_version:'tuned-v1',side:snap.side};
  }

  function snapshot(){
    if(!allowed())return;
    const board=findBoard();if(!board)return;
    const id=board.dataset.gameId||board.closest('[data-game-id]')?.dataset.gameId||
      new URLSearchParams(location.search).get('gameId')||location.pathname;
    const state=readPosition(board,id);if(!state)return;
    const side=settings.side==='auto'?detectSide(board):settings.side;
    const mine=side==='auto'||side===state.side;
    return {board,state,mine,side,profile:settings.personality,mode:settings.mode,key:[id,state.fen,side,settings.personality,settings.mode].join('|')};
  }
  // The server supplies the exact FENs for each step. No client-side move
  // generation, scoring, legality search or substitute response.
  let plan=null, mutedKey='', arrowKind='', submission=0;
  const tokenOK=t=>typeof t==='string'&&/^[a-h][1-8][a-h][1-8][qrbn]?$/.test(t);
  const coords=t=>({from:index(t.slice(0,2)),to:index(t.slice(2,4))});
  const formatMove=u=>u.slice(0,2)+' → '+u.slice(2,4)+(u.length===5?'='+u[4].toUpperCase():'');
  function stopPlan(){
    if(plan?.manual)savedInput.value='';
    plan=null;
  }
  function cancelPlan(){
    discardAhead();
    if(!plan)return;
    // A hidden automatic tail has no authority over the active /move.
    if(!plan.manual&&plan.frames[0].kind==='play'){stopPlan();return}
    mutedKey=plan.key;
    stopPlan();reset();tick();
  }
  window.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!dialog.open)cancelPlan();
  });
  function bindPlan(snap,data,manual){
    const frames=data.frames;
    const validAmber=(f,i)=>i===0&&!manual&&!snap.mine&&settings.speculative==='on'&&
      f.kind==='amber'&&Number.isInteger(f.covered)&&Number.isInteger(f.total)&&
      f.covered>0&&f.covered<f.total&&typeof f.recapture==='boolean'&&
      frames.length<=6&&frames.every((step,n)=>n<2||n%2||step.kind==='red');
    if(data.player!==profiles[snap.profile].player||data.plan_version!==5||data.fen!==snap.state.fen||
       !Array.isArray(frames)||!frames.length||frames.length>12||
       !frames.every((f,i)=>Array.isArray(f.positions)&&f.positions.length&&tokenOK(f.move)&&
         ((i%2===0)===snap.mine?f.kind==='play':
           (f.kind==='red'||validAmber(f,i)||f.kind==='white'&&tokenOK(f.trigger))&&frames[i+1]?.move===f.move))||
       !frames[0].positions.includes(snap.state.fen))return false;
    if(manual)discardAhead();
    stopPlan();
    plan={frames,manual,board:snap.board,id:snap.state.id,side:snap.side,profile:snap.profile,mode:snap.mode,key:snap.key};
    return true;
  }
  function matchPlan(snap){
    if(!plan)return false;
    if(plan.board===snap.board&&plan.id===snap.state.id&&plan.side===snap.side&&
       plan.profile===snap.profile&&plan.mode===snap.mode&&(plan.manual||settings.prepare==='on')&&
       (plan.frames[0].kind!=='amber'||settings.speculative==='on')){
      // A premove may have run before the next browser repaint. Match the
      // resulting position, including counters and rights, even across plies.
      const offset=plan.frames.findIndex(f=>f.positions.includes(snap.state.fen));
      if(offset>=0){
        plan.frames.splice(0,offset);
        plan.key=snap.key;
        return true;
      }
    }
    stopPlan();return false;
  }
  function drawPlan(snap){
    reset();lastKey=snap.key;
    const first=plan.frames[0];
    const tokens=plan.frames.filter(f=>f.kind==='red'||f.kind==='amber').map(f=>f.move);
    arrowKind=first.kind==='play'?'ready':first.kind==='red'?'queue':first.kind==='amber'?'speculative':'preview';
    suggestion=coords(first.move);
    output.title=plan.frames.filter(f=>f.kind==='play').map(f=>f.move).join(' → ')+' · Tap to cancel';
    if(first.kind==='amber')output.title+=' · Legal after '+first.covered+' of '+first.total+' opposing replies. Can cancel.';
    const caption=first.kind==='amber'?(first.recapture?'Retake':'Risk')+' · '+first.covered+'/'+first.total+' replies':
      first.kind==='red'?tokens.length+' premove'+(tokens.length===1?'':'s')+' · all replies':
      first.kind==='white'?(plan.manual?'Saved if ':'Only if ')+first.trigger:
      'Saved · play';
    show('ready',formatMove(first.move),caption);
    if(snap.mine)countGame(snap.state.id);
    paint(snap);
  }
  async function fetchPlan(snap,mode,moves,signal){
    const body={...moveBody(snap,snap.profile),plan_version:5,plan_mode:mode,plan_moves:moves};
    if(mode==='auto'){
      body.preview_clock_ms=remaining(snap.side);
      body.speculative_endgames=settings.speculative==='on';
    }
    if(mode==='auto'&&snap.state.full<=4){
      const prefix=snap.profile+' ';
      body.past_openings=Object.fromEntries(Object.entries(recentBooks)
        .filter(([k,v])=>k.startsWith(prefix)&&k.length<=prefix.length+100&&tokenOK(v)&&v.length===4).slice(-128)
        .map(([k,v])=>[k.slice(prefix.length),v]));
    }
    return json(SERVER+'/premoves',{
      method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json','X-Move-Key':credential},
      body:JSON.stringify(body)
    },mode==='auto'?3000:6000,signal);
  }
  // The server supplies the exact successor FEN. Fetch while the player is still
  // considering the live arrow, without changing that arrow or its request.
  let staged=null;
  function discardAhead(){
    staged?.job.abort();
    staged=null;
  }
  function stageAhead(snap,d){
    const future=d.ahead;
    if(settings.prepare!=='on'||!future||plan?.manual||document.hidden)return;
    if(plan?.frames[0].move===d.uci&&plan.frames.length>1)return;
    const positions=future.positions;
    if(!Array.isArray(positions)||!positions.length||positions.length>2||
       !positions.every(f=>typeof f==='string'&&f.split(' ').length===6))return;
    discardAhead();
    const fen=positions[0];
    const state={id:snap.state.id,fen,full:Number(fen.split(' ')[5]),
      trail:[...snap.state.trail,snap.state.fen].slice(-600)};
    const job=new AbortController();
    const first=future.frames?.[0]?.kind==='amber'&&settings.speculative!=='on'?[]:future.frames;
    const entry=staged={job,snap,positions,first,fen};
    entry.promise=fetchPlan({...snap,mine:false,state},'auto',[],job.signal)
      .then(data=>entry.data=data).catch(()=>null);
  }
  function useAhead(snap){
    const entry=staged;
    if(!entry)return false;
    const prev=entry.snap;
    if(settings.prepare!=='on'||prev.board!==snap.board||prev.state.id!==snap.state.id||prev.mode!==snap.mode||
       prev.profile!==snap.profile||prev.side!==snap.side||!entry.positions.includes(snap.state.fen)||
       snap.state.trail.at(-1)!==prev.state.fen){
      discardAhead();return false;
    }
    const first=entry.first;
    function apply(data){
      if(!data||data.fen!==entry.fen)return false;
      // A late response can add steps, but can never swap an announced move.
      if(first?.length&&(data.frames?.[0]?.kind!==first[0].kind||data.frames[0].move!==first[0].move||
         data.frames[0].covered!==first[0].covered||data.frames[0].total!==first[0].total))return false;
      if(!bindPlan(snap,{...data,fen:snap.state.fen},false))return false;
      drawPlan(snap);return true;
    }
    if(entry.data&&apply(entry.data)){discardAhead();return true}
    if(first?.length)apply({fen:entry.fen,player:profiles[snap.profile].player,plan_version:5,frames:first});
    const shown=plan;
    entry.promise.then(data=>{
      if(staged!==entry)return;
      staged=null;
      if(entry.job.signal.aborted||document.hidden||!allowed()||lastKey!==snap.key||
         plan!==shown||snapshot()?.key!==snap.key||findBoard()!==snap.board)return;
      if(!apply(data)&&!shown)prepareReply(snap);
    });
    return true;
  }
  async function prepareReply(snap){
    if(settings.prepare!=='on')return;
    if(!credential){show('idle','Connect','Existing move key');return}
    const job=pending=new AbortController();
    const current=()=>pending===job&&!job.signal.aborted&&!document.hidden&&allowed()&&
      lastKey===snap.key&&snapshot()?.key===snap.key&&findBoard()===snap.board&&!plan;
    try{
      // The service yields to live moves. Retry an empty speculative result
      // once, only while still waiting with no plan on this exact board.
      for(let attempt=0;attempt<2;attempt++){
        let delay=240;
        try{
          const data=await fetchPlan(snap,'auto',[],job.signal);
          if(!current())return;
          if(bindPlan(snap,data,false)){drawPlan(snap);return}
          if(attempt||data.frames?.length!==0)return;
        }catch(error){
          if(!current())return;
          if(attempt||(delay=retryDelay(error))===null)throw error;
        }
        await new Promise(resolve=>setTimeout(resolve,delay));
        if(!current())return;
      }
    }catch(err){
      if(pending===job&&!job.signal.aborted&&lastKey===snap.key){
        reportFailure(err);
      }
    }finally{if(pending===job)pending=null}
  }
  function reset(){
    arrowKind='';
    pending?.abort();pending=null;lastKey='';suggestion=null;drawing='';output.title='';overlay.clear();
  }
  function paint({board}){
    if(!suggestion)return;
    const geometry=[board.getBoundingClientRect().width,flipped(board),board.getAttribute('orientation')].join('|');
    const amber=arrowKind==='speculative';
    const tokens=arrowKind==='queue'||amber?plan.frames.filter(f=>f.kind==='red'||f.kind==='amber').map(f=>f.move):[];
    const follow=arrowKind==='ready'&&plan?.frames[1]?.kind==='white'?plan.frames[1].move:null;
    const count=tokens.length||1+Number(!!follow);
    if(drawing===geometry&&board===overlay.board&&overlay.svg?.isConnected&&overlay.svg.querySelectorAll('line').length===count)return;
    overlay.clear();drawing=geometry;
    if(tokens.length){
      for(const token of tokens){
        const {from,to}=coords(token);
        // Every continuation depends on the speculative first move.
        overlay.arrow(from,to,amber?'#ffb000':'#ff4242');
      }
      if(tokens.length>1)tokens.forEach((token,i)=>overlay.badge(coords(token).from,i+1,token,amber));
      return;
    }
    if(follow)overlay.arrow(coords(follow).from,coords(follow).to,'#ffffff',{dashed:true});
    const conditional=arrowKind==='preview';
    overlay.arrow(suggestion.from,suggestion.to,conditional?'#ffffff':profiles[settings.personality].color,{dashed:conditional});
  }
  let ourTurn=true, lastBoard=null;
  async function tick(){
    if(!allowed()){
      discardAhead();stopPlan();seenOpening=null;previous=null;parsed=null;
      if(lastKey||pending)reset();
      host.hidden=true;
      return;
    }
    host.hidden=false;
    if(document.hidden)return;
    let snap;
    try{snap=snapshot()}catch{}
    if(!snap){
      if(plan&&!plan.board.isConnected)stopPlan();
      if(staged&&!staged.snap.board.isConnected)discardAhead();
      if(lastKey||pending)reset();
      show('idle','No board','Computer practice');return;
    }
    const {state,mine,key}=snap;
    ourTurn=mine;
    observeOpening(snap);
    if(mutedKey!==key)mutedKey='';
    if(lastBoard!==snap.board||lastGame!==state.id)reset();
    lastBoard=snap.board;lastGame=state.id;
    const side=state.side==='w'?'White':'Black';
    if(lastKey===key){paint(snap);return}
    if(matchPlan(snap)){
      if(!mine||plan.manual){discardAhead();drawPlan(snap);return}
      // Automatic forecasts never replace a live turn. Keep a multi-step
      // tail only while the board follows its verified continuation.
      if(plan.frames.length===1)stopPlan();
    }
    if(mine)discardAhead();
    if(snap.side==='auto'){reset();show('idle','Set color','Settings');return}
    if(!mine){
      reset();lastKey=key;
      show('idle','Waiting',side+' to move');
      if(mutedKey!==key&&!useAhead(snap))prepareReply(snap);
      return;
    }
    if(lastKey)reset();
    if(!credential){show('idle','Connect','Existing move key');return;}
    // Health probes from Settings must never block a live move.
    reset();lastKey=key;
    const job=pending=new AbortController(),personality=settings.personality,p=profiles[personality];
    const requestMode=settings.mode, started=performance.now();
    const current=()=>allowed()&&!job.signal.aborted&&pending===job&&
      snapshot()?.key===key&&findBoard()===snap.board;
    show('busy','Thinking…',side);
    connection.textContent='Requesting move…';
    try{
      const request=()=>json(SERVER+'/move',{
        method:'POST',cache:'no-store',
        headers:{'Content-Type':'application/json','X-Move-Key':credential},
        body:JSON.stringify({...moveBody(snap,personality),plan_ahead:settings.prepare==='on',
          speculative_endgames:settings.prepare==='on'&&settings.speculative==='on',
          preview_clock_ms:settings.prepare==='on'?remaining(snap.side):undefined})
      },requestMode==='bullet'?4200:12000,job.signal);
      let d;
      try{d=await request()}
      catch(error){
        if(!current())return;
        const wait=retryDelay(error);
        if(wait===null)throw error;
        show('busy','Retrying…',error.message==='429'?'Player busy':failureLabel(error));
        await new Promise(resolve=>setTimeout(resolve,wait));
        if(!current())return;
        if(document.hidden){reset();return}
        d=await request();
      }
      if(!current())return;
      const matches=d.backend_selector==='alter-ego-v1'&&d.player===p.player&&d.backend_model==='toby-2.1';
      if(!matches||d.personality!==personality||d.style_version!=='tuned-v1')throw Error('Profile mismatch');
      if(!tokenOK(d.uci))throw Error('Illegal move');
      const move=coords(d.uci);
      drawing='';arrowKind='engine';suggestion=move;
      const ms=Math.round(performance.now()-started);
      const source=d.forced?'Only move':d.book_count>0?'Gaby':d.adapter?'Toby · '+p.name:'Toby 2.1';
      connection.textContent=source+' · '+ms+' ms';
      output.title=p.name+' · '+source+' · '+d.uci+' · '+ms+' ms total';
      show('ready',formatMove(d.uci),source+' · '+ms+' ms');
      paint(snap);countGame(state.id);
      stageAhead(snap,d);
    }catch(err){
      if(!current())return;
      reportFailure(err);
    }finally{
      if(pending===job)pending=null;
    }
  }

  window.addEventListener('storage',e=>{if(e.key?.startsWith('hk_')&&(Object.hasOwn(settings,e.key.slice(3))||e.key.startsWith('hk_profile_'))){restore();restoreProfile();highlight();reset();tick()}});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick();else if((pending||staged)&&!ourTurn){discardAhead();reset()}});
  setInterval(()=>{if(dialog.open)updateSession()},1000);
  function loop(){
    tick();
    // Some boards update the game object before they mutate the piece tiles.
    const quick=!document.hidden&&(staged||plan?.frames.length>2);
    setTimeout(loop,quick?32:settings.mode==='bullet'?(ourTurn?70:65):(ourTurn?120:260));
  }
  loop();
})();
