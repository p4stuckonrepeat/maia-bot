// ==UserScript==
// @name         Hiraku
// @description  Tal and Hikaru for Chess.com Play Bots.
// @namespace    local
// @version      6.5.0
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
    prepare:{on:'On',off:'Off'},position:{top:'Top',bottom:'Bottom'}};
  const settings = {side:'auto',mode:'rapid',personality:'tal',position:'top',prepare:'on'};
  function restore(){
    for(const k of Object.keys(settings)){
      try {
        const v=localStorage.getItem('hk_'+k);
        if(Object.hasOwn(k==='personality'?profiles:choices[k],v)) settings[k]=v;
      } catch {}
    }

  }
  function bulletPreset(){
    return settings.mode==='bullet' && settings.personality==='hiraku';
  }
  function canPlan(){
    return settings.prepare==='on' && (bulletPreset() ||
      (settings.mode==='rapid' && settings.personality==='tal'));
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
  let busyWarm=null,savedMove='',lastGame='';
  function choose(k,v){
    if(settings[k]===v)return;
    settings[k]=v;
    if(k==='mode')restoreProfile();
    if(k==='personality'){
        try{localStorage.setItem('hk_profile_'+settings.mode,v)}catch{}
    }
    try{localStorage.setItem('hk_'+k,v)}catch{}
    if(['mode','personality','side'].includes(k)){clearPremove();stopQueue()}
    if(k==='prepare'&&!queue?.manual)stopQueue();
    mutedKey='';
    highlight(); reset(); tick();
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
  add(legend,'span','white','⇢  Conditional');
  add(sheet,'small','note','Red means legal against every reply. White needs the shown reply. Your turn uses the profile color. Play manually. Tap the move or press Esc to cancel.');
  for(const [k,title] of Object.entries({mode:'Time control',side:'Your color',position:'Toolbar',prepare:'Plan replies'})){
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
  savedForm.onsubmit=e=>{
    e.preventDefault();
    const parts=savedInput.value.trim().toLowerCase().split(/\s+/);
    const invalid=message=>{
      savedInput.setCustomValidity(message);
      savedInput.reportValidity();
    };
    if(parts.length>12 || parts.some(m=>!/^[a-h][1-8][a-h][1-8][qrbn]?$/.test(m))){
      return invalid('Use moves like g1f3, separated by spaces');
    }
    const snap=snapshot();
    if(!snap || snap.side==='auto')return invalid('Check the board and choose your color');
    if(e.submitter===queueSave||(parts.length===1&&!snap.mine)){
      if(parts.length>6)return invalid('Queue up to six of your own moves');
      let state=snap.state;
      const offset=Number(snap.mine);
      if(offset){
        const move=genMoves(state).find(m=>uci(m)===parts[0]);
        if(!move)return invalid('Illegal first move');
        state=project(state,move);
      }
      const safe=proveQueue(state,parts.slice(offset)).length+offset;
      if(safe!==parts.length)return invalid('Cannot guarantee '+parts[safe]+' against all replies. Shorten the queue or save an exact line.');
      clearPremove();startQueue(snap,parts,true);
      dismiss();reset();tick();return;
    }else{
      if(parts.length%2!==Number(snap.mine))return invalid('End the line with your move');
      let state=snap.state;
      for(const token of parts){
        const move=genMoves(state).find(m=>uci(m)===token);
        if(!move)return invalid('Illegal continuation at '+token);
        state=project(state,move);
      }
    }
    const trigger=!snap.mine&&parts.length>1?parts.shift():'';
    stopQueue();savePremove(parts.shift(),snap,trigger,parts);
    dismiss();reset();tick();
  };
  savedInput.oninput=()=>savedInput.setCustomValidity('');
  savedClear.onclick=()=>{if(queue)cancelQueue();else{clearPremove();reset();tick()}};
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
  dialog.onclick=e=>{if(e.target===dialog)dismiss()};
  output.onclick=()=>{
    if(queue){cancelQueue();return}
    if(preview||arrowKind==='ready'){cancelPreview();return}
    if(arrowKind==='saved'){clearPremove();reset();tick();return}
    if(failed&&credential){reset();tick()}else openSettings();
  };
  form.onsubmit=e=>{
    e.preventDefault();if(!input.value.trim())return;
    credential=input.value.trim();
    try{if(typeof GM_setValue==='function')GM_setValue(KEY_NAME,credential)}catch{}
    dismiss();highlight();reset();tick();
  };
  forget.onclick=()=>{credential='';try{if(typeof GM_deleteValue==='function')GM_deleteValue(KEY_NAME)}catch{}failed=false;input.value='';connection.textContent='Disconnected';highlight();reset();tick()};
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
    badge(from,order,token){
      const {x,y,size}=this.coord(from);
      const group=document.createElementNS(this.svg.namespaceURI,'g');
      group.setAttribute('transform','translate('+(x-size*.28)+' '+(y-size*.28)+')');
      group.setAttribute('data-premove',token);
      const circle=document.createElementNS(this.svg.namespaceURI,'circle');
      circle.setAttribute('r',Math.max(8,size*.16));
      circle.setAttribute('fill','#ab1224');circle.setAttribute('stroke','#fff');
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
  const dirs = {n:[[-2,-1],[-2,1],[-1,-2],[-1,2],[1,-2],[1,2],[2,-1],[2,1]],
    b:[[-1,-1],[-1,1],[1,-1],[1,1]], r:[[-1,0],[1,0],[0,-1],[0,1]]};
  dirs.q = dirs.k = [...dirs.r,...dirs.b];
  function inCheck(b, side) {
    const king = b.findIndex(p=>p?.p === 'k' && p.c === side);
    for (const kind of ['n','b','r']) for (const [dr,df] of dirs[kind]) {
      for (let d=1; d<=7; d++) {
        const r = (king>>3)+d*dr, f = (king&7)+d*df;
        if (r<0 || r>7 || f<0 || f>7) break;
        const p = b[8*r+f];
        if (p && p.c !== side) {
          if (p.p === kind) return true;
          if (kind !== 'n' && (p.p === 'q' || (d === 1 && p.p === 'k'))) return true;
          if (kind === 'b' && d === 1 && p.p === 'p' && dr === (side === 'w' ? -1 : 1)) return true;
        }
        if (p || kind === 'n') break;
      }
    }
    return false;
  }
  function genMoves(state,origin=null,target=null) {
    const {b,side,ep,castle} = state, moves = [], white = side === 'w';
    for (let from=origin??0; from<(origin===null?64:origin+1); from++) {
      if (b[from]?.c !== side) continue;
      const kind = b[from].p, r = from>>3, f = from&7;
      if (kind === 'p') {
        const step = white ? -8 : 8, ahead = from+step;
        if (ahead<0 || ahead>63) continue;
        for (const df of [0,-1,1]) {
          const to = ahead+df, capture = b[to]?.c === opp(side);
          const passant = !!df && to === ep && !b[to] && b[to-step]?.p === 'p' && b[to-step].c !== side;
          if (f+df<0 || f+df>7 || (df ? !capture && !passant : !!b[to])) continue;
          for (const promo of (to<8 || to>=56 ? 'qrbn' : ['']))
            moves.push({from,to,promo,cap:capture || passant,ep:passant});
          if (!df && r === (white ? 6 : 1) && !b[to+step]) moves.push({from,to:to+step,double:true,cap:false});
        }
      } else for (const [dr,df] of dirs[kind]) {
        for (let y=r+dr,x=f+df; y>=0 && y<8 && x>=0 && x<8; y+=dr,x+=df) {
          const to = y*8+x;
          if (b[to]?.c !== side) moves.push({from,to,cap:!!b[to]});
          if (b[to] || kind === 'n' || kind === 'k') break;
        }
      }
    }
    const home = side === 'w' ? 60 : 4;
    if ((origin===null||origin===home) && castle && b[home]?.p === 'k' && b[home].c === side && !inCheck(b, side)) {
      for (const dir of [-1,1]) {
        const right = (side === 'w' ? 'QK' : 'qk')[dir > 0 ? 1 : 0];
        const rook = b[home + (dir > 0 ? 3 : -4)];
        if (!castle.includes(right) || rook?.p !== 'r' || rook.c !== side || b[home+dir] ||
            b[home+2*dir] || (dir < 0 && b[home-3])) continue;
        if (!inCheck(applyMove(state, {from:home,to:home+dir}).b,side))
          moves.push({from:home,to:home+2*dir,castle:right,cap:false});
      }
    }
    return moves.filter(m => (target===null||target===m.to)&&!inCheck(applyMove(state, m).b, side));
  }

  function applyMove(state, m) {
    const b = state.b.slice(), {from,to} = m, p = b[from];
    b[from] = null; b[to] = m.promo ? {p:m.promo,c:p.c} : p;
    if (m.ep) b[to + (p.c === 'w' ? 8 : -8)] = null;
    if (m.castle) {
      const rook = from + (to > from ? 3 : -4);
      b[(from+to)/2] = b[rook]; b[rook] = null;
    }
    let castle = state.castle || '';
    if (p.p === 'k') castle = castle.replace(p.c === 'w' ? /[KQ]/g : /[kq]/g, '');
    for (const sq of [from,to]) castle = castle.replace(({63:'K',56:'Q',7:'k',0:'q'})[sq] || '', '');
    return {b,side:opp(p.c),ep:m.double ? (from+to)/2 : null,castle};
  }

  const square = n => FILES[n & 7] + (8-(n >> 3));
  const index = s => (8-Number(s[1]))*8 + FILES.indexOf(s[0]);
  const uci = m => square(m.from)+square(m.to)+(m.promo || '');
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
    let [layout,side,castle,ep,half='0',full='1'] = typeof raw === 'string' ? raw.trim().split(/\s+/) : [];
    let b = [];
    if (layout && /^[wb]$/.test(side)) {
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
      if (previous?.id === id && previous.layout === layout && (!side || side === previous.side)) return previous;
      const last = previous?.id === id ? previous : null;
      const move = last && genMoves(last).find(m=>placement(applyMove(last,m).b) === layout);
      if (move) {
        const next = applyMove(last,move);
        if (side && side !== next.side) return;
        side = next.side; castle = next.castle; ep = next.ep === null ? '-' : square(next.ep);
        half = move.cap || last.b[move.from].p === 'p' ? 0 : last.half+1;
        full = last.full + Number(last.side === 'b');
      } else {
        side ||= ply ? (ply%2 ? 'b':'w') : layout === start ? 'w' : null;
        castle = layout === start && !ply ? 'KQkq' : '-';
        full = 1+Math.floor(ply/2);
      }
    }
    if (!side || (layout.match(/K/g)||[]).length !== 1 || (layout.match(/k/g)||[]).length !== 1) return;
    if (!/^(K?Q?k?q?|-)$/.test(castle || '-') || !/^(-|[a-h][36])$/.test(ep || '-') ||
        !/^\d+$/.test(half) || !/^[1-9]\d*$/.test(full)) return;
    const fen = [layout,side,castle || '-',ep || '-',half,full].join(' ');
    if(previous?.id===id && previous.fen===fen)return previous;
    const trail=recentMoves(previous,{id,layout,side,castle:castle||'-',ep,half:+half,full:+full});
    return previous = {id,layout,fen,b,side,trail,castle:castle || '-',ep:ep && ep !== '-' ? index(ep) : null,half:+half,full:+full};
  }

  // Only keep contiguous, observed moves. A new game or missed ply starts fresh.
  function recentMoves(last, now){
    if(!last || last.id!==now.id || last.side===now.side ||
       now.full!==last.full+Number(last.side==='b'))return [];
    for(const move of genMoves(last)){
      const next=applyMove(last,move);
      if(placement(next.b)!==now.layout || (next.castle||'-')!==now.castle)continue;
      const half=move.cap || last.b[move.from].p==='p' ? 0 : last.half+1;
      if(half!==now.half || (now.ep!=='-' && (next.ep===null || square(next.ep)!==now.ep)))continue;
      // python-chess compares FENs using only legal en passant targets.
      if(now.ep==='-' && next.ep!==null && genMoves(next).some(reply=>reply.ep))continue;
      return [...last.trail,{fen:last.fen,move:uci(move)}].slice(-600);
    }
    return [];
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
        if(result.status===429)error.retryAfter=result.headers.get('Retry-After');
        throw error;
      }
      return await result.json();
    } finally { clearTimeout(timer); signal?.removeEventListener('abort',abort); }
  }

  function warm(){
    if(!allowed() || busyWarm)return busyWarm;
    woke=true;
    const seq=++health;
    connection.textContent='Starting server…';
    busyWarm=json(SERVER+'/health',{cache:'no-store'},60000).then(info=>{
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
    const entry=snap.state.trail.at(-1);
    let played=entry?.fen===prev.state.fen?entry.move:null;
    if(!played&&snap.mine&&snap.state.full===prev.state.full+1){
      // A quick pair of moves may have landed between observations.
      const hits=genMoves(prev.state).filter(m=>{
        const next=project(prev.state,m);
        return genMoves(next).some(reply=>samePosition(project(next,reply),snap.state));
      });
      if(hits.length===1)played=uci(hits[0]);
    }
    if(!played)return;
    const key=bookId(prev.profile,prev.state.fen);
    delete recentBooks[key];recentBooks[key]=played;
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
    else for(const m of genMoves(snap.state))prior(uci(m),project(snap.state,m));
    return Object.keys(recent).length?recent:undefined;
  }
  function moveBody(snap,personality){
    const trail=snap.state.trail;
    const history=trail.length ? {root_fen:trail[0].fen,moves:trail.map(t=>t.move)} : undefined;
    return {fen:snap.state.fen,history,personality,opening_recent:openingMemory(snap,personality),instant_book:true,time_control:settings.mode,
      clock_ms:bulletPreset()?remaining(snap.side):undefined,
      opponent_clock_ms:bulletPreset()?remaining(opp(snap.side)):undefined,
      target_elo:profiles[personality].target,
      pipeline_version:'multipv_reweight',style_version:'tuned-v1',side:snap.side};
  }

  function findPremove(state,move,trigger){
    for(const reply of genMoves(state)){
      if(trigger && uci(reply)!==trigger)continue;
      const response=genMoves(applyMove(state,reply)).find(m=>uci(m)===move);
      if(response)return response;
    }
  }

  let savedAt=null, arrowKind='', savedTrigger='', continuation=[];
  function savePremove(move,snap,trigger='',tail=[]){
    savedAt={...snap,profile:settings.personality,mode:settings.mode};
    savedMove=move;savedTrigger=trigger;
    continuation=tail;
    savedInput.value=[trigger,move,...tail].filter(Boolean).join(' ');
    savedInput.setCustomValidity('');
  }
  function clearPremove(){
    savedAt=null;continuation=[];savedMove='';savedTrigger='';savedInput.value='';savedInput.setCustomValidity('');
  }
  function fastReply(previous,snap){
    // A fast computer reply may arrive before the next polling tick.
    if(!previous.mine||!snap.mine||continuation.length<2||previous.board!==snap.board||
       previous.side!==snap.side||previous.state.id!==snap.state.id||
       previous.state.full+1!==snap.state.full)return false;
    const ours=genMoves(previous.state).find(m=>uci(m)===savedMove);
    if(!ours)return false;
    const next=project(previous.state,ours);
    const theirs=genMoves(next).find(m=>uci(m)===continuation[0]);
    return theirs&&samePosition(project(next,theirs),snap.state);
  }
  function followedLine(previous,snap){
    return continuation.length>=2&&previous.mine&&!snap.mine&&previous.board===snap.board&&
      previous.state.id===snap.state.id&&previous.side===snap.side&&
      genMoves(previous.state).some(m=>uci(m)===savedMove&&samePosition(project(previous.state,m),snap.state));
  }
  function isReply(previous,snap){
    return previous.board===snap.board && previous.state.id===snap.state.id &&
      previous.side===snap.side && !previous.mine && snap.mine &&
      genMoves(previous.state).some(m=>(!savedTrigger || uci(m)===savedTrigger) &&
        samePosition(project(previous.state,m),snap.state));
  }
  // Project only one fully legal move. Handles promotions, castling, the
  // halfmove counter and both common FEN conventions for en passant.
  function project(state, move){
    const next=applyMove(state,move);
    const layout=placement(next.b), castle=next.castle||'-';
    const half=move.cap||state.b[move.from].p==='p'?0:state.half+1;
    const full=state.full+Number(state.side==='b');
    const ep=next.ep!==null && genMoves(next).some(m=>m.ep)?next.ep:null;
    const fen=[layout,next.side,castle,ep===null?'-':square(ep),half,full].join(' ');
    const trail=[...state.trail,{fen:state.fen,move:uci(move)}].slice(-600);
    return {...next,id:state.id,layout,castle,half,full,ep,fen,trail};
  }
  function samePosition(expected,actual){
    if(expected.fen===actual.fen)return true;
    if(expected.layout!==actual.layout||expected.side!==actual.side||
       expected.castle!==actual.castle||expected.half!==actual.half||expected.full!==actual.full)return false;
    return expected.ep===actual.ep||(!genMoves(expected).some(m=>m.ep)&&!genMoves(actual).some(m=>m.ep));
  }
  // A red prefix must work against the whole tree, not just one predicted line.
  // Merge identical positions and stop *before* any unfinished level.
  function queueStep(state,move){
    const next=applyMove(state,move);
    next.half=move.cap||state.b[move.from].p==='p'?0:state.half+1;
    return next;
  }
  function queueKey(state){
    return placement(state.b)+' '+state.side+' '+state.castle+' '+state.ep+' '+state.half;
  }
  function available(state,origin=null,target=null){
    if(state.half>=100)return [];
    const men=state.b.filter(p=>p&&p.p!=='k');
    if(!men.length||men.length===1&&'bn'.includes(men[0].p))return [];
    if(men.every(p=>p.p==='b')){
      const colors=new Set();
      state.b.forEach((p,i)=>{if(p?.p==='b')colors.add(((i>>3)+i)%2)});
      if(colors.size===1)return [];
    }
    return genMoves(state,origin,target);
  }
  function allReplies(frontier,budget){
    const turns=new Map();
    for(const state of frontier){
      const replies=available(state);
      if(!replies.length||replies.length>budget.left)return null;
      budget.left-=replies.length;
      for(const move of replies){
        const next=queueStep(state,move), key=queueKey(next);
        if(!turns.has(key))turns.set(key,next);
      }
    }
    return [...turns.values()];
  }
  function throughEvery(turns,token,automatic){
    const frontier=[], from=index(token.slice(0,2)), to=index(token.slice(2,4));
    // A single illegal branch rules out the idea. Check that first,
    // before spending the bullet clock on exchanges in other branches.
    const moves=[];
    for(const turn of turns){
      const move=available(turn,from,to).find(m=>uci(m)===token);
      if(!move)return null;
      moves.push(move);
    }
    for(let i=0;i<turns.length;i++){
      const turn=turns[i],move=moves[i],after=queueStep(turn,move);
      if(automatic){
        const replies=genMoves(after);
        if(!replies.length&&!inCheck(after.b,after.side))return null;
        const gain=(move.cap?value[turn.b[move.to]?.p]||1:0)+(move.promo?8:0);
        for(const reply of replies){
          if(reply.promo||reply.ep)return null;
          const counter=applyMove(after,reply);
          if(inCheck(counter.b,counter.side)&&!genMoves(counter).length)return null;
          // Allow a fair trade if a legal recapture exists. A defended
          // minor piece isn't hanging simply because it can be exchanged.
          if(reply.cap){
            const loss=value[after.b[reply.to].p]-gain;
            if(loss>0&&(reply.to===move.to||loss>1)){
              if(value[after.b[reply.from].p]<loss||
                 !genMoves(counter,null,reply.to).some(r=>r.cap))return null;
            }
          }
        }
      }
      frontier.push(after);
    }
    return frontier;
  }
  const distance=(a,b)=>Math.max(Math.abs((a&7)-(b&7)),Math.abs((a>>3)-(b>>3)));
  // Area behind the rook and queen barriers around a lone king. The king
  // can't cross one of those ranks/files without taking the piece.
  function boxArea(turn,enemy){
    const king=turn.b.findIndex(p=>p?.c===enemy&&p.p==='k');
    let area=1;
    for(const axis of [sq=>sq&7,sq=>sq>>3]){
      let lo=-1,hi=8;
      turn.b.forEach((p,sq)=>{
        if(!p||p.c===enemy||!'rq'.includes(p.p))return;
        if(axis(sq)<axis(king))lo=Math.max(lo,axis(sq));
        if(axis(sq)>axis(king))hi=Math.min(hi,axis(sq));
      });
      area*=hi-lo-1;
    }
    return area;
  }
  function ladderIdeas(turns){
    const enemy=opp(turns[0].side);
    const sizes=turns.map(turn=>boxArea(turn,enemy));
    const ranked=[];
    for(const m of available(turns[0])){
      const piece=turns[0].b[m.from].p;
      if(!'rqk'.includes(piece))continue;
      let worst=64;
      for(let i=0;i<turns.length;i++){
        const turn=turns[i];
        if(turn.b[m.to]||turn.b[m.from]?.p!==piece){worst=0;break}
        if(piece==='k'){
          // Bring the king up for mate only if every escape leaves it closer.
          const target=turn.b.findIndex(p=>p?.c===enemy&&p.p==='k');
          const gain=distance(m.from,target)-distance(m.to,target);
          worst=Math.min(worst,gain);
          if(worst<=0)break;
          continue;
        }
        const after=applyMove(turn,m);
        const win=inCheck(after.b,enemy)&&!genMoves(after).length;
        worst=Math.min(worst,win?65:sizes[i]-boxArea(after,enemy));
        if(worst<=0)break;
      }
      if(worst>0)ranked.push([worst,uci(m)]);
    }
    return ranked.sort((a,b)=>b[0]-a[0]).map(x=>x[1]);
  }
  function ladder(state){
    return state.b.filter(p=>p?.c===state.side).length===1&&
      !state.b.some(p=>p?.p==='p')&&state.b.some(p=>p&&'rq'.includes(p.p));
  }
  function raceIdeas(turn){
    const us=turn.side, dir=us==='w'?-1:1, ideas=[];
    const pawns=[];
    turn.b.forEach((p,sq)=>{if(p?.p==='p')pawns.push(sq)});
    const passed=sq=>!pawns.some(other=>turn.b[other].c!==us&&
      Math.abs((other&7)-(sq&7))<=1&&dir*((other>>3)-(sq>>3))>0);
    for(const m of available(turn)){
      if(m.cap||m.promo&&m.promo!=='q')continue;
      const piece=turn.b[m.from].p;
      if(piece==='p'&&passed(m.from)){
        const left=us==='w'?m.to>>3:7-(m.to>>3);
        ideas.push([100-left,uci(m)]);
      }
      if(piece==='k'&&!turn.b.some(p=>p&&'qr'.includes(p.p))){
        // Escort our most advanced passer, or get in front of theirs.
        for(const sq of pawns){
          const ours=turn.b[sq].c===us;
          if(ours&&!passed(sq))continue;
          if(!ours&&pawns.some(other=>turn.b[other].c===us&&
            Math.abs((other&7)-(sq&7))<=1&&dir*((other>>3)-(sq>>3))<0))continue;
          const target=sq+(ours?dir:-dir)*8;
          if(distance(m.to,target)>=distance(m.from,target))continue;
          if(ours&&(m.to&7)===(sq&7))continue;
          const cost=distance(m.to,target);
          ideas.push([(ours?20:30)-cost,uci(m)]);
        }
      }
    }
    return [...new Set(ideas.sort((a,b)=>b[0]-a[0]).map(x=>x[1]))];
  }
  const value={p:1,n:3,b:3,r:5,q:9,k:100};
  const centerCost=s=>Math.abs((s&7)-3.5)+Math.abs((s>>3)-3.5);
  // Generate proposals only. No positional score can bypass throughEvery.
  function practicalIdeas(state,turns){
    const turn=turns[0], us=turn.side, dir=us==='w'?-1:1;
    const ending=state.b.filter(Boolean).length<=14;
    const ideas=new Map();
    const add=(token,n)=>{if(n>0)ideas.set(token,Math.max(n,ideas.get(token)||0))};
    const pieces=state.b.flatMap((p,i)=>p?[i]:[]);
    const enemyKing=pieces.find(s=>state.b[s].p==='k'&&state.b[s].c!==us);
    const pawns=pieces.filter(s=>state.b[s].p==='p');
    const onlyKing=ladder(state);
    if(onlyKing)ladderIdeas(turns).forEach((token,i)=>add(token,135-i));
    else if(ending)raceIdeas(turn).forEach((token,i)=>add(token,115-i));
    for(const m of available(turn)){
      if(m.promo&&m.promo!=='q')continue;
      const {from,to}=m, token=uci(m), kind=turn.b[from].p;
      const central=centerCost(from)-centerCost(to);
      const advance=dir*((to>>3)-(from>>3));
      const progress=us==='w'?7-(to>>3):to>>3;
      const closer=s=>distance(from,s)-distance(to,s);
      // A capture on one hypothetical branch alone isn't a reason to commit.
      if(m.cap&&turns.every(t=>t.b[to]?.c===state.side))
        add(token,150+10*Math.min(...turns.map(t=>value[t.b[to].p]))-(kind==='k'?0:value[kind]));
      if(m.promo)add(token,260);
      if(m.castle)add(token,97);
      if(kind==='p'&&!m.cap){
        const file=to&7;
        if(ending||file===3||file===4)add(token,35+progress*3+advance+central);
        else if((file===1||file===6)&&progress===2&&turn.b[from-dir*8+(file===1?1:-1)]?.p==='b')add(token,18);
      }
      if(!onlyKing&&(kind==='b'||kind==='n')){
        const develop=progress===advance&&advance>0;
        if(develop||central>0||ending&&closer(enemyKing)>0)
          add(token,(develop?72:22)+central*4+closer(enemyKing)+(develop&&kind==='n'&&(to&7)===5?5:0));
      }
      if(kind==='k'&&ending){
        // Escort, blockade, opposition and king centralization, including
        // diagonal approaches which gain a file without gaining a full tempo.
        const targets=onlyKing?[enemyKing]:pawns.length?pawns:[enemyKing];
        const approach=Math.max(...targets.map(s=>closer(s)));
        const taxi=s=>Math.abs((s&7)-(enemyKing&7))+Math.abs((s>>3)-(enemyKing>>3));
        if(onlyKing){
          const gain=taxi(from)-taxi(to);
          if(gain>0&&closer(enemyKing)>=0&&turns.every(t=>{
            const king=t.b.findIndex(p=>p?.p==='k'&&p.c!==us);
            return closer(king)>=0;
          }))add(token,56+gain*5+central);
        }else if(approach>0||central>0)
          add(token,38+approach*10+central*2);
      }
      if(!onlyKing&&'rq'.includes(kind)){
        const open=!pawns.some(s=>(s&7)===(to&7)&&state.b[s].c===us);
        const fileChange=(to&7)!==(from&7);
        if(kind==='r'&&open&&fileChange)add(token,34+central);
        if(ending&&advance>0&&progress===6)add(token,52);
        if(ending&&closer(enemyKing)>0)add(token,25+central+closer(enemyKing));
      }
      if(!onlyKing&&ending&&kind!=='k'&&inCheck(applyMove(turn,m).b,state.side)&&
         turns.every(t=>t.b[from]?.c===us&&inCheck(applyMove(t,m).b,state.side)))add(token,125);
    }
    return [...ideas].sort((a,b)=>b[1]-a[1]).map(([token])=>token);
  }
  function proveQueue(state,tokens=null){
    const sequence=[], budget={left:1800};
    let frontier=[state];
    for(let i=0;i<(tokens?.length??6);i++){
      const turns=allReplies(frontier,budget);
      if(!turns?.length)break;
      if(!tokens){
        // Try the most restrictive branches first. If one reply checks us,
        // only its legal evasions are possible across the whole tree.
        const check=turns.findIndex(t=>inCheck(t.b,t.side));
        if(check>0)[turns[0],turns[check]]=[turns[check],turns[0]];
      }
      const candidates=tokens?[tokens[i]]:practicalIdeas(frontier[0],turns);
      let next=null;
      for(const token of candidates){
        if(!tokens&&sequence.some(m=>m.slice(0,2)===token.slice(2,4)))continue;
        next=throughEvery(turns,token,!tokens);
        if(next){sequence.push(token);break}
      }
      if(!next)break;
      frontier=next;
      if(!tokens&&(sequence.at(-1).length===5||state.b.filter(Boolean).length>14))break;
    }
    return sequence;
  }

  let queue=null, mutedKey='';
  function startQueue(snap,tokens,manual){
    // Optional hints expire when the board changes. Keep explicit queues
    // and the original pawn races / mating ladders across turns.
    const state=snap.state;
    const race=tokens.length>1&&tokens.every((token,i)=>i===0?
      state.b[index(token.slice(0,2))]?.p==='p':tokens[i-1].slice(2,4)===token.slice(0,2));
    const optional=!manual&&!ladder(state)&&!race;
    queue={snap,tokens,manual,optional};
    if(manual)savedInput.value=tokens.join(' ');
  }
  function stopQueue(){
    if(queue?.manual)savedInput.value='';
    queue=null;
  }
  function cancelQueue(){
    mutedKey=queue.snap.key;
    stopQueue();reset();tick();
  }
  function advanceQueue(snap){
    const prev=queue.snap;
    if(prev.board!==snap.board||prev.side!==snap.side||prev.state.id!==snap.state.id||
       prev.profile!==snap.profile||prev.mode!==snap.mode||!queue.manual&&settings.prepare!=='on'){
      stopQueue();return;
    }
    if(prev.key===snap.key)return;
    if(queue.optional){stopQueue();return}
    const token=queue.tokens[0];
    const expected=(state,ours)=>genMoves(state).filter(m=>!ours||uci(m)===token)
      .map(m=>project(state,m));
    // Either one observed ply, or two plies between consecutive polls.
    const first=expected(prev.state,prev.mine);
    const hit=prev.mine!==snap.mine?first.some(s=>samePosition(s,snap.state)):
      prev.state.full+1===snap.state.full&&first.some(s=>
        expected(s,!prev.mine).some(t=>samePosition(t,snap.state)));
    if(!hit){stopQueue();return}
    if(prev.mine||!snap.mine)queue.tokens.shift();
    if(!queue.tokens.length){stopQueue();return}
    queue.snap=snap;
    if(queue.manual)savedInput.value=queue.tokens.join(' ');
  }
  function drawQueue(snap){
    const tokens=queue.tokens;
    const head=tokens[0];
    if(snap.mine&&!genMoves(snap.state).some(m=>uci(m)===head)){stopQueue();return false}
    reset();lastKey=snap.key;
    arrowKind=snap.mine?'queued-turn':'queue';
    suggestion={from:index(head.slice(0,2)),to:index(head.slice(2,4))};
    output.title=tokens.join(' → ')+' · Tap to cancel';
    show('ready',formatMove(head),snap.mine?'Play now · '+tokens.length+' left':
         tokens.length+' premove'+(tokens.length===1?'':'s')+' · all replies');
    paint(snap);
    return true;
  }

  let preview=null;
  function cancelPreview(){
    if(arrowKind==='ready'){reset();tick();return}
    if(!preview)return;
    const key=lastKey;
    reset();lastKey=key;
    show('idle','Waiting','Preview canceled');
  }
  window.addEventListener('keydown',e=>{
    if(e.key!=='Escape'||dialog.open)return;
    if(queue)cancelQueue();else if(savedAt){clearPremove();reset();tick()}else cancelPreview();
  });
  async function prepareReply(snap){
    if(!canPlan()||!credential||busyWarm)return;
    const profile=settings.personality, state=snap.state, legal=genMoves(state);
    if(!legal.length)return;
    const body={...moveBody(snap,profile),plan_version:4};
    const job=pending=new AbortController();
    try{
      const data=await json(SERVER+'/premoves',{
        method:'POST',cache:'no-store',
        headers:{'Content-Type':'application/json','X-Move-Key':credential},
        body:JSON.stringify(body)
      },1750,job.signal);
      if(pending!==job||job.signal.aborted||document.hidden||!allowed()||lastKey!==snap.key||
         snapshot()?.key!==snap.key||findBoard()!==snap.board||savedMove||
         data.player!==profiles[profile].player||data.plan_version!==4||data.fen!==state.fen)return;
      const plan=data.lines?.[0];
      if(!plan)return;
      const trigger=legal.find(m=>uci(m)===plan.trigger);
      if(!trigger)return;
      const expected=project(state,trigger);
      if(plan.fen!==expected.fen)return;
      const reply=genMoves(expected).find(m=>uci(m)===plan.reply);
      if(!reply)return;
      preview={board:snap.board,expected,side:snap.side,reply:plan.reply,profile};
      // Never replace a visible queue while the user is entering it.
      // A different conditional response can be shown alongside a single red.
      if(queue?.optional){
        if(queue.tokens.length===1&&queue.tokens[0]!==plan.reply){
          preview.alternative=reply;
          output.title+=' · If '+plan.trigger+' then '+plan.reply;
          show('ready',formatMove(queue.tokens[0]),'White if '+plan.trigger);
          paint(snap);
        }
        return;
      }
      const turns=allReplies([state],{left:1800});
      const forced=turns&&throughEvery(turns,plan.reply,true);
      suggestion=reply;arrowKind=forced?'forced':'preview';drawing='';
      output.title=forced?'All replies · Tap to cancel':'If '+formatMove(plan.trigger)+' then '+formatMove(plan.reply)+' · Tap to cancel';
      show('ready',formatMove(plan.reply),forced?'All replies':'Only if '+plan.trigger);
      paint(snap);
    }catch{}finally{if(pending===job)pending=null}
  }
  function reset(){
    preview=null;arrowKind='';
    pending?.abort();pending=null;lastKey='';suggestion=null;drawing='';output.title='';overlay.clear();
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
  function displayArrow(snap,move,kind){
    suggestion=move;arrowKind=kind;drawing='';
    output.title='Cancel saved move';
    let label=savedTrigger && !snap.mine ? 'Saved if '+savedTrigger
                                     : (snap.mine?'Saved · play':'Saved · cancel');
    if(snap.mine && continuation.length){
      label+=' · if '+continuation[0];
      output.title='Next if '+formatMove(continuation[0])+': '+formatMove(continuation[1])+' · Tap to cancel';
    }
    show('ready',formatMove(uci(move)),label);
    paint(snap);
  }
  function paint({board}){
    if(!suggestion)return;
    const geometry=[board.getBoundingClientRect().width,flipped(board),board.getAttribute('orientation')].join('|');
    const count=arrowKind==='queue'?queue.tokens.length+Number(!!preview?.alternative):arrowKind==='saved'&&!savedTrigger&&continuation.length?2:1;
    if(drawing===geometry&&board===overlay.board&&overlay.svg?.isConnected&&overlay.svg.querySelectorAll('line').length===count)return;
    overlay.clear();drawing=geometry;
    const saved=arrowKind==='saved';
    if(arrowKind==='queue'){
      const tokens=queue.tokens;
      for(const token of tokens)overlay.arrow(index(token.slice(0,2)),index(token.slice(2,4)),'#ff4242');
      if(preview?.alternative)overlay.arrow(preview.alternative.from,preview.alternative.to,'#ffffff',{dashed:true});
      if(tokens.length>1)tokens.forEach((token,i)=>overlay.badge(index(token.slice(0,2)),i+1,token));
      return;
    }
    const conditional=arrowKind==='preview'||(saved&&savedTrigger);
    const premove=arrowKind==='forced';
    const color=conditional?'#ffffff':premove?'#ff4242':profiles[settings.personality].color;
    // Show one follow-up to avoid drawing several turns over the same squares.
    if(saved&&!savedTrigger&&continuation.length){
      const next=continuation[1];
      overlay.arrow(index(next.slice(0,2)),index(next.slice(2,4)),'#ffffff',{dashed:true});
    }
    overlay.arrow(suggestion.from,suggestion.to,color,{dashed:!!conditional});
  }

  const formatMove=u=>u.slice(0,2)+' → '+u.slice(2,4)+(u.length===5?'='+u[4].toUpperCase():'');
  let ourTurn=true, lastBoard=null;
  async function tick(){
    if(!allowed()){
      stopQueue();seenOpening=null;
      if(savedAt)clearPremove();
      if(lastKey||pending)reset();
      host.hidden=true;
      return;
    }
    host.hidden=false;
    if(document.hidden)return;
    let snap;
    try{snap=snapshot()}catch{}
    if(!snap){if(queue&&!queue.snap.board.isConnected)stopQueue();if(savedAt&&!savedAt.board.isConnected)clearPremove();if(lastKey)reset();show('idle','No board','Computer practice');return}
    const {state,mine,key}=snap;
    ourTurn=mine;
    observeOpening(snap);
    if(mutedKey!==key)mutedKey='';
    if(queue)advanceQueue(snap);
    if(lastBoard!==snap.board||lastGame!==state.id)reset();
    lastBoard=snap.board;
    // Require an exact legal transition on this game and board.
    if(savedAt){
      if(savedAt.profile!==settings.personality || savedAt.mode!==settings.mode)clearPremove();
      else if(isReply(savedAt,snap))savePremove(savedMove,snap,'',continuation);
      else if(fastReply(savedAt,snap))savePremove(continuation[1],snap,'',continuation.slice(2));
      else if(followedLine(savedAt,snap))savePremove(continuation[1],snap,continuation[0],continuation.slice(2));
      else if(savedAt.board!==snap.board||savedAt.state.id!==state.id||
              savedAt.side!==snap.side||savedAt.state.fen!==state.fen)clearPremove();
    }
    lastGame=state.id;
    const side=state.side==='w'?'White':'Black';
    if(lastKey===key){paint(snap);return}
    if(queue&&drawQueue(snap))return;
    if(!mine && snap.side!=='auto'){
      reset();lastKey=key;
      if(savedMove){
        const move=findPremove(state,savedMove,savedTrigger);
        if(move){displayArrow(snap,move,'saved');return;}
        clearPremove();
      }
      if(!genMoves(state).length){show('idle','Game over',side);return}
      show('idle','Waiting',side+' to move');
      if(mutedKey===key)return;
      if(settings.prepare==='on'){
        const tokens=proveQueue(state);
        if(tokens.length){
          startQueue(snap,tokens,false);
          drawQueue(snap);
          if(queue.optional)prepareReply(snap);
          return;
        }
      }
      prepareReply(snap);
      return;
    }
    if(snap.side==='auto'){if(lastKey)reset();show('idle','Set color','Settings');return;}
    const moves=genMoves(state);
    if(!moves.length){clearPremove();reset();lastKey=key;show('idle','Game over',side);return;}
    if(savedMove){
      const saved=moves.find(m=>uci(m)===savedMove);
      if(saved){
        reset();lastKey=key;displayArrow(snap,saved,'saved');
        return;
      }
      clearPremove();
    }
    if(preview&&canPlan()&&credential&&preview.profile===settings.personality&&preview.board===snap.board&&preview.side===snap.side&&
       preview.expected.id===state.id&&samePosition(preview.expected,state)){
      const reply=moves.find(m=>uci(m)===preview.reply);
      if(reply){
        reset();lastKey=key;suggestion=reply;arrowKind='ready';
        output.title='Expected reply matched · Tap for a fresh move';
        show('ready',formatMove(uci(reply)),'Prepared · play');
        paint(snap);countGame(state.id);return;
      }
    }
    if(lastKey)reset();
    if(!credential){show('idle','Connect','Existing move key');return;}
    if(!woke){show('busy','Starting…','Warming the existing API');warm();return;}
    if(busyWarm){show('busy','Starting…','Waiting for server');return;}
    reset();lastKey=key;
    const job=pending=new AbortController(),personality=settings.personality,p=profiles[personality];
    const requestMode=settings.mode, started=performance.now();
    const current=()=>allowed()&&!job.signal.aborted&&pending===job&&
      snapshot()?.key===key&&findBoard()===snap.board;
    show('busy','Thinking…',side);
    connection.textContent='Requesting move…';
    try{
      const options={
        method:'POST', cache:'no-store',
        headers:{'Content-Type':'application/json','X-Move-Key':credential},
        body:JSON.stringify(moveBody(snap,personality))
      };
      const request=()=>json(SERVER+'/move',options,requestMode==='bullet'?4200:45000,job.signal);
      let d;
      try{d=await request()}
      catch(error){
        if(error.message!=='429'||!bulletPreset()||!current())throw error;
        // Respect the service's retry interval. Never queue another retry
        // or resubmit a move after the board, settings or game changed.
        const wait=Number(error.retryAfter??1);
        if(!Number.isFinite(wait)||wait<0||wait>2)throw error;
        show('busy','Retrying…','Player busy');
        await new Promise(resolve=>setTimeout(resolve,Math.max(250,wait*1000)));
        if(!current())return;
        if(document.hidden){reset();return}
        d=await request();
      }
      if(!current())return;
      const matches=d.backend_selector==='alter-ego-v1'&&d.player===p.player&&d.backend_model==='toby-2.1';
      if(!matches||d.personality!==personality||d.style_version!=='tuned-v1')throw Error('Profile mismatch');
      const move=moves.find(m=>uci(m)===d.uci);
      if(!move)throw Error('Illegal move');
      drawing='';arrowKind='engine';suggestion=move;
      const ms=Math.round(performance.now()-started);
      const source=d.forced?'Only move':d.book_count>0?'Gaby':d.adapter?'Toby · '+p.name:'Toby 2.1';
      connection.textContent=source+' · '+ms+' ms';
      output.title=p.name+' · '+source+' · '+d.uci+' · '+ms+' ms total';
      show('ready',formatMove(d.uci),source+' · '+ms+' ms');
      paint(snap);countGame(state.id);
    }catch(err){
      if(!current())return;
      const reason=({'401':'Check key','403':'Unavailable','422':'Check board','429':'Server busy','503':'Warming up',
        'Profile mismatch':'Wrong profile','Illegal move':'Illegal move'})[err.message]||(err.name==='AbortError'?'Timed out':'Offline');
      connection.textContent=reason;
      show('error',reason,'Tap to retry');
    }finally{
      if(pending===job)pending=null;
    }
  }

  window.addEventListener('storage',e=>{if(e.key?.startsWith('hk_')&&(Object.hasOwn(settings,e.key.slice(3))||e.key.startsWith('hk_profile_'))){restore();restoreProfile();highlight();reset();tick()}});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick();else if(pending&&!ourTurn)reset()});
  setInterval(()=>{if(dialog.open)updateSession()},1000);
  function loop(){tick();setTimeout(loop,settings.mode==='bullet'?(ourTurn?70:65):(ourTurn?120:260))}
  loop();
})();
