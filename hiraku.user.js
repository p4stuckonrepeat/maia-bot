// ==UserScript==
// @name         Hiraku
// @description  Tal and Caruana for Chess.com Play Bots.
// @namespace    local
// @version      5.8.0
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
    hiraku:{name:'Caruana',target:3200,player:'caruana',color:'#87e4d2'}
  };
  const choices = {mode:{rapid:'Rapid',bullet:'Bullet'},side:{auto:'Auto',w:'White',b:'Black'},
    preview:{off:'Off',on:'On'},position:{top:'Top',bottom:'Bottom'}};
  const settings = {side:'auto',mode:'rapid',personality:'tal',preview:'off',position:'top'};
  function restore(){
    for(const k of Object.keys(settings)){
      try {
        const v=localStorage.getItem('hk_'+k);
        if(Object.hasOwn(k==='personality'?profiles:choices[k],v)) settings[k]=v;
      } catch {}
    }

  }
  function bulletPlans(){
    return settings.mode==='bullet' && settings.personality==='hiraku';
  }
  function defaultPreview(){
    try{if(localStorage.getItem('hk_preview')===null)settings.preview=bulletPlans()?'on':'off'}catch{}
  }
  function restoreProfile(){
    const fallback=settings.mode==='rapid'?'tal':'hiraku';
    let saved;
    try{saved=localStorage.getItem('hk_profile_'+settings.mode)}catch{}
    settings.personality=Object.hasOwn(profiles,saved)?saved:fallback;
    defaultPreview();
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
      defaultPreview();
      try{localStorage.setItem('hk_profile_'+settings.mode,v)}catch{}
    }
    try{localStorage.setItem('hk_'+k,v)}catch{}
    if(['mode','personality','side'].includes(k))clearPremove();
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
    .summary+.row{border-radius:16px 16px 0 0}
    .row:has(+details){border-radius:0 0 16px 16px;border:0}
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
    .next-line{border-radius:11px;background:#8882;padding:10px 6px;font-size:12px;white-space:nowrap}
    .dock:has(.next-line:not([hidden])){width:min(390px,calc(100vw - 8px))}
    .dock{gap:7px;border-radius:14px;box-shadow:0 6px 24px #0002}
    .caption{letter-spacing:.015em}
    .output{font-variant-numeric:tabular-nums}
    .sheet{border-radius:16px}
    .saved-entry{display:flex;align-items:center;gap:7px;margin:6px 0}
    .saved-entry input{min-width:0;width:12ch;min-height:36px;border-radius:7px;border:1px solid var(--line);font:inherit}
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
  group(dock,'Profile','personality',{tal:'Tal',hiraku:'Caruana'});
  const output=add(dock,'button','output'),cap=add(output,'span','caption');
  add(cap,'i','dot');
  const subtitle=add(cap,'span'),moveLabel=add(output,'span','move');
  output.setAttribute('aria-live','polite');
  function iconButton(parent,title,path){
    const b=add(parent,'button','icon');
    b.setAttribute('aria-label',title);icon(b,path);return b;
  }
  const nextLine=add(dock,'button','next-line');
  nextLine.hidden=true;
  nextLine.setAttribute('aria-label','Next prepared line');
  nextLine.title='Show another prepared reply';
  const gear=iconButton(dock,'Settings','M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0');
  const dialog=add(root,'dialog'),sheet=add(dialog,'div','sheet');
  dialog.setAttribute('aria-label','Practice settings');
  add(sheet,'div','handle');
  const header=add(sheet,'header','','Practice settings'),close=iconButton(header,'Close','M6 6l12 12M6 18L18 6');
  const summary=add(sheet,'div','summary'),left=add(summary,'div'),right=add(summary,'div');
  const active=add(left,'strong'),connection=add(left,'small','','Waiting for board');
  const games=add(right,'b'),elapsed=add(right,'small');
  add(sheet,'small','note','Use › to cycle lines. Tap a dashed suggestion to save it in red. “If” shows the opponent move it depends on. Tap again to cancel.');
  for(const [k,title] of Object.entries({mode:'Time control',preview:'Smart premoves',side:'Your color',position:'Toolbar'})){
    const row=add(sheet,'div','row');add(row,'span','',title);group(row,title,k,choices[k]);
  }
  add(sheet,'small','note','Save one move (g1f3) or enter their move first (e2e4 c7c5). Play the saved move manually.');
  const savedForm=add(sheet,'form','saved-entry');
  const savedLabel=add(savedForm,'label','','Saved move');savedLabel.htmlFor='hk-saved';
  const savedInput=add(savedForm,'input');savedInput.id='hk-saved';savedInput.placeholder='g1f3';savedInput.maxLength=11;
  savedInput.autocapitalize='none';savedInput.spellcheck=false;
  const savedSave=add(savedForm,'button','','Save');savedSave.type='submit';
  const savedClear=add(savedForm,'button','','Clear');savedClear.type='button';
  savedForm.onsubmit=e=>{
    e.preventDefault();
    const parts=savedInput.value.trim().toLowerCase().split(/\s+/);
    const invalid=message=>{
      savedInput.setCustomValidity(message);
      savedInput.reportValidity();
    };
    if(parts.length>2 || parts.some(m=>!/^[a-h][1-8][a-h][1-8][qrbn]?$/.test(m))){
      return invalid('Use g1f3 or a pair like e2e4 c7c5');
    }
    const snap=snapshot();
    if(!snap || snap.side==='auto')return invalid('Check the board and choose your color');
    const move=parts.pop(), trigger=parts[0];
    if(trigger && snap.mine)return invalid('Enter just your move on your turn');
    const legal=snap.mine ? genMoves(snap.state).find(m=>uci(m)===move)
                          : findPremove(snap.state,move,trigger);
    if(!legal)return invalid('This line is illegal in the current position');
    savePremove(move,snap,trigger);
    dismiss();reset();tick();
  };
  savedInput.oninput=()=>savedInput.setCustomValidity('');
  savedClear.onclick=()=>{clearPremove();reset();tick()};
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
    if(arrowKind==='preview'||arrowKind==='saved'){
      const snap=snapshot();
      if(!snap||snap.key!==lastKey||snap.board!==overlay.board){tick();return}
      if(arrowKind==='saved')clearPremove();
      else savePremove(uci(suggestion),snap,previewTrigger);
      reset();tick();return;
    }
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
      ln.setAttribute('stroke-width', String(width ?? Math.max(5, f.size * 0.13)));
      ln.setAttribute('stroke-linecap', 'round');
      ln.setAttribute('marker-end', `url(#${id})`);
      ln.setAttribute('opacity', '0.9');
      if (dashed) ln.setAttribute('stroke-dasharray', '12 9');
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
  function genMoves(state) {
    const {b,side,ep,castle} = state, moves = [], white = side === 'w';
    for (let from=0; from<64; from++) {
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
    if (castle && b[home]?.p === 'k' && b[home].c === side && !inCheck(b, side)) {
      for (const dir of [-1,1]) {
        const right = (side === 'w' ? 'QK' : 'qk')[dir > 0 ? 1 : 0];
        const rook = b[home + (dir > 0 ? 3 : -4)];
        if (!castle.includes(right) || rook?.p !== 'r' || rook.c !== side || b[home+dir] ||
            b[home+2*dir] || (dir < 0 && b[home-3])) continue;
        if (!inCheck(applyMove(state, {from:home,to:home+dir}).b,side))
          moves.push({from:home,to:home+2*dir,castle:right,cap:false});
      }
    }
    return moves.filter(m => !inCheck(applyMove(state, m).b, side));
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
      if (!result.ok) throw new Error(String(result.status));
      return await result.json();
    } finally { clearTimeout(timer); signal?.removeEventListener('abort',abort); }
  }

  function warm(){
    if(!allowed() || busyWarm)return busyWarm;
    woke=true;
    const seq=++health;
    connection.textContent='Starting server…';
    busyWarm=json(SERVER+'/health',{cache:'no-store'},35000).then(info=>{
      if(seq===health && allowed())connection.textContent=info.ok?'Server ready':'Unavailable';
    }).catch(()=>{if(seq===health && allowed())connection.textContent='Server did not answer'}).finally(()=>{
      busyWarm=null;
      if(allowed())tick();
    });
    return busyWarm;
  }

  function moveBody(snap,personality){
    const bullet=personality==='hiraku' && settings.mode==='bullet';
    const trail=bullet?snap.state.trail:snap.state.trail.slice(-7);
    const history=trail.length ? {root_fen:trail[0].fen,moves:trail.map(t=>t.move)} : undefined;
    return {fen:snap.state.fen,history,personality,instant_book:true,time_control:settings.mode,
      target_elo:profiles[personality].target,
      pipeline_version:'multipv_reweight',style_version:'tuned-v1',side:snap.side};
  }

  // Archive counts and most common replies from players/bots/*/book.json.
  // Only positions recorded at least four times are included.
  const repertoire={"tal":{"rnbqkbnr/pppppppp/8/8/2P5/8/PP1PPPPP/RNBQKBNR b KQkq -":[118,"g8f6"],"rnbqkb1r/pppppppp/5n2/8/2P5/6P1/PP1PPP1P/RNBQKBNR b KQkq -":[10,"e7e5"],"r1bqk2r/pp2bppp/2n1p3/2pn4/3P4/2N2NP1/PP2PPBP/R1BQ1RK1 b kq -":[4,"e8g8"],"rnbqkbnr/pppppppp/8/8/8/5N2/PPPPPPPP/RNBQKB1R b KQkq -":[132,"g8f6"],"rnbqkb1r/pppppppp/5n2/8/2P5/5N2/PP1PPPPP/RNBQKB1R b KQkq -":[68,"e7e6"],"rnbqkb1r/pppp1ppp/4pn2/8/2P5/5NP1/PP1PPP1P/RNBQKB1R b KQkq -":[17,"d7d5"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2PP4/5NP1/PP2PP1P/RNBQKB1R b KQkq -":[8,"f8e7"],"rnbqk2r/ppp1bppp/4pn2/3p4/2PP4/5NP1/PP2PPBP/RNBQK2R b KQkq -":[5,"e8g8"],"rnbq1rk1/ppp1bppp/4pn2/3p4/2PP4/5NP1/PP2PPBP/RNBQ1RK1 b - -":[13,"c7c6"],"rnbq1rk1/ppp1bppp/4pn2/8/2pP4/5NP1/PPQ1PPBP/RNB2RK1 b - -":[4,"a7a6"],"rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -":[347,"c7c5"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[220,"d7d6"],"rnbqkbnr/pp2pppp/3p4/2p5/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[85,"c5d4"],"rnbqkbnr/pp2pppp/3p4/8/3NP3/8/PPP2PPP/RNBQKB1R b KQkq -":[80,"g8f6"],"rnbqkb1r/pp2pppp/3p1n2/8/3NP3/2N5/PPP2PPP/R1BQKB1R b KQkq -":[79,"a7a6"],"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -":[1023,"e2e4"],"rnbqkb1r/pppppppp/5n2/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[94,"c2c4"],"rnbqkb1r/pppppp1p/5np1/8/2PP4/8/PP2PPPP/RNBQKBNR w KQkq -":[21,"b1c3"],"rnbqk2r/ppppppbp/5np1/8/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[19,"e2e4"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PPP3/2N5/PP3PPP/R1BQKBNR w KQkq -":[20,"f1e2"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PPP3/2N5/PP2BPPP/R1BQK1NR w KQ -":[11,"g1f3"],"rnbqkbnr/pppp1ppp/8/4p3/2P5/2N5/PP1PPPPP/R1BQKBNR b KQkq -":[17,"g8f6"],"rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[206,"g1f3"],"r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[191,"f1b5"],"r1bqkb1r/pppp1ppp/2n2n2/4p3/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[4,"d2d4"],"r1bqkb1r/pppp1ppp/2n2n2/8/3pP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[4,"f3d4"],"rnbqkbnr/pp1ppppp/8/2p5/2P5/5N2/PP1PPPPP/RNBQKB1R b KQkq -":[22,"g8f6"],"r1bqk1nr/pp1p1pbp/2n1p1p1/2p5/2P5/2N2NP1/PP1PPPBP/R1BQ1RK1 b kq -":[5,"g8e7"],"r1bq1rk1/pp1pnpbp/2n1p1p1/8/2PN4/2N1P1P1/PP3PBP/R1BQ1RK1 b - -":[4,"d7d5"],"r1bq1rk1/pp2npbp/2n1p1p1/3P4/3N4/2N1P1P1/PP3PBP/R1BQ1RK1 b - -":[4,"c6d4"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[232,"g1f3"],"r1bqkbnr/pp1ppppp/2n5/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[75,"d2d4"],"r1bqkbnr/pp1ppppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[61,"f3d4"],"r1bqkb1r/pp1ppppp/2n2n2/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq -":[31,"b1c3"],"r1bqkb1r/pp2pppp/2np1n2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[38,"c1g5"],"r1bqkb1r/pp3ppp/2nppn2/6B1/3NP3/2N5/PPP2PPP/R2QKB1R w KQkq -":[30,"d1d2"],"r1bqk2r/pp2bppp/2nppn2/6B1/3NP3/2N5/PPPQ1PPP/R3KB1R w KQkq -":[11,"e1c1"],"r1bq1rk1/pp2bppp/2nppn2/6B1/3NP3/2N5/PPPQ1PPP/2KR1B1R w - -":[7,"d4b3"],"rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq -":[376,"g8f6"],"rnbqkb1r/pppppppp/5n2/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[219,"e7e6"],"rnbqkb1r/pp1ppppp/5n2/2pP4/2P5/8/PP2PPPP/RNBQKBNR b KQkq -":[33,"e7e6"],"rnbqkb1r/pp1ppp1p/5np1/2pP4/2P5/2N5/PP2PPPP/R1BQKBNR b KQkq -":[12,"f8g7"],"rnbqk2r/pp1pppbp/5np1/2pP4/2P1P3/2N5/PP3PPP/R1BQKBNR b KQkq -":[11,"e8g8"],"rnbq1rk1/pp2ppbp/3p1np1/2pP4/2P1P3/2N2N2/PP2BPPP/R1BQK2R b KQ -":[5,"e7e5"],"rnbqkb1r/pppppppp/5n2/8/2P5/2N5/PP1PPPPP/R1BQKBNR b KQkq -":[42,"e7e6"],"rnbqkb1r/pppp1ppp/4pn2/8/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[68,"f8b4"],"rnbqk2r/pppp1ppp/4pn2/8/1bPP4/2N1P3/PP3PPP/R1BQKBNR b KQkq -":[38,"e8g8"],"rnbq1rk1/pppp1ppp/4pn2/8/1bPP4/2NBP3/PP3PPP/R1BQK1NR b KQ -":[25,"d7d5"],"rnbq1rk1/ppp2ppp/4pn2/3p4/1bPP4/2NBPN2/PP3PPP/R1BQK2R b KQ -":[15,"c7c5"],"rnbq1rk1/pp3ppp/4pn2/2pp4/1bPP4/2NBPN2/PP3PPP/R1BQ1RK1 b - -":[15,"b8d7"],"r1bq1rk1/pp3ppp/2n1pn2/2pp4/1bPP4/P1NBPN2/1P3PPP/R1BQ1RK1 b - -":[4,"d5c4"],"rnbqkb1r/pppppppp/5n2/8/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[77,"c2c4"],"rnbqkb1r/pppppp1p/5np1/8/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[17,"b1c3"],"rnbqkb1r/ppp1pp1p/5np1/3p4/2P5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[6,"c4d5"],"rnbqkb1r/ppp1pp1p/6p1/3n4/8/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[7,"d1a4"],"rnbqkb1r/pp3ppp/3ppn2/8/3NP3/2N5/PPP1BPPP/R1BQK2R b KQkq -":[10,"a7a6"],"rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[68,"d2d4"],"rnbqkbnr/pp2pppp/2p5/3p4/3PP3/8/PPP2PPP/RNBQKBNR w KQkq -":[59,"b1c3"],"rnbqkbnr/pp1p1ppp/4p3/2p5/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[58,"c5d4"],"rnbqkbnr/pp1p1ppp/4p3/8/3NP3/8/PPP2PPP/RNBQKB1R b KQkq -":[58,"a7a6"],"rnbqkbnr/pp2pppp/8/3p4/3P4/8/PPP2PPP/RNBQKBNR w KQkq -":[10,"c2c4"],"rnbqkb1r/pp2pppp/5n2/3p4/2PP4/8/PP3PPP/RNBQKBNR w KQkq -":[14,"b1c3"],"rnbqkb1r/pppp1ppp/4pn2/8/2PP4/8/PP2PPPP/RNBQKBNR w KQkq -":[55,"g1f3"],"rnbqkb1r/p1pp1ppp/1p2pn2/8/2PP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[25,"g2g3"],"rnbqkbnr/pp2pppp/3p4/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[102,"d2d4"],"rnbqkbnr/pp2pppp/3p4/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[91,"f3d4"],"rnbqkb1r/pp2pppp/3p1n2/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq -":[87,"b1c3"],"rnbqkb1r/1p2pppp/p2p1n2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[53,"c1g5"],"rnbqkb1r/1p3ppp/p2ppn2/6B1/3NP3/2N5/PPP2PPP/R2QKB1R w KQkq -":[20,"f2f4"],"r1bqkbnr/1ppp1ppp/p1n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq -":[159,"b5a4"],"r1bqkb1r/1ppp1ppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQK2R w KQkq -":[139,"e1g1"],"r1bqk2r/1pppbppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQ1RK1 w kq -":[107,"f1e1"],"r1bqk2r/2ppbppp/p1n2n2/1p2p3/B3P3/5N2/PPPP1PPP/RNBQR1K1 w kq -":[98,"a4b3"],"r1bq1rk1/2ppbppp/p1n2n2/1p2p3/4P3/1B3N2/PPPP1PPP/RNBQR1K1 w - -":[39,"c2c3"],"r1bq1rk1/2p1bppp/p1np1n2/1p2p3/4P3/1BP2N2/PP1P1PPP/RNBQR1K1 w - -":[84,"h2h3"],"r1bq1rk1/2pnbppp/p1np4/1p2p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 w - -":[12,"d2d4"],"r1bq1rk1/2pn1ppp/p1np1b2/1p2p3/3PP3/1BP2N1P/PP3PP1/RNBQR1K1 w - -":[8,"a2a4"],"rnbqkbnr/ppp1pppp/8/3p4/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[27,"c2c4"],"rnbqkbnr/ppp2ppp/4p3/3p4/2PP4/8/PP2PPPP/RNBQKBNR w KQkq -":[9,"b1c3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2PP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[24,"b1c3"],"r1bqkbnr/pp1ppp1p/2n3p1/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq -":[13,"b1c3"],"r1bqk1nr/pp1pppbp/2n3p1/8/2PNP3/8/PP3PPP/RNBQKB1R w KQkq -":[4,"c1e3"],"rnbqkb1r/pp1ppppp/5n2/2p5/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[37,"b1c3"],"rnbqkb1r/pp1p1ppp/4pn2/2p5/2P5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[15,"g2g3"],"r1bqkb1r/pp3ppp/2n1pn2/2pp4/2PP4/2N1PN2/PP3PPP/R1BQKB1R w KQkq -":[14,"a2a3"],"r1bqkb1r/1p3ppp/p1n1pn2/2pp4/2PP4/P1N1PN2/1P3PPP/R1BQKB1R w KQkq -":[4,"b2b3"],"rnbqkbnr/pppp1ppp/4p3/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[65,"d2d4"],"rnbqkbnr/ppp2ppp/4p3/3p4/3PP3/8/PPP2PPP/RNBQKBNR w KQkq -":[63,"b1d2"],"rnbqk1nr/ppp2ppp/4p3/3p4/1b1PP3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[17,"e4e5"],"rnbqk1nr/pp3ppp/4p3/2ppP3/1b1P4/2N5/PPP2PPP/R1BQKBNR w KQkq -":[8,"a2a3"],"rnbqk1nr/pp3ppp/4p3/2ppP3/3P4/P1b5/1PP2PPP/R1BQKBNR w KQkq -":[7,"b2c3"],"rnbqk2r/pp2nppp/4p3/2ppP3/3P4/P1P5/2P2PPP/R1BQKBNR w KQkq -":[7,"d1g4"],"rnbqkbnr/pp2pppp/2p5/8/3Pp3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[26,"c3e4"],"rn1qkbnr/pp2pppp/2p5/5b2/3PN3/8/PPP2PPP/R1BQKBNR w KQkq -":[17,"e4g3"],"rn1qkbnr/pp2pppp/2p3b1/8/3P4/6N1/PPP2PPP/R1BQKBNR w KQkq -":[16,"h2h4"],"rn1qkbnr/pp3ppp/2p1p1b1/8/2BP4/6N1/PPP2PPP/R1BQK1NR w KQkq -":[4,"g1e2"],"rnbqk2r/ppppppbp/5np1/8/2P5/2N3P1/PP1PPPBP/R1BQK1NR b KQkq -":[4,"e8g8"],"rnbqkb1r/pppp1ppp/4pn2/8/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[100,"d7d5"],"rnbqkb1r/pp1p1ppp/4pn2/2p5/2PP4/4PN2/PP3PPP/RNBQKB1R b KQkq -":[8,"d7d5"],"rnbqkb1r/p1pppppp/1p3n2/8/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[16,"g2g3"],"rn1qkb1r/pbpppppp/1p3n2/8/2P5/5NP1/PP1PPP1P/RNBQKB1R w KQkq -":[8,"f1g2"],"rn1qkb1r/pbpp1ppp/1p2pn2/8/2P5/5NP1/PP1PPPBP/RNBQK2R w KQkq -":[9,"e1g1"],"rn1qk2r/pbppbppp/1p2pn2/8/2P5/5NP1/PP1PPPBP/RNBQ1RK1 w kq -":[7,"b2b3"],"rn1q1rk1/pbppbppp/1p2pn2/8/2P5/1P3NP1/P2PPPBP/RNBQ1RK1 w - -":[4,"c1b2"],"rn1q1rk1/pb2bppp/1p2pn2/2pp4/2P5/1P2PNP1/PB1P1PBP/RN1Q1RK1 w - -":[5,"d1e2"],"r2q1rk1/pb1nbppp/1p2p3/2pp4/2P1n3/1PN1PNP1/PB1PQPBP/R4RK1 w - -":[4,"c4d5"],"r2q1rk1/pb1nbppp/1p2p3/2pP4/8/1Pn1PNP1/PB1PQPBP/R4RK1 w - -":[4,"b2c3"],"rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[58,"b8c6"],"r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq -":[41,"a7a6"],"r1bqkbnr/1ppp1ppp/p1n5/4p3/B3P3/5N2/PPPP1PPP/RNBQK2R b KQkq -":[38,"g8f6"],"r1bqkb1r/1ppp1ppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQ1RK1 b kq -":[37,"f8e7"],"r1bqk2r/1pppbppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQR1K1 b kq -":[25,"b7b5"],"r1bqk2r/2ppbppp/p1n2n2/1p2p3/4P3/1B3N2/PPPP1PPP/RNBQR1K1 b kq -":[25,"e8g8"],"r1bq1rk1/2ppbppp/p1n2n2/1p2p3/4P3/1BP2N2/PP1P1PPP/RNBQR1K1 b - -":[8,"d7d6"],"r1bq1rk1/2p1bppp/p1np1n2/1p2p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 b - -":[12,"c6a5"],"r1bq1rk1/2p1bppp/p2p1n2/np2p3/4P3/2P2N1P/PPBP1PP1/RNBQR1K1 b - -":[7,"c7c5"],"r1bq1rk1/4bppp/p2p1n2/npp1p3/3PP3/2P2N1P/PPB2PP1/RNBQR1K1 b - -":[7,"d8c7"],"rnbqkb1r/pppppppp/5n2/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[15,"e4e5"],"r1bqk2r/2p1bppp/p1np1n2/1p2p3/4P3/1B3N2/PPPP1PPP/RNBQR1K1 w kq -":[61,"c2c3"],"rnbq1rk1/2p1bppp/p2p1n2/1p2p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 w - -":[20,"d2d4"],"r1bq1rk1/2pnbppp/p2p1n2/1p2p3/3PP3/1BP2N1P/PP3PP1/RNBQR1K1 w - -":[15,"b1d2"],"r2q1rk1/1bpnbppp/p2p1n2/1p2p3/3PP3/1BP2N1P/PP1N1PP1/R1BQR1K1 w - -":[8,"b3c2"],"r2qr1k1/1bpnbppp/p2p1n2/1p2p3/3PP3/2P2N1P/PPBN1PP1/R1BQR1K1 w - -":[7,"d2f1"],"rnbqkbnr/pp3ppp/4p3/2pp4/3PP3/8/PPPN1PPP/R1BQKBNR w KQkq -":[25,"g1f3"],"rnbqkbnr/pp3ppp/4p3/3p4/3pP3/5N2/PPPN1PPP/R1BQKB1R w KQkq -":[4,"e4d5"],"rnb1kbnr/pp3ppp/4p3/3q4/3p4/5N2/PPPN1PPP/R1BQKB1R w KQkq -":[5,"f1c4"],"rnb1kbnr/pp3ppp/3qp3/8/2Bp4/5N2/PPPN1PPP/R1BQK2R w KQkq -":[5,"e1g1"],"rnb1kb1r/pp3ppp/3qpn2/8/2Bp4/5N2/PPPN1PPP/R1BQ1RK1 w kq -":[5,"d2b3"],"r1b1kb1r/pp3ppp/2nqpn2/8/2Bp4/1N3N2/PPP2PPP/R1BQ1RK1 w kq -":[5,"b3d4"],"r1b1kb1r/pp3ppp/3qpn2/8/2Bn4/5N2/PPP2PPP/R1BQ1RK1 w kq -":[5,"f3d4"],"rnbqkb1r/pppp1ppp/5n2/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[14,"d2d4"],"rnbqkb1r/pppp1ppp/5n2/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[4,"e4e5"],"rnbqkb1r/pppp1ppp/8/4P3/3pn3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[4,"d1e2"],"rnbqkb1r/pppp1ppp/4pn2/8/2P5/2N2N2/PP1PPPPP/R1BQKB1R b KQkq -":[29,"d7d5"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[73,"c7c5"],"rnbqkb1r/pp3ppp/4pn2/2pP4/3P4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[18,"f6d5"],"rnbqkb1r/pp3ppp/4p3/2pn4/3P4/2N1PN2/PP3PPP/R1BQKB1R b KQkq -":[11,"b8c6"],"rnbqkbnr/pp3ppp/8/2pp4/3P4/8/PPPN1PPP/R1BQKBNR w KQkq -":[6,"g1f3"],"r1bqkbnr/pp3ppp/2n5/2pp4/3P4/5N2/PPPN1PPP/R1BQKB1R w KQkq -":[9,"f1b5"],"r1bqk1nr/pp3ppp/2nb4/1Bpp4/3P4/5N2/PPPN1PPP/R1BQK2R w KQkq -":[6,"d4c5"],"r1bqk1nr/pp3ppp/2n5/1Bbp4/8/5N2/PPPN1PPP/R1BQK2R w KQkq -":[4,"d2b3"],"r1bqk2r/pp2nppp/2nb4/1B1p4/8/1N3N2/PPP2PPP/R1BQ1RK1 w kq -":[4,"c2c4"],"rnbqkbnr/ppp1pppp/8/8/2pP4/8/PP2PPPP/RNBQKBNR w KQkq -":[5,"g1f3"],"rnbqkbnr/pppppp1p/6p1/8/2P5/2N5/PP1PPPPP/R1BQKBNR b KQkq -":[5,"f8g7"],"r1bqkb1r/pp3ppp/2n1p3/2pn4/2BP4/2N1PN2/PP3PPP/R1BQK2R b KQkq -":[4,"c5d4"],"r1bqkb1r/1p3ppp/p1nppn2/6B1/3NP3/2N5/PPPQ1PPP/R3KB1R w KQkq -":[17,"e1c1"],"r2qkb1r/1p1b1ppp/p1nppn2/6B1/3NP3/2N5/PPPQ1PPP/2KR1B1R w kq -":[8,"f2f4"],"r1bqkb1r/1pp2ppp/p1np1n2/4p3/B3P3/5N2/PPPP1PPP/RNBQ1RK1 w kq -":[6,"c2c3"],"rnbqkbnr/pppppp1p/6p1/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[10,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[6,"d7d6"],"rnbqk2r/ppp1bppp/4pn2/3p2B1/2PP4/2N2N2/PP2PPPP/R2QKB1R b KQkq -":[21,"h7h6"],"rnbq1rk1/ppp1bppp/4pn2/3p2B1/2PP4/2N1PN2/PP3PPP/R2QKB1R b KQ -":[5,"h7h6"],"rnbq1rk1/ppp1bpp1/4pn1p/3p4/2PP3B/2N1PN2/PP3PPP/R2QKB1R b KQ -":[9,"b7b6"],"rnbq1rk1/p1p1bpp1/1p2pn1p/3p4/2PP3B/1QN1PN2/PP3PPP/R3KB1R b KQ -":[4,"c8b7"],"rn1q1rk1/pbp1bpp1/1p2pB1p/3p4/2PP4/1QN1PN2/PP3PPP/R3KB1R b KQ -":[4,"e7f6"],"rn1q1rk1/pbp2pp1/1p2pb1p/3P4/3P4/1QN1PN2/PP3PPP/R3KB1R b KQ -":[4,"e6d5"],"rnbqk2r/ppppppbp/5np1/8/2P5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[6,"e2e4"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PPP3/2N2N2/PP3PPP/R1BQKB1R w KQ -":[5,"f1e2"],"rnbq1rk1/ppp2pbp/3p1np1/4p3/2PPP3/2N2N2/PP2BPPP/R1BQK2R w KQ -":[12,"e1g1"],"rnbqkb1r/pppppp1p/5np1/8/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[37,"f8g7"],"rnbqk2r/ppppppbp/5np1/8/2PPP3/2N5/PP3PPP/R1BQKBNR b KQkq -":[29,"d7d6"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PPP3/2N2N2/PP3PPP/R1BQKB1R b KQkq -":[12,"e8g8"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PPP3/2N2N2/PP2BPPP/R1BQK2R b KQ -":[22,"e7e5"],"rnbq1rk1/ppp2pbp/3p1np1/4p3/2PPP3/2N2N2/PP2BPPP/R1BQ1RK1 b - -":[13,"b8c6"],"r1bq1rk1/pppn1pbp/3p1np1/4p3/2PPP3/2N2N2/PP2BPPP/R1BQR1K1 b - -":[4,"c7c6"],"rnbqk2r/pppp1ppp/4pn2/8/1bPP4/P1N5/1P2PPPP/R1BQKBNR b KQkq -":[6,"b4c3"],"rnbqk2r/pppp1ppp/4pn2/8/2PP4/P1P5/4PPPP/R1BQKBNR b KQkq -":[6,"f6e4"],"rnbqkbnr/pppppp1p/6p1/8/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[6,"e2e4"],"rnbqk2r/ppp1ppbp/3p1np1/8/3PP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[6,"f1e2"],"rnbq1rk1/ppp1ppbp/3p1np1/8/3PP3/2N2N2/PPP1BPPP/R1BQK2R w KQ -":[4,"e1g1"],"r1bqkbnr/pp1ppppp/2n5/2p5/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[38,"c5d4"],"r1bqkbnr/pp1ppppp/2n5/8/3NP3/8/PPP2PPP/RNBQKB1R b KQkq -":[38,"g8f6"],"r1bqkb1r/pp1ppppp/2n2n2/8/3NP3/2N5/PPP2PPP/R1BQKB1R b KQkq -":[18,"d7d6"],"r1bqkbnr/pp1p1ppp/2n1p3/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq -":[27,"b1c3"],"r1bqkbnr/1p1p1ppp/p1n1p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[11,"f1e2"],"r1b1kbnr/1pqp1ppp/p1n1p3/8/3NP3/2N1B3/PPP2PPP/R2QKB1R w KQkq -":[6,"f1d3"],"rnbqkb1r/pppppppp/5n2/8/8/5NP1/PPPPPP1P/RNBQKB1R b KQkq -":[16,"g7g6"],"rnbqkb1r/pppppppp/5n2/8/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[50,"b1c3"],"rnbqkb1r/pppp1ppp/4pn2/8/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[16,"g1f3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2P5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[12,"d2d4"],"rnbqk2r/ppp1bppp/4pn2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq -":[24,"c1g5"],"rn1qkbnr/pp2pppp/2p5/3pPb2/3P4/8/PPP2PPP/RNBQKBNR w KQkq -":[8,"h2h4"],"r2qkb1r/pp1bpppp/2np1n2/6B1/3NP3/2N5/PPP2PPP/R2QKB1R w KQkq -":[4,"d1d2"],"rnbqk2r/pppp1ppp/4pn2/8/1bPP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[17,"e2e3"],"rnbqk2r/pp1p1ppp/4pn2/2p5/1bPP4/2N1P3/PP3PPP/R1BQKBNR w KQkq -":[5,"g1f3"],"rnbqkb1r/pppppppp/5n2/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[61,"e7e6"],"rnbqkb1r/ppp2ppp/4pn2/3p2B1/2PP4/5N2/PP2PPPP/RN1QKB1R b KQkq -":[8,"f8e7"],"rnbqk2r/ppp2ppp/4pn2/3p2B1/1bPP4/2N2N2/PP2PPPP/R2QKB1R b KQkq -":[9,"h7h6"],"rnbqk2r/ppp2pp1/4pB1p/3p4/1bPP4/2N2N2/PP2PPPP/R2QKB1R b KQkq -":[8,"d8f6"],"rnbqkb1r/pp1p1ppp/4pn2/2pP4/2P5/5N2/PP2PPPP/RNBQKB1R b KQkq -":[8,"e6d5"],"rnbqkb1r/pp1p1ppp/5n2/2pP4/8/5N2/PP2PPPP/RNBQKB1R b KQkq -":[8,"g7g6"],"rnbqkb1r/pp3ppp/3p1n2/2pP4/8/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[17,"g7g6"],"rnbqkb1r/pp1p1ppp/4pn2/8/3NP3/2N5/PPP2PPP/R1BQKB1R b KQkq -":[11,"d7d6"],"rnbqk2r/ppp1bpp1/4pn1p/3p4/2PP3B/2N2N2/PP2PPPP/R2QKB1R b KQkq -":[8,"e8g8"],"r1bqkb1r/1ppp1ppp/p1n5/4p3/B3n3/5N2/PPPP1PPP/RNBQ1RK1 w kq -":[14,"d2d4"],"r1bqkb1r/2pp1ppp/p1n5/1p2p3/B2Pn3/5N2/PPP2PPP/RNBQ1RK1 w kq -":[13,"a4b3"],"r1bqkb1r/2p2ppp/p1n5/1p1pp3/3Pn3/1B3N2/PPP2PPP/RNBQ1RK1 w kq -":[12,"d4e5"],"r2qkb1r/2p2ppp/p1n1b3/1p1pP3/4n3/1B3N2/PPP2PPP/RNBQ1RK1 w kq -":[12,"d1e2"],"r2qk2r/2p1bppp/p1n1b3/1p1pP3/4n3/1B3N2/PPP1QPPP/RNB2RK1 w kq -":[4,"f1d1"],"rnbqkb1r/pppp1ppp/4pn2/8/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[22,"g2g3"],"rnbqkb1r/p1pp1ppp/1p2pn2/8/2P5/5NP1/PP1PPP1P/RNBQKB1R w KQkq -":[4,"f1g2"],"rn1q1rk1/pbppbppp/1p2pn2/8/2PP4/5NP1/PP2PPBP/RNBQ1RK1 w - -":[8,"b1c3"],"rn1q1rk1/pbppbppp/1p2p3/8/2PPn3/2N2NP1/PP2PPBP/R1BQ1RK1 w - -":[8,"d1c2"],"rn1q1rk1/pbppbppp/1p2p3/8/2PP4/2n2NP1/PPQ1PPBP/R1B2RK1 w - -":[5,"c2c3"],"rnbqkbnr/ppp1pppp/3p4/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[11,"g8f6"],"rnbqkb1r/ppp1pppp/3p1n2/8/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[6,"g7g6"],"rnbqkbnr/pp1ppppp/8/2p5/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[11,"c2c4"],"r1bqkbnr/pp1p1ppp/2n1p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R b KQkq -":[28,"d8c7"],"r1b1kbnr/ppqp1ppp/2n1p3/8/3NP3/2N1B3/PPP2PPP/R2QKB1R b KQkq -":[9,"a7a6"],"rnbqk2r/ppp1bpp1/4pB1p/3p4/2PP4/2N2N2/PP2PPPP/R2QKB1R b KQkq -":[7,"e7f6"],"rnbqk2r/ppp2pp1/4pb1p/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R b KQkq -":[5,"e8g8"],"r1bqkbnr/1pp2ppp/p1np4/4p3/B3P3/5N2/PPPP1PPP/RNBQK2R w KQkq -":[19,"c2c3"],"r2qkbnr/1ppb1ppp/p1np4/4p3/B3P3/5N2/PPPP1PPP/RNBQ1RK1 w kq -":[7,"d2d4"],"r2qkb1r/1ppb1ppp/p1np1n2/4p3/B2PP3/5N2/PPP2PPP/RNBQ1RK1 w kq -":[4,"a4c6"],"r2qkb1r/1pp2ppp/p1bp1n2/4p3/3PP3/5N2/PPP2PPP/RNBQ1RK1 w kq -":[4,"f1e1"],"r2qk2r/1pp1bppp/p1bp1n2/4p3/3PP3/5N2/PPP2PPP/RNBQR1K1 w kq -":[4,"b1c3"],"r1b1kbnr/1pqp1ppp/p1n1p3/8/3NP3/2NBB3/PPP2PPP/R2QK2R b KQkq -":[7,"g8f6"],"r1b1kb1r/1pqp1ppp/p1n1pn2/8/3NP3/2NBB3/PPP2PPP/R2Q1RK1 b kq -":[7,"b7b5"],"rnbqkbnr/pp1ppppp/2p5/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[17,"d7d5"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[49,"d2d4"],"rnbqkbnr/pp1p1ppp/4p3/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[39,"f3d4"],"r1bqkb1r/1p1pnppp/p1n1p3/8/3NP3/2N5/PPP1BPPP/R1BQK2R w KQkq -":[4,"f2f4"],"rn1qkb1r/pbpp1ppp/1p2pn2/8/2PP4/5NP1/PP2PP1P/RNBQKB1R w KQkq -":[7,"f1g2"],"rn1qk2r/pbppbppp/1p2pn2/8/2PP4/5NP1/PP2PPBP/RNBQK2R w KQkq -":[7,"e1g1"],"rnbqkb1r/p1pp1ppp/1p2pn2/8/2PP4/5NP1/PP2PP1P/RNBQKB1R b KQkq -":[10,"c8a6"],"r1bqkb1r/pp2pppp/2np1n2/6B1/3NP3/2N5/PPP2PPP/R2QKB1R b KQkq -":[18,"e7e6"],"r1bqkb1r/pp3ppp/2nppn2/6B1/3NP3/2N5/PPPQ1PPP/R3KB1R b KQkq -":[15,"a7a6"],"r1bqk2r/pp2bppp/2nppn2/6B1/3NP3/2N5/PPPQ1PPP/2KR1B1R b kq -":[7,"e8g8"],"r1bq1rk1/pp2bppp/2nppn2/6B1/3NPP2/2N5/PPPQ2PP/2KR1B1R b - -":[4,"d6d5"],"r1bq1rk1/pp2bppp/2n1pn2/3pP1B1/3N1P2/2N5/PPPQ2PP/2KR1B1R b - -":[4,"f6d7"],"rnbqkb1r/pppppp1p/5np1/8/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[9,"f8g7"],"rnbqk2r/ppppppbp/5np1/8/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[10,"e8g8"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PP4/2N2NP1/PP2PPBP/R1BQK2R b KQ -":[6,"b8d7"],"r1bq1rk1/pppnppbp/3p1np1/8/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b - -":[8,"e7e5"],"r1bq1rk1/pppn1pbp/3p1np1/4p3/2PPP3/2N2NP1/PP3PBP/R1BQ1RK1 b - -":[9,"c7c6"],"rnbqkbnr/1p1p1ppp/p3p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R b KQkq -":[15,"d8c7"],"r1bqkb1r/1ppp1ppp/p1n5/4p3/B2Pn3/5N2/PPP2PPP/RNBQ1RK1 b kq -":[9,"b7b5"],"r1bqkb1r/2pp1ppp/p1n5/1p2p3/3Pn3/1B3N2/PPP2PPP/RNBQ1RK1 b kq -":[9,"d7d5"],"r1bqkb1r/2p2ppp/p1n5/1p1pP3/4n3/1B3N2/PPP2PPP/RNBQ1RK1 b kq -":[9,"c8e6"],"r2qkb1r/2p2ppp/p1n1b3/1p1pP3/4n3/1B3N2/PPPN1PPP/R1BQ1RK1 b kq -":[4,"e4c5"],"rnbqk2r/pppp1ppp/4pn2/8/1bPP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[11,"c1d2"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[11,"c4d5"],"rnbqkbnr/ppp1pppp/8/3p4/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[24,"e7e6"],"rnbqkbnr/ppp2ppp/4p3/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[13,"c7c6"],"rnbqkb1r/1p3ppp/p2p1n2/4p3/3NP3/2N5/PPP1BPPP/R1BQK2R w KQkq -":[8,"d4b3"],"rnbqk2r/1p2bppp/p2p1n2/4p3/4P3/1NN5/PPP1BPPP/R1BQK2R w KQkq -":[6,"e1g1"],"rnbq1rk1/1p2bppp/p2p1n2/4p3/4P3/1NN5/PPP1BPPP/R1BQ1RK1 w - -":[4,"c1e3"],"rnbqkbnr/pp2pppp/2p5/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[5,"g8f6"],"rnbqkb1r/pp3ppp/2p1pn2/3p4/2PP4/2N1PN2/PP3PPP/R1BQKB1R b KQkq -":[15,"b8d7"],"r1bqkb1r/pp1n1ppp/2p1pn2/3p4/2PP4/2N1PN2/PPQ2PPP/R1B1KB1R b KQkq -":[5,"f8d6"],"rnbqkbnr/pppp1ppp/4p3/8/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[23,"b1c3"],"rnbqkbnr/ppp2ppp/4p3/3p4/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[7,"d2d4"],"r1bq1rk1/pp2bppp/2n2n2/2pp4/3P4/2N2NP1/PP2PPBP/R1BQ1RK1 w - -":[4,"c1g5"],"rnbqkb1r/ppp1pppp/5n2/3p4/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[16,"e7e6"],"rnbqkb1r/pp3ppp/4pn2/2pp4/2PP4/2N1PN2/PP3PPP/R1BQKB1R b KQkq -":[13,"b8c6"],"r1bqkb1r/pp3ppp/2n1pn2/2pp4/2PP4/P1N1PN2/1P3PPP/R1BQKB1R b KQkq -":[8,"a7a6"],"r1bqk2r/1p3ppp/p1n1pn2/2bp4/1PP5/P1N1PN2/5PPP/R1BQKB1R b KQkq -":[4,"c5a7"],"r1bqkb1r/2pp1ppp/p1n2n2/1p2p3/B3P3/5N2/PPPP1PPP/RNBQ1RK1 w kq -":[12,"a4b3"],"r1bq1rk1/2p1bppp/p2p1n2/np2p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 w - -":[30,"b3c2"],"r1bq1rk1/4bppp/p2p1n2/npp1p3/4P3/2P2N1P/PPBP1PP1/RNBQR1K1 w - -":[29,"d2d4"],"r1b2rk1/2q1bppp/p2p1n2/npp1p3/3PP3/2P2N1P/PPB2PP1/RNBQR1K1 w - -":[17,"b1d2"],"rnbqkb1r/pp1p1ppp/4pn2/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq -":[8,"b1c3"],"r1bqkb1r/pp1p1ppp/2n1pn2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[5,"d4b5"],"r1bqk2r/pp1p1ppp/2n1pn2/1N6/1b2P3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[4,"a2a3"],"r1bqk2r/pp1p1ppp/2n1pn2/1N6/4P3/P1b5/1PP2PPP/R1BQKB1R w KQkq -":[4,"b5c3"],"r1bqk2r/pp3ppp/2n1pn2/3p4/4P3/P1N5/1PP2PPP/R1BQKB1R w KQkq -":[4,"e4d5"],"r1b1kb1r/1p1npppp/p2p1n2/q5B1/2BNP3/2N5/PPP2PPP/R2QK2R w KQkq -":[6,"d1d2"],"r1b1kb1r/1p1n1ppp/p2ppn2/q5B1/2BNP3/2N5/PPPQ1PPP/R3K2R w KQkq -":[6,"e1g1"],"r1b1kb1r/1p1n1pp1/p2ppn1p/q5B1/2BNP3/2N5/PPPQ1PPP/R4RK1 w kq -":[4,"g5h4"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/2P5/PP1P1PPP/RNBQKBNR b KQkq -":[10,"g8f6"],"rnbqkb1r/pp1ppppp/5n2/2p1P3/8/2P5/PP1P1PPP/RNBQKBNR b KQkq -":[5,"f6d5"],"rnbqkb1r/pp1ppppp/8/2pnP3/3P4/2P5/PP3PPP/RNBQKBNR b KQkq -":[5,"c5d4"],"r1bqkb1r/1p3ppp/p1nppn2/6B1/3NP3/2N5/PPPQ1PPP/2KR1B1R b kq -":[11,"c8d7"],"r1bqk1nr/pp1pppbp/2n3p1/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[8,"c1e3"],"r1bqk2r/pp1pppbp/2n2np1/8/3NP3/2N1B3/PPP2PPP/R2QKB1R w KQkq -":[9,"f1c4"],"r1bq1rk1/pp1pppbp/2n2np1/8/2BNP3/2N1B3/PPP2PPP/R2QK2R w KQ -":[7,"c4b3"],"r1bq1rk1/pp2ppbp/2np1np1/8/3NP3/1BN1B3/PPP2PPP/R2QK2R w KQ -":[6,"f2f3"],"rnbqkbnr/pp2pppp/3p4/1Bp5/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq -":[14,"c8d7"],"rn1qkbnr/pp1Bpppp/3p4/2p5/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq -":[7,"d8d7"],"rnbqkbnr/pppppp1p/6p1/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[14,"d2d4"],"rnbqk1nr/ppppppbp/6p1/8/3PP3/8/PPP2PPP/RNBQKBNR w KQkq -":[13,"b1c3"],"rnbqkbnr/ppp1pppp/8/3p4/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[36,"c2c4"],"rnbqkbnr/pp2pppp/2p5/3p4/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[8,"d2d4"],"r1bqkb1r/pp1n1ppp/2p1pn2/3p4/2PP4/2N1PN2/PP3PPP/R1BQKB1R w KQkq -":[10,"f1d3"],"r1bqkb1r/pp1n1ppp/2p1pn2/8/2pP4/2NBPN2/PP3PPP/R1BQK2R w KQkq -":[5,"d3c4"],"r1bqkb1r/p2n1ppp/2p1pn2/1p6/2BP4/2N1PN2/PP3PPP/R1BQK2R w KQkq -":[5,"c4d3"],"rnbq1rk1/ppppppbp/5np1/8/2PPP3/2N2N2/PP3PPP/R1BQKB1R b KQ -":[10,"d7d6"],"r1bq1rk1/ppp2pbp/2np1np1/3Pp3/2P1P3/2N2N2/PP2BPPP/R1BQ1RK1 b - -":[7,"c6e7"],"r1bq1rk1/ppp1npbp/3p1np1/3Pp3/2P1P3/2N5/PP2BPPP/R1BQNRK1 b - -":[6,"f6d7"],"r1bqkb1r/pppp1ppp/2n2n2/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq -":[16,"e1g1"],"r1bqkb1r/pppp1ppp/2n5/1B2p3/4n3/5N2/PPPP1PPP/RNBQ1RK1 w kq -":[7,"d2d4"],"r1bqk2r/ppppbppp/2n5/1B2p3/3Pn3/5N2/PPP2PPP/RNBQ1RK1 w kq -":[4,"d1e2"],"r1bqk2r/ppppbppp/2nn4/1B2p3/3P4/5N2/PPP1QPPP/RNB2RK1 w kq -":[4,"b5c6"],"r1bqk2r/p1ppbppp/2pn4/4p3/3P4/5N2/PPP1QPPP/RNB2RK1 w kq -":[4,"d4e5"],"r1bqk2r/pnppbppp/2p5/4P3/8/5N2/PPP1QPPP/RNB2RK1 w kq -":[4,"c2c4"],"rnbqkb1r/pp1p1ppp/4pn2/2pP4/2P5/2N5/PP2PPPP/R1BQKBNR b KQkq -":[25,"e6d5"],"rnbqkb1r/pp1p1ppp/5n2/2pP4/8/2N5/PP2PPPP/R1BQKBNR b KQkq -":[25,"d7d6"],"rnbqkb1r/pp3ppp/3p1n2/2pP4/8/2N3P1/PP2PP1P/R1BQKBNR b KQkq -":[4,"g7g6"],"rnbqk2r/pp3pbp/3p1np1/2pP4/8/2N2NP1/PP2PPBP/R1BQK2R b KQkq -":[8,"e8g8"],"rnbq1rk1/pp3pbp/3p1np1/2pP4/8/2N2NP1/PP2PPBP/R1BQ1RK1 b - -":[11,"f8e8"],"rnbq1rk1/1p3pbp/p2p1np1/2pP4/P7/2N2NP1/1P2PPBP/R1BQ1RK1 b - -":[4,"f8e8"],"rnbqr1k1/1p3pbp/p2p1np1/2pP4/P7/2N3P1/1P1NPPBP/R1BQ1RK1 b - -":[5,"b8d7"],"rn1qkb1r/pbpp1ppp/1p2pn2/8/2PP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq -":[9,"c1g5"],"rnbqkb1r/pppppp1p/5np1/8/2P5/2N2N2/PP1PPPPP/R1BQKB1R b KQkq -":[8,"f8g7"],"rnbqk2r/ppppppbp/5np1/8/2P1P3/2N2N2/PP1P1PPP/R1BQKB1R b KQkq -":[6,"d7d6"],"r1bq1rk1/pppnnpbp/3p2p1/3Pp3/2P1P3/2NN4/PP2BPPP/R1BQ1RK1 b - -":[4,"f7f5"],"r1bq1rk1/pppnn1bp/3p2p1/3Ppp2/2P1P3/2NN4/PP1BBPPP/R2Q1RK1 b - -":[4,"d7f6"],"rnbqkb1r/ppp1pppp/5n2/3p4/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[15,"c2c4"],"rnbqk2r/ppp1bpp1/4pn1p/3p2B1/2PP4/2N2N2/PP2PPPP/R2QKB1R w KQkq -":[16,"g5h4"],"rnbq1rk1/ppp1bpp1/4pn1p/3p4/2PP3B/2N2N2/PP2PPPP/R2QKB1R w KQ -":[13,"e2e3"],"rnbq1rk1/p1p1bpp1/1p2pn1p/3p4/2PP3B/2N1PN2/PP3PPP/R2QKB1R w KQ -":[8,"f1d3"],"rn1q1rk1/pbp1bpp1/1p2pn1p/3p4/2PP3B/2NBPN2/PP3PPP/R2QK2R w KQ -":[5,"e1g1"],"r2q1rk1/pbpnbpp1/1p2pn1p/3p4/2PP3B/2NBPN2/PP3PPP/R2Q1RK1 w - -":[4,"d1e2"],"rnbqkb1r/pppp1ppp/5n2/4p3/2P5/2N3P1/PP1PPP1P/R1BQKBNR b KQkq -":[4,"f8b4"],"rnbqkbnr/pp2pppp/2p5/3p4/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[6,"g1f3"],"rnbqkb1r/1p2pppp/p2p1n2/6B1/3NP3/2N5/PPP2PPP/R2QKB1R b KQkq -":[15,"e7e6"],"rnbqkb1r/1p3ppp/p2ppn2/6B1/3NPP2/2N5/PPP3PP/R2QKB1R b KQkq -":[7,"h7h6"],"rnbqkb1r/pppp1ppp/4pn2/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[8,"c2c4"],"rn1q1rk1/pbpp1ppp/1p2pn2/8/1bPP4/2NBPN2/PP3PPP/R1BQK2R w KQ -":[4,"e1g1"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq -":[13,"b8c6"],"r1bqkbnr/pp1ppppp/2n5/2p5/4P3/2N3P1/PPPP1P1P/R1BQKBNR b KQkq -":[6,"g7g6"],"r1bqkbnr/pp1ppp1p/2n3p1/2p5/4P3/2N3P1/PPPP1PBP/R1BQK1NR b KQkq -":[6,"f8g7"],"r1bq1rk1/pp1n1ppp/4pn2/2pp4/1bPP4/P1NBPN2/1P3PPP/R1BQ1RK1 b - -":[4,"b4a5"],"rnbqkb1r/pppppp1p/5np1/8/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[7,"e2e4"],"r1bq1rk1/pppn1pbp/3p1np1/4p3/2PPP3/2N2N2/PP2BPPP/R1BQ1RK1 w - -":[4,"f1e1"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PPP3/2N2P2/PP4PP/R1BQKBNR w KQ -":[5,"c1e3"],"rnbq1rk1/ppp2pbp/3p1np1/4p3/2PPP3/2N1BP2/PP4PP/R2QKBNR w KQ -":[6,"d4d5"],"rnbqk2r/ppppppbp/5np1/8/2P5/5NP1/PP1PPP1P/RNBQKB1R w KQkq -":[4,"f1g2"],"rnbq1rk1/ppppppbp/5np1/8/2P5/5NP1/PP1PPPBP/RNBQK2R w KQ -":[4,"e1g1"],"rnbqkb1r/ppp2ppp/4pn2/3p4/3PP3/8/PPPN1PPP/R1BQKBNR w KQkq -":[6,"e4e5"],"rnbqkb1r/pppn1ppp/4p3/3pP3/3P4/8/PPPN1PPP/R1BQKBNR w KQkq -":[5,"f1d3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2P5/5NP1/PP1PPPBP/RNBQK2R b KQkq -":[14,"f8e7"],"rnbqk2r/ppp1bppp/4pn2/3p4/2P5/5NP1/PP1PPPBP/RNBQ1RK1 b kq -":[8,"e8g8"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PPP3/2N5/PP2BPPP/R1BQK1NR b KQkq -":[6,"e8g8"],"rnbq1rk1/ppp1ppbp/3p1np1/6B1/2PPP3/2N5/PP2BPPP/R2QK1NR b KQ -":[4,"c7c5"],"rnbqkb1r/pp3ppp/3ppn2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[18,"f2f4"],"rnbqk2r/pp2bppp/3ppn2/8/3NP3/2N5/PPP1BPPP/R1BQK2R w KQkq -":[5,"e1g1"],"rnbq1rk1/pp2bppp/3ppn2/8/3NP3/2N5/PPP1BPPP/R1BQ1RK1 w - -":[5,"f2f4"],"r1bq1rk1/pp2bppp/2nppn2/8/3NPP2/2N5/PPP1B1PP/R1BQ1RK1 w - -":[4,"c1e3"],"r4rk1/2qbbppp/p2p1n2/npp1p3/3PP3/2P2N1P/PPBN1PP1/R1BQR1K1 w - -":[6,"d2f1"],"r3r1k1/2qbbppp/p2p1n2/npp1p3/3PP3/2P2N1P/PPB2PP1/R1BQRNK1 w - -":[4,"b2b3"],"r1bq1rk1/3nbppp/p2p4/npp1p3/3PP3/2P2N1P/PPB2PP1/RNBQR1K1 w - -":[5,"b1d2"],"rnbqkbnr/ppp1pppp/3p4/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[20,"d2d4"],"rnbqkb1r/ppp1pppp/3p1n2/8/3PP3/8/PPP2PPP/RNBQKBNR w KQkq -":[13,"b1c3"],"rnbqkb1r/ppp1pp1p/3p1np1/8/3PP3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[11,"g1f3"],"r1b1kbnr/ppqp1ppp/2n1p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[13,"f1e2"],"r1b1kbnr/1pqp1ppp/p1n1p3/8/3NP3/2N3P1/PPP2P1P/R1BQKB1R w KQkq -":[4,"f1g2"],"rnbqkb1r/pppppppp/8/3nP3/8/8/PPPP1PPP/RNBQKBNR w KQkq -":[13,"d2d4"],"r1bqkb1r/pp2pppp/2np1n2/8/2BNP3/2N5/PPP2PPP/R1BQK2R b KQkq -":[7,"c8d7"],"rnbqkbnr/pp1ppppp/8/2p5/8/1P3N2/P1PPPPPP/RNBQKB1R b KQkq -":[4,"d7d5"],"rnbqkb1r/ppp2ppp/4pn2/3p4/3PP3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[6,"c1g5"],"rn1qkbnr/pp2ppp1/2p3bp/8/3P3P/6N1/PPP2PP1/R1BQKBNR w KQkq -":[6,"g1f3"],"r2qkbnr/pp1nppp1/2p3bp/8/3P3P/5NN1/PPP2PP1/R1BQKB1R w KQkq -":[6,"h4h5"],"r2qkbnr/pp1npppb/2p4p/7P/3P4/5NN1/PPP2PP1/R1BQKB1R w KQkq -":[5,"f1d3"],"r2qkbnr/pp1nppp1/2p4p/7P/3P4/3b1NN1/PPP2PP1/R1BQK2R w KQkq -":[5,"d1d3"],"rnbqk2r/ppppppbp/5np1/8/2PP4/5NP1/PP2PP1P/RNBQKB1R b KQkq -":[4,"e8g8"],"rnbqkb1r/pp1ppppp/5n2/2p5/2P5/5NP1/PP1PPP1P/RNBQKB1R b KQkq -":[7,"b7b6"],"rnbqkb1r/p2ppppp/1p3n2/2p5/2P5/5NP1/PP1PPPBP/RNBQK2R b KQkq -":[5,"c8b7"],"rn1qkb1r/pb1ppppp/1p3n2/2p5/2P5/5NP1/PP1PPPBP/RNBQ1RK1 b kq -":[5,"g7g6"],"r2qkb1r/1bpp1ppp/p1n2n2/1p2p3/4P3/1B3N2/PPPP1PPP/RNBQ1RK1 w kq -":[8,"d2d3"],"r2qk2r/1bppbppp/p1n2n2/1p2p3/4P3/1B1P1N2/PPP2PPP/RNBQ1RK1 w kq -":[6,"a2a4"],"rnbqkbnr/pppp1ppp/4p3/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[18,"g8f6"],"rnbqkb1r/ppp2ppp/4pn2/8/2pP4/2N1PN2/PP3PPP/R1BQKB1R b KQkq -":[4,"a7a6"],"r2qkbnr/1ppb1ppp/p1np4/4p3/B3P3/2P2N2/PP1P1PPP/RNBQK2R w KQkq -":[7,"d2d4"],"r2qkb1r/1ppb1ppp/p1np1n2/4p3/B2PP3/2P2N2/PP3PPP/RNBQK2R w KQkq -":[4,"b1d2"],"rn1qkbnr/pp2ppp1/2p4p/3pPb2/3P3P/8/PPP2PP1/RNBQKBNR w KQkq -":[4,"g2g4"],"r1bqkbnr/pp1npppp/2p5/8/3PN3/8/PPP2PPP/R1BQKBNR w KQkq -":[13,"g1f3"],"r1bqkb1r/pp1npppp/2p2n2/8/3PN3/5N2/PPP2PPP/R1BQKB1R w KQkq -":[8,"e4g3"],"r1bqkb1r/pp1n1ppp/2p1pn2/8/3P4/5NN1/PPP2PPP/R1BQKB1R w KQkq -":[5,"f1d3"],"rnbq1rk1/ppp2ppp/4pn2/3p4/1bPP4/P1NBP3/1P3PPP/R1BQK1NR b KQ -":[6,"d5c4"],"rnbq1rk1/ppp2ppp/4pn2/8/1bBP4/P1N1P3/1P3PPP/R1BQK1NR b KQ -":[5,"b4d6"],"rnbq1rk1/ppp2ppp/3bpn2/8/2BP4/P1N1PN2/1P3PPP/R1BQK2R b KQ -":[5,"b8c6"],"rnbqkb1r/pppppp1p/5np1/8/8/5NP1/PPPPPP1P/RNBQKB1R w KQkq -":[4,"b2b3"],"rnbqk2r/ppppppbp/5np1/8/8/1P3NP1/P1PPPP1P/RNBQKB1R w KQkq -":[4,"c1b2"],"rnbqkb1r/pppp1ppp/8/4p3/3Pn3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[5,"f1d3"],"rnbqkb1r/ppp2ppp/8/3pp3/3Pn3/3B1N2/PPP2PPP/RNBQK2R w KQkq -":[5,"f3e5"],"rnbqk2r/ppp2ppp/3b4/3pN3/3Pn3/3B4/PPP2PPP/RNBQK2R w KQkq -":[5,"e1g1"],"rnbq1rk1/ppp2ppp/3b4/3pN3/3Pn3/3B4/PPP2PPP/RNBQ1RK1 w - -":[4,"c2c4"],"rnbqkbnr/pppppppp/8/8/8/6P1/PPPPPP1P/RNBQKBNR b KQkq -":[6,"g7g6"],"rnbqkbnr/pppppp1p/6p1/8/8/6P1/PPPPPPBP/RNBQK1NR b KQkq -":[4,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/8/5NP1/PPPPPPBP/RNBQK2R b KQkq -":[6,"e7e5"],"rnbqk2r/ppppppbp/5np1/8/8/5NP1/PPPPPPBP/RNBQ1RK1 b kq -":[6,"e8g8"],"rnbqk2r/pppp1ppp/4pn2/8/1bPP4/5N2/PP1BPPPP/RN1QKB1R b KQkq -":[5,"d8e7"],"rnbqk2r/ppp1bppp/4pn2/3p4/2P5/5NP1/PP1PPPBP/RNBQK2R w KQkq -":[5,"e1g1"],"rnbq1rk1/ppp1bppp/4pn2/3p4/2PP4/5NP1/PP2PPBP/RNBQK2R w KQ -":[5,"e1g1"],"rnbqkb1r/pp3p1p/3p1np1/2pP4/8/2N2NP1/PP2PP1P/R1BQKB1R b KQkq -":[5,"f8g7"],"r1bq1rk1/2p1bpp1/p1np1n1p/1p2p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 w - -":[9,"d2d4"],"r1bqr1k1/2p1bpp1/p1np1n1p/1p2p3/3PP3/1BP2N1P/PP3PP1/RNBQR1K1 w - -":[9,"b1d2"],"r1bqrbk1/2p2pp1/p1np1n1p/1p2p3/3PP3/1BP2N1P/PP1N1PP1/R1BQR1K1 w - -":[8,"d2f1"],"rnbqkbnr/pp1ppppp/8/2p5/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[16,"g1f3"],"r1bqk2r/pp2bppp/2n1p3/2pn4/8/2N2NP1/PP1PPPBP/R1BQ1RK1 w kq -":[4,"d2d4"],"rnbqkb1r/pp1p1ppp/4pn2/2p5/2PP4/5NP1/PP2PP1P/RNBQKB1R b KQkq -":[4,"c5d4"],"rnbqkb1r/pp1p1ppp/4pn2/8/2PN4/6P1/PP2PP1P/RNBQKB1R b KQkq -":[5,"d7d5"],"rnbqkb1r/pp3ppp/4pn2/3p4/2PN4/6P1/PP2PPBP/RNBQK2R b KQkq -":[5,"e6e5"],"rnbq1rk1/pp3ppp/4pn2/2p5/1bBP4/2N1PN2/PP3PPP/R1BQ1RK1 b - -":[5,"b8d7"],"rnbqkbnr/pppp1ppp/8/4p3/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[14,"b1c3"],"rnbqkb1r/pppp1ppp/5n2/4p3/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[13,"g1f3"],"r1bqkb1r/pppp1ppp/2n2n2/4p3/2P5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[11,"g2g3"],"r1bqk2r/pppp1ppp/2n2n2/4p3/1bP5/2N2NP1/PP1PPP1P/R1BQKB1R w KQkq -":[6,"c3d5"],"rnbqkbnr/ppp1pp1p/3p2p1/8/3PP3/8/PPP2PPP/RNBQKBNR w KQkq -":[7,"b1c3"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3PP3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[10,"g1f3"],"rnbqkb1r/ppp2ppp/5n2/3p4/3P4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[4,"c1g5"],"rnbqkb1r/pppppp1p/5np1/8/2P5/5NP1/PP1PPP1P/RNBQKB1R b KQkq -":[10,"f8g7"],"rnbqk2r/ppppppbp/5np1/8/2P5/5NP1/PP1PPPBP/RNBQK2R b KQkq -":[11,"e8g8"],"rnbq1rk1/ppppppbp/5np1/8/2P5/5NP1/PP1PPPBP/RNBQ1RK1 b - -":[11,"d7d6"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PP4/5NP1/PP2PPBP/RNBQ1RK1 b - -":[14,"b8d7"],"rnbqkb1r/pppppp1p/5np1/8/3P4/5NP1/PPP1PP1P/RNBQKB1R b KQkq -":[6,"f8g7"],"rnbqk2r/ppppppbp/5np1/8/3P4/5NP1/PPP1PPBP/RNBQK2R b KQkq -":[7,"e8g8"],"rnbq1rk1/ppppppbp/5np1/8/3P4/5NP1/PPP1PPBP/RNBQ1RK1 b - -":[8,"c7c5"],"rnbq1rk1/pp1pppbp/5np1/2p5/2PP4/5NP1/PP2PPBP/RNBQ1RK1 b - -":[5,"b8c6"],"r1bq1rk1/2p1bppp/p1n2n2/1p1pp3/4P3/1BP2N2/PP1P1PPP/RNBQR1K1 w - -":[7,"e4d5"],"r1bq1rk1/2p1bppp/p1n5/1p1np3/8/1BP2N2/PP1P1PPP/RNBQR1K1 w - -":[7,"f3e5"],"r1bq1rk1/2p1bppp/p7/1p1nn3/8/1BP5/PP1P1PPP/RNBQR1K1 w - -":[7,"e1e5"],"r1bq1rk1/4bppp/p1p5/1p1nR3/8/1BP5/PP1P1PPP/RNBQ2K1 w - -":[6,"d2d4"],"r1bqk2r/2p1bppp/p1np1n2/1p2p3/4P3/1BP2N2/PP1P1PPP/RNBQR1K1 b kq -":[6,"e8g8"],"rnbqkbnr/ppp2ppp/4p3/3p4/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[15,"d2d4"],"rnbq1rk1/ppp2pp1/4pb1p/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ -":[4,"a1c1"],"rnbq1rk1/pp3pp1/2p1pb1p/3p4/2PP4/2N1PN2/PP3PPP/2RQKB1R w K -":[4,"f1d3"],"r1bqkbnr/pp1ppp1p/2n3p1/1Bp5/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq -":[5,"e1g1"],"rnbqkb1r/pppppp1p/5np1/8/8/5NP1/PPPPPPBP/RNBQK2R b KQkq -":[7,"f8g7"],"rnbq1rk1/pp2ppbp/3p1np1/2p5/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b - -":[4,"b8c6"],"rnbqkbnr/1p1p1ppp/p3p3/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq -":[15,"b1c3"],"rnb1kbnr/1pqp1ppp/p3p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[10,"f1e2"],"rnbq1rk1/pppp1ppp/4pn2/8/1bPP4/2N1P3/PP3PPP/R1BQKBNR w KQ -":[5,"f1d3"],"r2q1rk1/2p1bppp/p1np1n2/1p2p3/3PP1b1/1BP2N2/PP3PPP/RNBQR1K1 w - -":[6,"c1e3"],"rnbqk2r/pppp1ppp/4pn2/8/1bP5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[5,"d2d4"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/2P2N2/PP1P1PPP/RNBQKB1R b KQkq -":[4,"d7d5"],"rnbqkbnr/pp3ppp/4p3/2pP4/8/2P2N2/PP1P1PPP/RNBQKB1R b KQkq -":[4,"e6d5"],"rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[6,"e4d5"],"rnbqk2r/pppp1ppp/4pn2/8/1bPP4/2N5/PPQ1PPPP/R1B1KBNR b KQkq -":[6,"e8g8"],"rnbqkb1r/1p2pppp/p2p1n2/8/3NP3/2N5/PPP1BPPP/R1BQK2R b KQkq -":[10,"e7e5"],"rnbqkb1r/pp1ppppp/5n2/2p5/2P5/2N2N2/PP1PPPPP/R1BQKB1R b KQkq -":[21,"d7d5"],"r1bqkb1r/pp1n1ppp/2p1pn2/3p4/2PP4/2NBPN2/PP3PPP/R1BQK2R b KQkq -":[8,"f8b4"],"rnbqkb1r/pp3p1p/3p1np1/2pP4/4P3/2N2N2/PP3PPP/R1BQKB1R b KQkq -":[8,"f8g7"],"rnbqk2r/ppp1bppp/4pn2/3p4/2PP4/5NP1/PP2PP1P/RNBQKB1R w KQkq -":[4,"f1g2"],"rnbqkbnr/pppppp1p/6p1/8/8/5NP1/PPPPPP1P/RNBQKB1R b KQkq -":[4,"f8g7"],"rnb1kbnr/1pqp1ppp/p3p3/8/3NP3/2NB4/PPP2PPP/R1BQK2R b KQkq -":[8,"b8c6"],"r1bqr1k1/pp1nbppp/2p2n2/3p2B1/3P4/2NBPN2/PPQ2PPP/R3K2R w KQ -":[5,"e1g1"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3PP3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[6,"f1c4"],"rn1qk2r/pbppbppp/1p2pn2/8/2PP4/5NP1/PP2PPBP/RNBQ1RK1 b kq -":[4,"e8g8"],"rn1q1rk1/pbppbppp/1p2pn2/8/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b - -":[5,"f6e4"],"rnbqkb1r/p2ppppp/1p3n2/2p5/2P5/5NP1/PP1PPP1P/RNBQKB1R w KQkq -":[8,"f1g2"],"rn1qkb1r/pb1ppppp/1p3n2/2p5/2P5/5NP1/PP1PPPBP/RNBQK2R w KQkq -":[11,"e1g1"],"rn1qkb1r/pb1ppp1p/1p3np1/2p5/2P5/5NP1/PP1PPPBP/RNBQ1RK1 w kq -":[7,"d2d4"],"r1bqkbnr/1p1p1ppp/p1n1p3/8/3NP3/2N3P1/PPP2P1P/R1BQKB1R b KQkq -":[6,"d7d6"],"r1bqkbnr/1p3ppp/p1npp3/8/3NP3/2N3P1/PPP2PBP/R1BQK2R b KQkq -":[4,"c8d7"],"r2qkbnr/1p1b1ppp/p1npp3/8/3NP3/2N3P1/PPP2PBP/R1BQ1RK1 b kq -":[4,"g8f6"],"rnbqkb1r/ppp2ppp/4pn2/8/Q1p5/5NP1/PP1PPPBP/RNB1K2R b KQkq -":[5,"b8d7"],"r1bqkb1r/pppn1ppp/4pn2/8/2Q5/5NP1/PP1PPPBP/RNB1K2R b KQkq -":[4,"c7c5"],"r1bqkb1r/pp3ppp/2n1pn2/2pP4/3P4/2N1PN2/PP3PPP/R1BQKB1R b KQkq -":[4,"f6d5"],"rnbq1rk1/pp3ppp/4pn2/2pp4/1bPP4/2NBPN2/PP3PPP/R1BQK2R w KQ -":[4,"e1g1"],"r1bqkbnr/pp2pppp/2np4/1Bp5/4P3/5N2/PPPP1PPP/RNBQ1RK1 b kq -":[4,"c8d7"],"rnbqkbnr/pp2pppp/2p5/8/3Pp3/8/PPPN1PPP/R1BQKBNR w KQkq -":[10,"d2e4"],"rnbqkb1r/pppp1ppp/5n2/4N3/4P3/8/PPPP1PPP/RNBQKB1R b KQkq -":[8,"d7d6"],"rnbqkb1r/ppp2ppp/3p1n2/8/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[8,"f6e4"],"rnbqkb1r/ppp2ppp/3p4/8/3Pn3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[5,"d6d5"],"rnbqkb1r/ppp2ppp/8/3p4/3Pn3/3B1N2/PPP2PPP/RNBQK2R b KQkq -":[5,"f8e7"],"rnbqk2r/ppp1bppp/8/3p4/3Pn3/3B1N2/PPP2PPP/RNBQ1RK1 b kq -":[5,"b8c6"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2P5/5NP1/PP1PPP1P/RNBQKB1R w KQkq -":[8,"f1g2"],"rnbqkb1r/pp1ppppp/5n2/2p5/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[4,"c5d4"],"rnbqkb1r/pp2pppp/5n2/2pP4/8/2N2N2/PP1PPPPP/R1BQKB1R b KQkq -":[10,"f6d5"],"rnbqkb1r/pp2pppp/8/2pn4/4P3/2N2N2/PP1P1PPP/R1BQKB1R b KQkq -":[4,"d5b4"],"rnbqkb1r/pp1p1ppp/4pn2/2p5/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[5,"c5d4"],"rnbqkb1r/pp1p1ppp/4pn2/8/2PN4/2N5/PP2PPPP/R1BQKB1R b KQkq -":[5,"f8b4"],"rnbqk2r/pp1p1ppp/4pn2/8/1bPN4/2N5/PP1BPPPP/R2QKB1R b KQkq -":[4,"b8c6"],"r1bqkbnr/pp3ppp/2n1p3/2pp4/3PP3/5N2/PPPN1PPP/R1BQKB1R w KQkq -":[11,"e4d5"],"rnbqkbnr/pppppp1p/6p1/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[6,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/3P4/5NP1/PPP1PP1P/RNBQKB1R b KQkq -":[4,"c7c5"],"rnbqkbnr/ppp1pp1p/3p2p1/8/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[6,"f8g7"],"rnbqkb1r/pp1ppppp/5n2/2p5/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[6,"g2g3"],"rnbqkb1r/p2p1ppp/1p2pn2/2p5/2P5/2N2NP1/PP1PPP1P/R1BQKB1R w KQkq -":[6,"f1g2"],"rn1qkb1r/pb1p1ppp/1p2pn2/2p5/2P5/2N2NP1/PP1PPPBP/R1BQK2R w KQkq -":[5,"e1g1"],"rn1qk2r/pb1pbppp/1p2pn2/2p5/2P5/2N2NP1/PP1PPPBP/R1BQ1RK1 w kq -":[4,"d2d4"],"rnb1kb1r/1p3ppp/pq1ppn2/6B1/3NPP2/2N5/PPP3PP/R2QKB1R w KQkq -":[8,"d1d2"],"rnb1kb1r/1p3ppp/p2ppn2/6B1/3NPP2/2N5/PqPQ2PP/R3KB1R w KQkq -":[8,"a1b1"],"rnbqkb1r/ppp1pppp/3p1n2/8/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[9,"c8f5"],"rnbqkb1r/pppp1ppp/5n2/4p3/2P5/2N2N2/PP1PPPPP/R1BQKB1R b KQkq -":[12,"b8c6"],"rnbqkb1r/pp2pppp/2p2n2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[4,"e7e6"],"rnbqkb1r/pp3ppp/2p1pn2/3p2B1/2PP4/2N2N2/PP2PPPP/R2QKB1R b KQkq -":[7,"h7h6"],"rnbqkb1r/pp3ppp/3p1n2/2pP4/4P3/2N5/PP3PPP/R1BQKBNR b KQkq -":[8,"g7g6"],"rnbqk2r/pppp1ppp/4pn2/8/1bPP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[4,"c7c5"],"rnbq1rk1/pp1p1ppp/4pn2/2p5/1bPP4/2NBPN2/PP3PPP/R1BQK2R b KQ -":[4,"d7d5"],"r1b1kbnr/1pqp1ppp/p1n1p3/8/3NP3/2N5/PPP1BPPP/R1BQK2R w KQkq -":[7,"e1g1"],"r1bqkb1r/pp1n1ppp/2n1p3/2ppP3/3P4/2PB4/PP1N1PPP/R1BQK1NR w KQkq -":[4,"g1e2"],"rnbqkbnr/ppp1pppp/8/3p4/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[11,"g8f6"],"rnbq1rk1/ppp2pp1/4pb1p/3p4/2PP4/2N1PN2/PP3PPP/2RQKB1R b K -":[4,"c7c6"],"rnbq1rk1/pp3pp1/2p1pb1p/3p4/2PP4/2NBPN2/PP3PPP/2RQK2R b K -":[4,"b8d7"],"r1bq1rk1/pp1n1pp1/2p1pb1p/3p4/2PP4/2NBPN2/PP3PPP/2RQ1RK1 b - -":[4,"d5c4"],"r1bq1rk1/pp1n1pp1/2p1pb1p/8/2BP4/2N1PN2/PP3PPP/2RQ1RK1 b - -":[4,"e6e5"],"rnb1kb1r/1p3ppp/p2ppn2/6B1/3NPP2/q1N5/P1PQ2PP/1R2KB1R w Kkq -":[5,"f1e2"],"r1bqkb1r/1p3pp1/p1nppn1p/6B1/3NP3/2N5/PPPQ1PPP/2KR1B1R w kq -":[9,"g5e3"],"r2qkb1r/1p1b1pp1/p1nppn1p/8/3NP3/2N1B3/PPPQ1PPP/2KR1B1R w kq -":[4,"f2f3"],"rnbqkbnr/ppp1pppp/3p4/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[11,"e7e5"],"rnbqk1nr/ppp1ppbp/3p2p1/8/2PPP3/2N5/PP3PPP/R1BQKBNR b KQkq -":[6,"g8f6"],"rnbqkbnr/ppp2ppp/3p4/4p3/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[4,"b8d7"],"r1bqkbnr/pppn1ppp/3p4/4p3/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[4,"g8f6"],"r1bqkb1r/pppn1ppp/3p1n2/4p3/2PPP3/2N2N2/PP3PPP/R1BQKB1R b KQkq -":[4,"g7g6"],"rnbqkb1r/pp3ppp/4pn2/3p4/2PP4/2N5/PP3PPP/R1BQKBNR w KQkq -":[7,"g1f3"],"rnbqk2r/pp2bppp/4pn2/3p4/2PP4/2N2N2/PP3PPP/R1BQKB1R w KQkq -":[7,"c4d5"],"rnbqk1nr/ppp1bppp/4p3/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[4,"g1f3"],"rnbqkb1r/p1pp1ppp/1p2pn2/8/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[5,"c8b7"],"rn1qkb1r/pbpp1ppp/1p2pn2/8/2PP4/P1N2N2/1P2PPPP/R1BQKB1R b KQkq -":[4,"d7d5"],"rnbqk1nr/ppppppbp/6p1/8/2PPP3/8/PP3PPP/RNBQKBNR b KQkq -":[5,"d7d6"],"rnbqkbnr/pp1ppppp/2p5/8/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[9,"e2e4"],"rnbqkbnr/pp2pppp/2p5/3p4/2PP4/8/PP2PPPP/RNBQKBNR w KQkq -":[12,"b1c3"],"rnbqkb1r/pp2pppp/2p2n2/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[8,"e2e3"],"rnbqk2r/pp2bppp/5n2/3p4/3P4/2N2N2/PP3PPP/R1BQKB1R w KQkq -":[4,"f1b5"],"r1bqkbnr/pp1p1ppp/2n1p3/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[5,"d2d4"],"r1bq1rk1/4bppp/p1np1n2/1pp1p3/3PP3/2P2N1P/PPB2PP1/RNBQR1K1 w - -":[4,"b1d2"],"rnbq1rk1/ppppppbp/5np1/8/2PP4/5NP1/PP2PPBP/RNBQK2R b KQ -":[8,"d7d6"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R b KQkq -":[7,"a7a6"],"rnbqkbnr/pppp1ppp/4p3/8/2P5/2N5/PP1PPPPP/R1BQKBNR b KQkq -":[4,"g8f6"],"rnbqkb1r/pp3ppp/2p1pn2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq -":[11,"e2e3"],"rn1q1rk1/pb1pbppp/1p2pn2/2p5/2P5/1P3NP1/PB1PPPBP/RN1Q1RK1 w - -":[4,"e2e3"],"rn2kbnr/pp1qpppp/3p4/2p5/4P3/5N2/PPPP1PPP/RNBQ1RK1 b kq -":[5,"g8f6"],"r1bq1rk1/2pnbppp/p2p1n2/1p2p3/4P3/1BPP1N1P/PP3PP1/RNBQR1K1 w - -":[4,"b1d2"],"r2q1rk1/1bpnbppp/p2p1n2/1p2p3/4P3/1BPP1N1P/PP1N1PP1/R1BQR1K1 w - -":[5,"d2f1"],"r2q1rk1/1bp1bppp/p2p1n2/1pn1p3/4P3/1BPP1N1P/PP3PP1/R1BQRNK1 w - -":[4,"b3c2"],"r2qr1k1/1bp1bppp/p2p1n2/1pn1p3/4P3/2PP1N1P/PPB2PP1/R1BQRNK1 w - -":[4,"f1g3"],"r2qrbk1/1bp2ppp/p2p1n2/1pn1p3/4P3/2PP1NNP/PPB2PP1/R1BQR1K1 w - -":[5,"b2b4"],"r2qrbk1/1bpn1ppp/p2p1n2/1p2p3/3PP3/2P2N1P/PPB2PP1/R1BQRNK1 w - -":[4,"f1g3"],"rnbqkbnr/pp2pppp/2p5/3p4/3PP3/8/PPPN1PPP/R1BQKBNR b KQkq -":[9,"d5e4"],"rnbqkbnr/pp2pppp/2p5/8/3PN3/8/PPP2PPP/R1BQKBNR b KQkq -":[15,"b8d7"],"r1bqkbnr/pp1npppp/2p5/8/2BPN3/8/PPP2PPP/R1BQK1NR b KQkq -":[6,"g8f6"],"r1b1kb1r/1pqp1ppp/p1n1pn2/8/3NP3/2NBB3/PPP2PPP/R2QK2R w KQkq -":[4,"e1g1"],"rnbqkb1r/pp2pp1p/3p1np1/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[10,"c1e3"],"rnbqk2r/pp2ppbp/3p1np1/8/3NP3/2N1B3/PPP2PPP/R2QKB1R w KQkq -":[5,"f2f3"],"r1bqk2r/pp2ppbp/2np1np1/8/3NP3/2N1BP2/PPP3PP/R2QKB1R w KQkq -":[4,"d1d2"],"rn1q1rk1/pb1pppbp/1p3np1/2p5/2P5/1P3NP1/PB1PPPBP/RN1Q1RK1 w - -":[4,"b1c3"],"rnb1k2r/ppp2pp1/4pq1p/3p4/1bPP4/2N1PN2/PP3PPP/R2QKB1R b KQkq -":[5,"c7c5"],"r1bq1rk1/2ppbppp/p1n2n2/1p2p3/P3P3/1B3N2/1PPP1PPP/RNBQR1K1 b - -":[5,"c8b7"],"r2q1rk1/1bppbppp/p1n2n2/1p2p3/P3P3/1B1P1N2/1PP2PPP/RNBQR1K1 b - -":[4,"d7d6"],"rnbqkb1r/pp1p1ppp/4pn2/2p5/2P5/2N2NP1/PP1PPP1P/R1BQKB1R b KQkq -":[8,"b7b6"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PPP3/2N1BP2/PP4PP/R2QKBNR b KQ -":[8,"b8c6"],"rnbqkb1r/ppp1pppp/5n2/8/2pP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[7,"e2e3"],"rnbqkb1r/ppp2ppp/4pn2/8/2pP4/4PN2/PP3PPP/RNBQKB1R w KQkq -":[4,"f1c4"],"rnbqkb1r/pp3ppp/4pn2/2p5/2BP4/4PN2/PP3PPP/RNBQK2R w KQkq -":[6,"e1g1"],"rnbqkb1r/1p3ppp/p3pn2/2p5/2BP4/4PN2/PP3PPP/RNBQ1RK1 w kq -":[5,"a2a4"],"rnbqkb1r/pp1p1p1p/5np1/2pP4/8/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[6,"f8g7"],"rnbqkb1r/pppp1ppp/4pn2/8/3P4/5NP1/PPP1PP1P/RNBQKB1R b KQkq -":[7,"b7b5"],"r1bq1rk1/3nbppp/p2p4/np2p3/3pP3/2P2N1P/PPBN1PP1/R1BQR1K1 w - -":[4,"c3d4"],"r1bq1rk1/3nbppp/p1np4/1p2p3/3PP3/5N1P/PPBN1PP1/R1BQR1K1 w - -":[5,"d2b3"],"rnbqkb1r/1p2pppp/p2p1n2/8/3NPP2/2N5/PPP3PP/R1BQKB1R b KQkq -":[6,"d8c7"],"r1bqkb1r/1p1npppp/p2p1n2/6B1/3NP3/2N5/PPP2PPP/R2QKB1R w KQkq -":[7,"f1c4"],"rnbqkbnr/pp2pppp/2p5/3p4/2P1P3/8/PP1P1PPP/RNBQKBNR w KQkq -":[5,"e4d5"],"r1bqk2r/1pp1bppp/p1p2n2/4p3/4P3/5N2/PPPP1PPP/RNBQ1RK1 w kq -":[5,"d2d3"],"rnbq1rk1/ppp1bppp/4pn2/3p4/2P5/5NP1/PP1PPPBP/RNBQ1RK1 w - -":[4,"d2d4"],"rnbqkb1r/pp2pppp/2p2n2/3p4/2PP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[13,"b1c3"],"r1bqrnk1/pp2bppp/2p2n2/3p2B1/3P4/2NBPN2/PPQ2PPP/R4RK1 w - -":[4,"a1e1"],"rnbqkb1r/pp2pppp/2p2n2/8/3PN3/8/PPP2PPP/R1BQKBNR w KQkq -":[5,"e4f6"],"r1bqk2r/pp1pppbp/2n2np1/2p5/2P5/2N2NP1/PP1PPPBP/R1BQ1RK1 b kq -":[4,"e8g8"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PPP3/2N2P2/PP4PP/R1BQKBNR b KQkq -":[14,"e8g8"],"rnbqkb1r/p2p1ppp/1p2pn2/2p5/2P5/2N2NP1/PP1PPPBP/R1BQK2R b KQkq -":[5,"c8b7"],"rn1qkb1r/pb1p1ppp/1p2pn2/2p5/2P5/2N2NP1/PP1PPPBP/R1BQ1RK1 b kq -":[5,"f8e7"],"rn1qk2r/pb1pbppp/1p2pn2/2p5/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b kq -":[5,"c5d4"],"r1bqkb1r/pp1ppppp/2n2n2/2p5/2P5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[9,"e2e3"],"r1bqkbnr/pp3ppp/2npp3/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[7,"c1e3"],"r1bqkb1r/pp3ppp/2nppn2/8/3NP3/2N1B3/PPP2PPP/R2QKB1R w KQkq -":[5,"f2f4"],"rnbqkbnr/1p1p1ppp/p3p3/8/3NP3/3B4/PPP2PPP/RNBQK2R b KQkq -":[7,"b8c6"],"r1b1kb1r/1pqp1ppp/p1n1pn2/8/3NP3/2N5/PPP1BPPP/R1BQ1RK1 w kq -":[6,"c1e3"],"rnbqkbnr/ppp1pppp/8/8/2pP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[4,"g8f6"],"rnbqkb1r/ppp1pppp/5n2/8/2pP4/4PN2/PP3PPP/RNBQKB1R b KQkq -":[6,"c8g4"],"rnbqkb1r/ppp2ppp/3p1n2/4N3/4P3/8/PPPP1PPP/RNBQKB1R w KQkq -":[4,"e5f3"],"rnbqkb1r/ppp2ppp/3p4/8/4n3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[4,"d2d4"],"r1bq1rk1/pp1n1pbp/2pp1np1/4p3/2PPP3/2N2NPP/PP3PB1/R1BQ1RK1 b - -":[5,"d8a5"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/2N3P1/PPPP1P1P/R1BQKBNR b KQkq -":[4,"d7d5"],"rnbqk2r/pp3pbp/3p1np1/2pP4/4P3/2N2N2/PP2BPPP/R1BQK2R b KQkq -":[7,"e8g8"],"rnbq1rk1/pp3pbp/3p1np1/2pP4/4P3/2N2N2/PP2BPPP/R1BQ1RK1 b - -":[8,"f8e8"],"rnbqr1k1/pp3pbp/3p1np1/2pP4/4P3/2N5/PP1NBPPP/R1BQ1RK1 b - -":[6,"b8a6"],"rnbq1rk1/ppp1bppp/4pn2/3p2B1/2PP4/2N2N2/PP2PPPP/R2QKB1R w KQ -":[4,"e2e3"],"r1bqkb1r/pp2pppp/2np1n2/8/3NP3/2N5/PPP1BPPP/R1BQK2R b KQkq -":[4,"e7e5"],"rnbqkb1r/1p3ppp/p2ppn2/8/3NPP2/2N5/PPP3PP/R1BQKB1R w KQkq -":[6,"f1e2"],"rnbqk2r/1p2bppp/p2ppn2/8/3NPP2/2N5/PPP1B1PP/R1BQK2R w KQkq -":[4,"e1g1"],"r1bqkb1r/pp2pppp/2np1n2/8/3NP3/2N3P1/PPP2P1P/R1BQKB1R b KQkq -":[4,"g7g6"],"r1bqk1nr/pp1pppbp/2n3p1/2p5/4P3/2NP2P1/PPP2PBP/R1BQK1NR b KQkq -":[5,"d7d6"],"rnbqkb1r/p1pp1ppp/1p2pn2/8/2PP4/P4N2/1P2PPPP/RNBQKB1R b KQkq -":[5,"c8b7"],"r1b2rk1/2q1bppp/p1np1n2/1pp1p3/3PP3/2P2N1P/PPBN1PP1/R1BQR1K1 w - -":[6,"d4c5"],"r1b2rk1/2q1bppp/p1n2n2/1pp1p3/4P3/2P2N1P/PPBN1PP1/R1BQR1K1 w - -":[4,"d2f1"],"rnbqkbnr/pp2pppp/3p4/8/3QP3/5N2/PPP2PPP/RNB1KB1R b KQkq -":[4,"b8c6"],"r1bq1rk1/2pn1ppp/p2p1b2/np2p3/P2PP3/1BP2N1P/1P3PP1/RNBQR1K1 w - -":[5,"b3c2"],"r1bq1rk1/2p2ppp/pn1p1b2/np2p3/P2PP3/2P2N1P/1PB2PP1/RNBQR1K1 w - -":[5,"a4b5"],"r1bq1rk1/2p2ppp/1n1p1b2/np2p3/3PP3/2P2N1P/1PB2PP1/RNBQR1K1 w - -":[5,"b1d2"],"r1bq1rk1/5ppp/1n1p1b2/npp1p3/3PP3/2P2N1P/1PBN1PP1/R1BQR1K1 w - -":[5,"d4c5"],"rnbq1rk1/pp1pppbp/5np1/2pP4/2P1P3/2N2N2/PP3PPP/R1BQKB1R b KQ -":[4,"d7d6"],"r1bqkb1r/pp1p1ppp/2n2n2/4p3/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[4,"d4b5"],"r1bqkb1r/pp3ppp/2np1n2/1N2p3/4P3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[4,"c3d5"],"rnbqkb1r/ppp1pppp/3p1n2/8/2PP4/8/PP2PPPP/RNBQKBNR w KQkq -":[4,"b1c3"],"r1bqkb1r/pppnpppp/3p1n2/8/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[4,"g1f3"],"rnbqkbnr/pppp1ppp/4p3/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[4,"g1f3"],"rnbqk2r/p1pp1ppp/1p2pn2/8/1bPP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq -":[4,"e2e3"],"r1bqkb1r/pp3ppp/2n1p3/2pn4/3P4/2NBPN2/PP3PPP/R1BQK2R b KQkq -":[4,"f8e7"],"r2q1rk1/1bp1bppp/p1np1n2/1p2p3/4P3/1BP2N1P/PP1P1PP1/RNBQR1K1 w - -":[6,"d2d4"],"rnbqkbnr/pp3ppp/2p1p3/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[4,"g8f6"],"r1bqkb1r/pp2pp1p/3p1np1/8/2PQP3/2N5/PP2BPPP/R1B1K2R b KQkq -":[4,"f8g7"],"rnbq1rk1/ppp1bpp1/4p2p/3p4/2PPn2B/2N1PN2/PP3PPP/R2QKB1R w KQ -":[4,"h4e7"],"rnb2rk1/ppp1qpp1/4p2p/3p4/2PPn3/2N1PN2/PP3PPP/R2QKB1R w KQ -":[4,"d1c2"],"rnbqkbnr/pp2pppp/2p5/3p4/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[6,"d5e4"],"rn1qkbnr/pp2pppp/2p5/5b2/3P4/6N1/PPP2PPP/R1BQKBNR b KQkq -":[6,"f5g6"],"rn1qkbnr/pp2pppp/2p3b1/8/3P3P/6N1/PPP2PP1/R1BQKBNR b KQkq -":[4,"h7h6"],"r2qkbnr/pp1npppb/2p4p/7P/3P4/3B1NN1/PPP2PP1/R1BQK2R b KQkq -":[5,"h7d3"],"r2qkbnr/pp1nppp1/2p4p/7P/3P4/3Q1NN1/PPP2PP1/R1B1K2R b KQkq -":[5,"g8f6"],"rnb1kb1r/1pq2ppp/p2ppn2/8/3NPP2/2N5/PPP1B1PP/R1BQ1RK1 b kq -":[5,"b8d7"],"rnbqkb1r/pp2pppp/5n2/2pp4/2P5/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[7,"c4d5"],"rnbqkb1r/pp2pppp/8/2pn4/8/2N2N2/PP1PPPPP/R1BQKB1R w KQkq -":[7,"d2d4"],"rnbqkbnr/ppp1pppp/3p4/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[8,"g8f6"],"rnbqkb1r/ppp1pppp/3p1n2/8/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[6,"g7g6"],"r1bqkb1r/pp3ppp/2n1p3/2pn4/3P4/2N1PN2/PP3PPP/R1BQKB1R w KQkq -":[4,"f1c4"],"rnbqkb1r/1p3ppp/p2p1n2/4p3/4P3/1NN5/PPP1BPPP/R1BQK2R b KQkq -":[5,"f8e7"],"rnbqk2r/1p2bppp/p2p1n2/4p3/4P3/1NN5/PPP1BPPP/R1BQ1RK1 b kq -":[4,"c8e6"],"rnbqkb1r/ppp2ppp/4pn2/6B1/3Pp3/2N5/PPP2PPP/R2QKBNR w KQkq -":[4,"c3e4"],"r1bqkb1r/pppn1ppp/4pn2/6B1/3PN3/8/PPP2PPP/R2QKBNR w KQkq -":[4,"e4f6"],"r1bqkb1r/ppp2ppp/4pn2/6B1/3P4/8/PPP2PPP/R2QKBNR w KQkq -":[4,"g1f3"],"rnbqkb1r/1p2pppp/p2p1n2/8/2BNP3/2N5/PPP2PPP/R1BQK2R b KQkq -":[10,"e7e6"],"rnbqkb1r/pp3ppp/3ppn2/8/3NP1P1/2N5/PPP2P1P/R1BQKB1R b KQkq -":[4,"a7a6"],"rnbqkb1r/pppppp1p/5np1/8/2PP4/6P1/PP2PP1P/RNBQKBNR b KQkq -":[6,"f8g7"],"rnbqk2r/ppppppbp/5np1/8/2PP4/6P1/PP2PPBP/RNBQK1NR b KQkq -":[6,"e8g8"],"rnbq1rk1/pppp1ppp/4pn2/8/1bPP4/2N1P3/PP2NPPP/R1BQKB1R b KQ -":[4,"d7d5"],"rnbq1rk1/ppp2ppp/4pn2/3p4/1bPP4/P1N1P3/1P2NPPP/R1BQKB1R b KQ -":[4,"b4e7"],"rnbqkb1r/1p3ppp/p2ppn2/8/3NP3/1BN5/PPP2PPP/R1BQK2R b KQkq -":[8,"b7b5"],"rnbqkb1r/1p3ppp/p2ppn2/8/3NP3/2N5/PPP1BPPP/R1BQ1RK1 b kq -":[4,"d8c7"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/3P1N2/PPP2PPP/RNBQKB1R b KQkq -":[5,"b8c6"],"r1bq1rk1/pppnbppp/4pn2/3p2B1/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ -":[4,"a1c1"],"rnbqkbnr/pppp1ppp/4p3/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[8,"d7d5"],"rnbqkbnr/ppp2ppp/4p3/3p4/3PP3/8/PPPN1PPP/R1BQKBNR b KQkq -":[5,"g8f6"],"r2qrbk1/2pb1pp1/p1np1n1p/1p2p3/3PP3/1BP2N1P/PP3PP1/R1BQRNK1 w - -":[5,"f1g3"],"r2qrbk1/2pb1pp1/p2p1n1p/np2p3/3PP3/1BP2NNP/PP3PP1/R1BQR1K1 w - -":[4,"b3c2"],"rnbqk2r/pppp1ppp/4pn2/8/1bP5/2N2N2/PPQPPPPP/R1B1KB1R b KQkq -":[4,"e8g8"],"rnbqkb1r/pppp1ppp/4pn2/8/2PP4/6P1/PP2PP1P/RNBQKBNR b KQkq -":[9,"c7c5"],"rnbqkb1r/ppp1pppp/3p4/3nP3/3P4/8/PPP2PPP/RNBQKBNR w KQkq -":[10,"g1f3"],"rnbqkbnr/pp1ppppp/8/2pP4/8/8/PPP1PPPP/RNBQKBNR b KQkq -":[5,"d7d6"],"rnbqkb1r/pp1ppppp/5n2/2p5/2PP4/8/PP2PPPP/RNBQKBNR w KQkq -":[4,"d4d5"],"rnbqkb1r/ppp1pppp/5n2/3P4/8/8/PPPP1PPP/RNBQKBNR w KQkq -":[4,"d2d4"],"r1bqkb1r/pp1p1ppp/2n1pn2/2p5/2P5/2N1PN2/PP1P1PPP/R1BQKB1R w KQkq -":[8,"d2d4"],"r1bqkbnr/pp1p1ppp/2n1p3/1N6/4P3/8/PPP2PPP/RNBQKB1R b KQkq -":[6,"d7d6"],"r1bqkbnr/pp3ppp/2npp3/1N6/2P1P3/8/PP3PPP/RNBQKB1R b KQkq -":[4,"g8f6"],"rn1qkbnr/pp1bpppp/3p4/1Bp5/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq -":[4,"b5d7"],"rnbqkbnr/pppppp1p/6p1/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[9,"f8g7"],"r2qr1k1/1bp1bppp/p1np1n2/1p2p3/3PP3/1BP2N1P/PP3PP1/RNBQR1K1 w - -":[5,"a2a4"],"r1bqk2r/pp2bppp/2n1p3/2pn4/3P4/2NBPN2/PP3PPP/R1BQ1RK1 b kq -":[4,"e8g8"],"r1bqkbnr/pp1ppppp/2n5/2p5/2P5/2N2N2/PP1PPPPP/R1BQKB1R b KQkq -":[5,"g8f6"],"rnbq1rk1/ppp2pbp/3p1np1/3Pp3/2P1P3/2N2N2/PP2BPPP/R1BQK2R b KQ -":[4,"f6h5"],"r1bq1rk1/ppp1ppbp/2np1np1/8/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b - -":[6,"a7a6"],"rnbqkbnr/pppp1ppp/4p3/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[4,"c7c5"],"rnbqkb1r/pp3ppp/4p3/2pn4/3PP3/2N2N2/PP3PPP/R1BQKB1R b KQkq -":[5,"d5c3"],"rnbqkb1r/pp3ppp/4p3/2p5/3PP3/2P2N2/P4PPP/R1BQKB1R b KQkq -":[6,"c5d4"],"rnbqkb1r/pp3ppp/4p3/8/3PP3/5N2/P4PPP/R1BQKB1R b KQkq -":[6,"f8b4"],"rnbqkb1r/ppp1pppp/5n2/3p4/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[5,"c4d5"],"rnbqkb1r/ppp1pppp/8/3n4/8/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[5,"g1f3"],"rnbqkbnr/ppppp1pp/8/5p2/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[5,"e2e4"],"rnbqk2r/pp3ppp/4p3/8/1b1PP3/5N2/P2B1PPP/R2QKB1R b KQkq -":[5,"b4d2"],"rnbqk2r/pp3ppp/4p3/8/3PP3/5N2/P2Q1PPP/R3KB1R b KQkq -":[5,"e8g8"],"rnbq1rk1/pp3ppp/4p3/8/2BPP3/5N2/P2Q1PPP/R3K2R b KQ -":[5,"b8d7"],"rnbq1rk1/p1p2ppp/1p2pn2/3p4/1bPP4/2NBPN2/PP3PPP/R1BQ1RK1 b - -":[4,"c8b7"],"r2qkb1r/1p1b1ppp/p1nppn2/6B1/3NPP2/2N5/PPPQ2PP/2KR1B1R b kq -":[4,"f8e7"],"rnbqkb1r/pp1p1ppp/4pn2/2pP4/2P5/6P1/PP2PP1P/RNBQKBNR b KQkq -":[4,"e6d5"],"rnbqkb1r/pp1p1ppp/5n2/2pP4/8/6P1/PP2PP1P/RNBQKBNR b KQkq -":[4,"d7d6"],"r1bq1rk1/2p1bppp/pnnp4/1p2p3/3PP3/1BP2N1P/PP3PP1/RNBQR1K1 w - -":[4,"c1e3"],"r2qkb1r/2p2ppp/p1n1b3/1p1pP3/4n3/1BP2N2/PP3PPP/RNBQ1RK1 b kq -":[4,"f8c5"],"r1bqkb1r/pp3ppp/2n2n2/2pp4/3P4/2N1PN2/PP3PPP/R1BQKB1R w KQkq -":[4,"f1e2"],"rnbqkb1r/pp2pp1p/5np1/3p4/2PP4/2N5/PP3PPP/R1BQKBNR w KQkq -":[5,"d1b3"],"rnbqk2r/pp2ppbp/5np1/3p4/2PP4/1QN5/PP3PPP/R1B1KBNR w KQkq -":[4,"c4d5"],"rnbq1rk1/pp2ppbp/5np1/3P4/3P4/1QN5/PP3PPP/R1B1KBNR w KQ -":[4,"g1f3"],"rnbqk1nr/ppppppbp/6p1/8/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[4,"d7d6"],"rnbqk2r/ppp2ppp/4pn2/3P4/1b1P4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[5,"e6d5"],"rnbqk2r/ppp2ppp/5n2/3p2B1/1b1P4/2N2N2/PP2PPPP/R2QKB1R b KQkq -":[4,"h7h6"],"r1b1kb1r/1pqp1ppp/p1n1pn2/8/3NP3/2N3P1/PPP2PBP/R1BQ1RK1 b kq -":[4,"f8e7"],"rn1qk2r/pbpp1ppp/1p2pn2/6B1/1bPP4/2N2N2/PP2PPPP/R2QKB1R w KQkq -":[4,"e2e3"],"rn1qk2r/pbpp1pp1/1p2pn1p/6B1/1bPP4/2N1PN2/PP3PPP/R2QKB1R w KQkq -":[4,"g5h4"],"r1bqkb1r/pp1npppp/2p2n2/6N1/2BP4/8/PPP2PPP/R1BQK1NR b KQkq -":[4,"e7e6"],"r1bqkb1r/pp1n1ppp/2p1pn2/6N1/2BP4/8/PPP1QPPP/R1B1K1NR b KQkq -":[4,"d7b6"],"rnbq1rk1/1p2bppp/p2ppn2/8/3NPP2/2N5/PPP1B1PP/R1BQ1RK1 w - -":[4,"g1h1"],"rnb1k2r/pp3pp1/4pq1p/2pP4/1b1P4/2N1PN2/PP3PPP/R2QKB1R b KQkq -":[4,"e6d5"],"rnbqkb1r/ppp1pp1p/5np1/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[4,"g1f3"],"rnbqk2r/ppp1ppbp/5np1/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq -":[4,"c4d5"],"r1bqk2r/1pp1bppp/p1np1n2/4p3/B3P3/5N2/PPPP1PPP/RNBQR1K1 w kq -":[4,"a4c6"],"r1bqkb1r/1p3ppp/p1n1pn2/2p5/P1BP4/4PN2/1P3PPP/RNBQ1RK1 w kq -":[4,"b1c3"]},"caruana":{"rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq -":[277,"e7e6"],"rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -":[375,"e7e6"],"rnbqkbnr/pppppp1p/6p1/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[40,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[34,"d7d6"],"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -":[915,"e2e4"],"rnbqkb1r/pppppppp/5n2/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[142,"g1f3"],"rnbqkbnr/pppp1ppp/4p3/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[105,"d7d5"],"rnbqkbnr/ppp2ppp/4p3/3pP3/3P4/8/PPP2PPP/RNBQKBNR b KQkq -":[7,"g8e7"],"r1bqkbnr/pp3ppp/2n1p3/2ppP3/3P4/2P2N2/PP3PPP/RNBQKB1R b KQkq -":[4,"c8d7"],"rnbqkb1r/pppp1ppp/4pn2/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[52,"g2g3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/3P4/5NP1/PPP1PP1P/RNBQKB1R w KQkq -":[27,"f1g2"],"rnbqk1nr/pp1pppbp/6p1/2P5/4P3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[5,"g7c3"],"rnbqk1nr/pp1ppp1p/6p1/2P5/4P3/2P5/P1P2PPP/R1BQKBNR b KQkq -":[5,"d8a5"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/2P5/PP1P1PPP/RNBQKBNR b KQkq -":[5,"e7e6"],"rnbqkbnr/pp1p1ppp/4p3/2p5/3PP3/2P5/PP3PPP/RNBQKBNR b KQkq -":[4,"c5d4"],"rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[54,"b1c3"],"r1bqkbnr/pppp1ppp/2n5/4p3/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[19,"g1f3"],"r1bqkb1r/pppp1ppp/2n2n2/4p3/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[32,"f1b5"],"r1bqkb1r/pppp1ppp/2n5/4p3/2B1n3/2N2N2/PPPP1PPP/R1BQK2R w KQkq -":[6,"e1g1"],"rnbqkbnr/pppppp1p/6p1/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[34,"b1c3"],"rnbqk1nr/ppppppbp/6p1/8/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[30,"g1f3"],"rnbqk1nr/ppp1ppbp/3p2p1/8/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[7,"d2d4"],"rnbqkbnr/pppp1ppp/4p3/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[47,"b1c3"],"rnbqkbnr/ppp2ppp/4p3/3p4/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[40,"g1f3"],"rnbqkbnr/pp1ppppp/2p5/8/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[10,"g2g3"],"rnbqkbnr/pp2pppp/2p5/3p4/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[6,"d2d4"],"rnbqkb1r/pp2pppp/2p2n2/3p4/2PP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[14,"b1c3"],"rnbqkbnr/pppppp1p/6p1/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[21,"g1f3"],"rnbqkb1r/pppppp1p/5np1/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[49,"g2g3"],"rnbqkbnr/ppp1pppp/8/3p4/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[24,"g8f6"],"rnbqkbnr/pppp1ppp/4p3/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[32,"g1f3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2PP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[8,"b1c3"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq -":[7,"b8c6"],"rnbqkbnr/pp1ppppp/8/2p5/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[22,"g1f3"],"rnbqkbnr/ppp1pppp/8/3p4/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[46,"g1f3"],"rnbqkbnr/ppp2ppp/4p3/3p4/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[24,"g2g3"],"rnbqk2r/ppp1bppp/4pn2/3p4/3P4/5NP1/PPP1PPBP/RNBQK2R w KQkq -":[18,"e1g1"],"rnbq1rk1/ppp1bppp/4pn2/3p4/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w - -":[15,"c2c4"],"rnbq1rk1/ppp1bppp/4pn2/8/2pP4/5NP1/PP2PPBP/RNBQ1RK1 w - -":[6,"d1c2"],"rnbq1rk1/1pp1bppp/p3pn2/8/2pP4/5NP1/PPQ1PPBP/RNB2RK1 w - -":[5,"c2c4"],"rnbq1rk1/2p1bppp/p3pn2/1p6/2QP4/5NP1/PP2PPBP/RNB2RK1 w - -":[5,"c4c2"],"rn1q1rk1/1bp1bppp/p3pn2/1p6/3P4/5NP1/PPQ1PPBP/RNB2RK1 w - -":[5,"c1d2"],"rnbqkbnr/pppppppp/8/8/8/5N2/PPPPPPPP/RNBQKB1R b KQkq -":[141,"e7e6"],"rnbqkbnr/pppp1ppp/4p3/8/2P5/5N2/PP1PPPPP/RNBQKB1R b KQkq -":[15,"d7d5"],"rnbqkbnr/ppp2ppp/4p3/3p4/2P5/5NP1/PP1PPP1P/RNBQKB1R b KQkq -":[6,"g8f6"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2P5/5NP1/PP1PPPBP/RNBQK2R b KQkq -":[6,"d5c4"],"rnbqkbnr/ppp1pppp/3p4/8/8/3P4/PPP1PPPP/RNBQKBNR w KQkq -":[11,"b1d2"],"rnbqkbnr/ppp1pppp/3p4/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[13,"g1f3"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PPP3/2N5/PP3PPP/R1BQKBNR w KQkq -":[6,"g1f3"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PPP3/2N2N2/PP3PPP/R1BQKB1R w KQ -":[14,"f1e2"],"rnbqkbnr/pp1ppppp/8/8/3p4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[15,"f3d4"],"r1bqkbnr/pppppppp/2n5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[6,"b1c3"],"rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[20,"b8c6"],"r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq -":[6,"g8f6"],"rnbqkb1r/pppppppp/5n2/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[20,"e7e6"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3PP3/2N2N2/PPP2PPP/R1BQKB1R b KQkq -":[21,"a7a6"],"rnbqk1nr/1pp1ppbp/p2p2p1/8/3PP3/2N1BN2/PPP2PPP/R2QKB1R b KQkq -":[8,"b7b5"],"rnbqk1nr/2p1ppbp/p2p2p1/1p6/P2PP3/2N1BN2/1PP2PPP/R2QKB1R b KQkq -":[5,"b5b4"],"rnbqk1nr/2p1ppbp/p2p2p1/8/Pp1PP3/4BN2/1PP1NPPP/R2QKB1R b KQkq -":[5,"c8b7"],"rn1qk1nr/1bp1ppbp/p2p2p1/8/Pp1PP3/4BNN1/1PP2PPP/R2QKB1R b KQkq -":[4,"b8d7"],"rnbqkb1r/pppp1ppp/5n2/4p3/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[28,"g1f3"],"rnbqkbnr/pppp1ppp/4p3/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[31,"g8f6"],"rnbqkb1r/ppppnppp/4p3/8/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[7,"b7b6"],"rnbqkb1r/pppppppp/5n2/8/8/3P4/PPP1PPPP/RNBQKBNR w KQkq -":[10,"b1d2"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[118,"b1c3"],"rnbqkb1r/pppp1ppp/4pn2/8/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[21,"c7c5"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2PP4/5NP1/PP2PP1P/RNBQKB1R b KQkq -":[9,"c7c6"],"r1bqkbnr/pp1ppppp/2n5/8/3N4/8/PPP1PPPP/RNBQKB1R w KQkq -":[7,"c2c4"],"rnbqkb1r/pppppppp/5n2/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[17,"b1c3"],"rnbqkb1r/pppppppp/8/3nP3/8/8/PPPP1PPP/RNBQKBNR w KQkq -":[6,"d2d4"],"rnbqkbnr/pppppp1p/6p1/8/3P4/2P5/PP2PPPP/RNBQKBNR b KQkq -":[7,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/3P4/2P2N2/PP2PPPP/RNBQKB1R b KQkq -":[6,"d7d5"],"rnbqkbnr/pppppp1p/6p1/8/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq -":[10,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/4P3/2N3P1/PPPP1P1P/R1BQKBNR b KQkq -":[4,"d7d6"],"rnbqkb1r/ppp2ppp/4pn2/3p4/3PP3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[4,"e4e5"],"rnbqkb1r/pppppppp/5n2/4P3/8/8/PPPP1PPP/RNBQKBNR b KQkq -":[5,"f6d5"],"rnbqkbnr/p1pppppp/1p6/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[5,"g1f3"],"rnbqkbnr/pppppppp/8/8/8/6P1/PPPPPP1P/RNBQKBNR b KQkq -":[26,"d7d5"],"rnbqkbnr/ppp1pppp/8/3p4/8/6P1/PPPPPPBP/RNBQK1NR b KQkq -":[11,"c7c6"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[23,"g1f3"],"rnbqkb1r/ppp1pppp/5n2/3p4/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[32,"g2g3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/3P4/4PN2/PPP2PPP/RNBQKB1R w KQkq -":[8,"f1e2"],"rnbqkbnr/ppp1pppp/3p4/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[24,"g8f6"],"rnbqkb1r/ppp1pppp/3p1n2/8/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[17,"e7e5"],"rnbqkbnr/pppppp1p/6p1/8/2P1P3/8/PP1P1PPP/RNBQKBNR b KQkq -":[4,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/2P1P3/2N5/PP1P1PPP/R1BQKBNR b KQkq -":[4,"c7c5"],"r1bqk2r/pp2ppbp/2np1np1/2p5/2P1P3/2NP2P1/PP2NPBP/R1BQK2R b KQkq -":[4,"e8g8"],"rnbqkbnr/pppppppp/8/8/8/P7/1PPPPPPP/RNBQKBNR b KQkq -":[11,"d7d5"],"rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[17,"b1c3"],"rnbqkbnr/ppp1pppp/8/8/4p3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[12,"c3e4"],"r1bqkbnr/pppnpppp/8/8/4N3/8/PPPP1PPP/R1BQKBNR w KQkq -":[4,"g1f3"],"rnbqkbnr/pppppp1p/6p1/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[22,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/3P4/4PN2/PPP2PPP/RNBQKB1R b KQkq -":[4,"g8f6"],"rnbqkbnr/ppp2ppp/4p3/3p4/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[37,"g8f6"],"rnbqkb1r/ppp2ppp/4pn2/3pP3/3P4/2N5/PPP2PPP/R1BQKBNR b KQkq -":[15,"f6e4"],"rnbqkb1r/pppn1ppp/4p3/3pP3/3P1P2/2N5/PPP3PP/R1BQKBNR b KQkq -":[6,"c7c5"],"rnbqkbnr/pp1ppppp/8/2p5/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[4,"c5d4"],"rnbqkb1r/pppppppp/5n2/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[20,"e7e6"],"rnbq1rk1/pp2ppbp/2pp1np1/8/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b - -":[9,"c8f5"],"rn1q1rk1/pp2ppbp/2pp1np1/5b2/2PP4/2N3P1/PP2PPBP/R1BQNRK1 b - -":[4,"e7e5"],"rn1q1rk1/pp3pbp/2pp1np1/3Ppb2/2P5/2N3P1/PP2PPBP/R1BQNRK1 b - -":[4,"c6d5"],"r1bqkb1r/pp1ppppp/2n2n2/8/2PN4/8/PP2PPPP/RNBQKB1R w KQkq -":[4,"b1c3"],"r1bqkb1r/pp1p1ppp/2n1pn2/8/2PN4/2N5/PP2PPPP/R1BQKB1R w KQkq -":[6,"g2g3"],"r1bqk2r/pp1p1ppp/2n1pn2/8/1bPN4/2N3P1/PP2PP1P/R1BQKB1R w KQkq -":[4,"f1g2"],"rnbqk2r/ppppnpbp/4p1p1/8/3PP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[5,"f1e2"],"rnbqkb1r/pppppppp/5n2/8/3P4/4P3/PPP2PPP/RNBQKBNR b KQkq -":[5,"e7e6"],"rnbqk1nr/pppp1pbp/4p1p1/8/4PP2/2N5/PPPP2PP/R1BQKBNR w KQkq -":[4,"g1f3"],"rnbqk2r/ppppnpbp/4p1p1/8/4PP2/2N2N2/PPPP2PP/R1BQKB1R w KQkq -":[4,"d2d4"],"rnbq1rk1/ppppnpbp/4p1p1/8/3PPP2/2N2N2/PPP3PP/R1BQKB1R w KQ -":[4,"c1e3"],"rnbq1rk1/ppp1npbp/4p1p1/3p4/3PPP2/2N1BN2/PPP3PP/R2QKB1R w KQ -":[4,"e4e5"],"rnbq1rk1/pp2npbp/4p1p1/2ppP3/3P1P2/2N1BN2/PPP3PP/R2QKB1R w KQ -":[4,"d4c5"],"rnbqkbnr/p1pppppp/1p6/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[7,"c8b7"],"rnbqkbnr/ppp1pppp/8/3p4/8/5NP1/PPPPPP1P/RNBQKB1R b KQkq -":[10,"c7c6"],"rnbqkbnr/pp2pppp/2p5/3p4/8/5NP1/PPPPPPBP/RNBQK2R b KQkq -":[9,"g8f6"],"rnbqkb1r/pp2pppp/2p2n2/3p4/8/5NP1/PPPPPPBP/RNBQ1RK1 b kq -":[5,"g7g6"],"rnbqkb1r/pp3ppp/4pn2/2pp4/3P4/5NP1/PPP1PPBP/RNBQK2R w KQkq -":[4,"e1g1"],"r1bqkb1r/pp3ppp/2n1pn2/2pp4/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w kq -":[6,"d4c5"],"rnbqkb1r/pppppppp/5n2/8/3P4/2N5/PPP1PPPP/R1BQKBNR b KQkq -":[10,"d7d5"],"rnbqkbnr/pppp1ppp/4p3/8/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq -":[19,"d7d5"],"rnbqk2r/ppppppbp/5np1/8/3P4/5NP1/PPP1PP1P/RNBQKB1R w KQkq -":[24,"f1g2"],"rnbq1rk1/ppppppbp/5np1/8/3P4/5NP1/PPP1PPBP/RNBQK2R w KQ -":[23,"e1g1"],"rnbq1rk1/ppp1ppbp/3p1np1/8/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w - -":[20,"c2c4"],"rnbqkb1r/pppp1ppp/4pn2/8/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[22,"d7d5"],"rnbqkb1r/ppp2ppp/4pn2/3P4/3P4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[7,"f6d5"],"rnbqkb1r/pp3ppp/4p3/2p5/3PP3/2P2N2/P4PPP/R1BQKB1R b KQkq -":[4,"f8e7"],"rnbqk1nr/ppppppbp/6p1/8/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[18,"d7d6"],"rnbqk2r/ppp1ppbp/3p1np1/8/3PP3/2N1BN2/PPP2PPP/R2QKB1R b KQkq -":[5,"e8g8"],"rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[38,"b1c3"],"rnbqkbnr/pp2pppp/2p5/3p4/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[35,"g1f3"],"rnbqkb1r/ppp1pppp/5n2/3p4/3P1B2/2N5/PPP1PPPP/R2QKBNR b KQkq -":[6,"a7a6"],"rnbqk1nr/ppppppbp/6p1/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[21,"g2g3"],"rnbqk2r/ppppp1bp/5np1/5p2/3P4/5NP1/PPP1PPBP/RNBQK2R w KQkq -":[5,"e1g1"],"rnbq1rk1/ppppp1bp/5np1/5p2/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w - -":[5,"b2b3"],"rnbqkbnr/pppp1ppp/4p3/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[32,"g8f6"],"rnbqkb1r/pppp1ppp/4pn2/8/3P4/5NP1/PPP1PP1P/RNBQKB1R b KQkq -":[6,"c7c5"],"rnbqkb1r/pppppppp/5n2/8/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[8,"b1c3"],"rnbqkbnr/ppp1pppp/8/3p4/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[16,"g2g3"],"rnbqkbnr/ppp2ppp/4p3/8/4p3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[6,"c3e4"],"rnbqkbnr/ppp1pppp/3p4/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[12,"b1c3"],"rnbqkb1r/ppp1pppp/3p1n2/8/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[5,"g1f3"],"rnbqk1nr/ppppppbp/6p1/8/3P1B2/5N2/PPP1PPPP/RN1QKB1R b KQkq -":[5,"g8f6"],"rnbqk2r/ppppppbp/5np1/8/3P1B2/4PN2/PPP2PPP/RN1QKB1R b KQkq -":[5,"d7d6"],"rnbqk2r/ppppppbp/5np1/8/3P1B2/5N2/PPP1PPPP/RN1QKB1R w KQkq -":[8,"e2e3"],"rnbq1rk1/ppppppbp/5np1/8/3P1B2/4PN2/PPP2PPP/RN1QKB1R w KQ -":[6,"b1d2"],"rnbqkbnr/pppp1ppp/4p3/8/8/3P4/PPP1PPPP/RNBQKBNR w KQkq -":[8,"b1d2"],"rnbqkbnr/ppp2ppp/4p3/3p4/8/3P4/PPPNPPPP/R1BQKBNR w KQkq -":[9,"g2g3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/8/3P2P1/PPPNPP1P/R1BQKBNR w KQkq -":[6,"f1g2"],"rnbq1rk1/ppp1bppp/4pn2/3p4/8/3P1NP1/PPPNPPBP/R1BQK2R w KQ -":[4,"e1g1"],"rnbqkb1r/ppppnppp/4p3/8/2PP4/2N5/PP2PPPP/R1BQKBNR b KQkq -":[4,"b7b6"],"rnbqkbnr/pppp1ppp/4p3/8/8/1P3N2/P1PPPPPP/RNBQKB1R b KQkq -":[7,"d7d5"],"r1bqkbnr/pp1ppppp/2n5/2p5/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[39,"g1f3"],"r1bqkbnr/pp1ppp1p/2n3p1/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[17,"d2d4"],"r1bqk1nr/pp1pppbp/2n3p1/1Bp5/4P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq -":[4,"b5c6"],"rnbqkbnr/pppppppp/8/8/8/1P6/P1PPPPPP/RNBQKBNR b KQkq -":[26,"e7e6"],"rnbqkbnr/pppp1ppp/4p3/8/8/1P6/PBPPPPPP/RN1QKBNR b KQkq -":[11,"g8f6"],"rnbqkb1r/pppppp1p/5np1/8/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[4,"b1c3"],"rnbqkbnr/pp2pppp/2p5/8/4p3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[22,"c3e4"],"rnbqkb1r/pp2pppp/2p2n2/8/4N3/5N2/PPPP1PPP/R1BQKB1R w KQkq -":[21,"d1e2"],"rnbqkb1r/pp3ppp/2p2p2/8/8/5N2/PPPP1PPP/R1BQKB1R w KQkq -":[7,"f1e2"],"rnbqkbnr/pppppp1p/6p1/8/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[10,"f8g7"],"rnbqkbnr/pp1ppppp/2p5/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[21,"g1f3"],"rnbqkbnr/pp2pppp/2p5/3p4/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[23,"g2g3"],"rnbqk2r/pp4pp/2pbpn2/3p1p2/2PP4/5NP1/PP2PPBP/RNBQ1RK1 w kq -":[4,"b1c3"],"rnbq1rk1/pp4pp/2pbpn2/3p1p2/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 w - -":[4,"c1f4"],"rnbqkb1r/ppp2ppp/4pn2/3P4/3P4/2N5/PPP2PPP/R1BQKBNR b KQkq -":[5,"e6d5"],"rnbqkb1r/ppp2ppp/4pn2/3p4/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[21,"e4e5"],"rnbqkb1r/pppn1ppp/4p3/3pP3/8/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[18,"d2d4"],"rnbqkb1r/pp1n1ppp/4p3/2ppP3/3P4/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[16,"d4c5"],"r1bqkb1r/pp1n1ppp/2n1p3/2PpP3/8/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[13,"c1f4"],"r1bqk2r/pp1n1ppp/2n1p3/2bpP3/5B2/2N2N2/PPP2PPP/R2QKB1R w KQkq -":[11,"f1d3"],"r1bqk2r/pp1n2pp/2n1pp2/2bpP3/5B2/2NB1N2/PPP2PPP/R2QK2R w KQkq -":[8,"e5f6"],"r1b1k2r/pp1n2pp/2n1pq2/2bp4/5B2/2NB1N2/PPP2PPP/R2QK2R w KQkq -":[5,"f4g5"],"r1bqkbnr/pp1p1ppp/2n1p3/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[11,"d2d4"],"r1bqkbnr/pp1p1ppp/2n1p3/8/3pP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[8,"f3d4"],"r1b1kbnr/ppqp1ppp/2n1p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[4,"d4c6"],"rnbqkbnr/pp1ppppp/8/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[21,"e7e6"],"rnbqk2r/ppppppbp/5np1/8/3P4/4PN2/PPP2PPP/RNBQKB1R w KQkq -":[6,"f1e2"],"rnbq1rk1/ppppppbp/5np1/8/3P4/4PN2/PPP1BPPP/RNBQK2R w KQ -":[5,"e1g1"],"rnbq1rk1/p1ppppbp/1p3np1/8/3P4/4PN2/PPP1BPPP/RNBQ1RK1 w - -":[4,"c2c4"],"rnbqkbnr/ppp1pppp/3p4/8/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq -":[8,"g8f6"],"rnbqkb1r/pp3ppp/2p1pn2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq -":[4,"c1g5"],"rnbqkbnr/pp2pppp/2p5/3p4/8/1P3N2/PBPPPPPP/RN1QKB1R b KQkq -":[5,"g8f6"],"rnbqkbnr/ppp1pp1p/3p2p1/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[6,"c1f4"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3P4/5NP1/PPP1PP1P/RNBQKB1R w KQkq -":[6,"f1g2"],"rnbqk2r/ppp1ppbp/3p1np1/8/3P4/5NP1/PPP1PPBP/RNBQK2R w KQkq -":[6,"e1g1"],"rnbqkbnr/ppp1pppp/3p4/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[4,"e7e5"],"rnbqkbnr/ppp1pppp/8/3p4/3P1B2/8/PPP1PPPP/RN1QKBNR b KQkq -":[4,"c8f5"],"rnbqkb1r/pppppppp/5n2/8/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[22,"g2g3"],"rnbqkb1r/ppp1pppp/5n2/3p4/8/5NP1/PPPPPP1P/RNBQKB1R w KQkq -":[4,"f1g2"],"rnbqkb1r/pp2pppp/2p2n2/3p4/8/5NP1/PPPPPPBP/RNBQK2R w KQkq -":[9,"e1g1"],"rnbqkbnr/pppppp1p/6p1/8/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[11,"f8g7"],"rnbqkb1r/p1ppnppp/1p2p3/8/3PP3/3B1N2/PPP2PPP/RNBQK2R b KQkq -":[4,"d7d6"],"rnbqkb1r/ppp2ppp/4pn2/3p2B1/3PP3/2N5/PPP2PPP/R2QKBNR b KQkq -":[9,"f8e7"],"rnbqkb1r/pppp1ppp/4pn2/8/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[8,"d7d5"],"rnbqkbnr/pp1p1ppp/4p3/2p5/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[6,"c5d4"],"rnbqkbnr/pp1p1ppp/4p3/8/3NP3/8/PPP2PPP/RNBQKB1R b KQkq -":[6,"b8c6"],"r1bqkbnr/pp1p1ppp/2n1p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R b KQkq -":[4,"a7a6"],"rnbqkbnr/pp2pppp/3p4/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[11,"d2d4"],"rnbqkbnr/pp2pppp/3p4/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq -":[6,"f3d4"],"rnbqkb1r/pp2pppp/3p1n2/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq -":[4,"b1c3"],"rnbqkb1r/1p2pppp/p2p1n2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[5,"g2g3"],"rnbqk1nr/pp1pppbp/6p1/2p5/3PP3/2P2N2/PP3PPP/RNBQKB1R b KQkq -":[5,"d7d5"],"rnbqkbnr/ppp1pppp/8/3p4/3P4/2P5/PP2PPPP/RNBQKBNR b KQkq -":[5,"g8f6"],"rnbqk1nr/ppppppbp/6p1/8/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[7,"d7d6"],"rnbqkb1r/pp1ppppp/5n2/2p5/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[8,"d4c5"],"rnbqkb1r/ppp2ppp/4p3/3pP3/3PN3/8/PPP2PPP/R1BQKBNR b KQkq -":[6,"d5e4"],"rnbqkbnr/pp1ppppp/8/2p5/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[6,"b2b3"],"r1bqkbnr/pp1ppppp/2n5/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[7,"f1b5"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3P1B2/5N2/PPP1PPPP/RN1QKB1R w KQkq -":[5,"b1c3"],"rnbqkbnr/pp2pppp/3p4/2p5/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[17,"g1f3"],"r1bqkbnr/pp2pppp/2np4/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[7,"d2d4"],"r1bqkbnr/pp2pppp/2np4/8/3pP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[5,"f3d4"],"r1bqkb1r/pp2pppp/2np1n2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[8,"f2f3"],"rnbqkbnr/ppp2ppp/4p3/3p4/8/1P3N2/PBPPPPPP/RN1QKB1R b KQkq -":[6,"g8f6"],"rnbqkbnr/pp1ppppp/8/2p5/8/3P4/PPP1PPPP/RNBQKBNR w KQkq -":[9,"b1d2"],"rnbqkbnr/ppp1pppp/8/3p4/2PP4/8/PP2PPPP/RNBQKBNR b KQkq -":[14,"e7e6"],"rnbqkb1r/ppp1pppp/5n2/3p4/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[6,"c7c6"],"rnbqkb1r/ppp2ppp/4pn2/3p4/8/5NP1/PPPPPPBP/RNBQK2R w KQkq -":[5,"e1g1"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3PP3/2P2N2/PP3PPP/RNBQKB1R b KQkq -":[4,"g8f6"],"r1bqkbnr/pppp1ppp/2n5/4p3/4P3/2N2N2/PPPP1PPP/R1BQKB1R b KQkq -":[6,"g8f6"],"r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq -":[5,"a7a6"],"rnbqk2r/ppp1ppbp/3p1np1/8/3P1B2/4PN1P/PPP2PP1/RN1QKB1R b KQkq -":[4,"e8g8"],"rnbqkbnr/pppppp1p/6p1/8/8/3P4/PPP1PPPP/RNBQKBNR w KQkq -":[14,"b1d2"],"rnbqk1nr/ppppppbp/6p1/8/8/3P4/PPPNPPPP/R1BQKBNR w KQkq -":[6,"g2g3"],"rnbqk1nr/pp1pppbp/6p1/2p5/8/3P2P1/PPPNPP1P/R1BQKBNR w KQkq -":[5,"f1g2"],"r1bqk1nr/pp1pppbp/2n3p1/2p5/8/3P2P1/PPPNPPBP/R1BQK1NR w KQkq -":[5,"g1f3"],"rnbqkbnr/pp1ppppp/2p5/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq -":[16,"d7d5"],"rnbqkbnr/pp2pppp/2p5/3pP3/3P4/8/PPP2PPP/RNBQKBNR b KQkq -":[6,"c8f5"],"r1bqk2r/pppp1ppp/2n2n2/1Bb1p3/4P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq -":[4,"b5c6"],"r1bqk1nr/pp1pppbp/2n3p1/2p5/4PP2/2N2N2/PPPP2PP/R1BQKB1R w KQkq -":[5,"d2d3"],"r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[6,"f1b5"],"rnbqkbnr/pppp1ppp/4p3/8/3P4/2N5/PPP1PPPP/R1BQKBNR b KQkq -":[8,"g8f6"],"rnbqkb1r/p1ppnppp/1p2p3/8/2PP4/5NP1/PP2PP1P/RNBQKB1R b KQkq -":[4,"c8b7"],"rn1qkb1r/pbppnppp/1p2p3/8/2PP4/5NP1/PP2PPBP/RNBQK2R b KQkq -":[4,"d7d6"],"rnbq1rk1/ppp1ppbp/5np1/3p4/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w - -":[10,"c2c4"],"rnbqkbnr/pppp1ppp/4p3/8/8/5NP1/PPPPPP1P/RNBQKB1R b KQkq -":[9,"g8f6"],"rnbqkbnr/ppp2ppp/4p3/3p4/8/5NP1/PPPPPPBP/RNBQK2R b KQkq -":[6,"g8f6"],"rnbqkbnr/1p2pppp/p2p4/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[4,"d2d4"],"rn1qkbnr/pbpp1ppp/1p2p3/8/3PP3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[4,"f1d3"],"rnbqkbnr/pppppp1p/6p1/8/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[8,"b1c3"],"rnbqk1nr/ppppppbp/6p1/8/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[5,"d2d4"],"rnbqkbnr/pp1ppppp/8/2p5/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[6,"b1c3"],"rnbqkbnr/ppp2ppp/4p3/3p4/2PP4/5N2/PP2PPPP/RNBQKB1R b KQkq -":[13,"g8f6"],"rnbqkb1r/pppp1ppp/4pn2/6B1/3P4/5N2/PPP1PPPP/RN1QKB1R b KQkq -":[5,"d7d5"],"rnbqkbnr/pp1ppp1p/6p1/2p5/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[7,"g1f3"],"rnbqk1nr/pp1pppbp/6p1/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[4,"d2d4"],"r1bqk1nr/pp1pppbp/2n3p1/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[12,"d4e2"],"r1bqk1nr/pp2ppbp/2np2p1/8/3NP3/2N1B3/PPP2PPP/R2QKB1R w KQkq -":[4,"d1d2"],"rnbqk2r/ppp1bppp/4pB2/3p4/3PP3/2N5/PPP2PPP/R2QKBNR b KQkq -":[4,"e7f6"],"rnbqk2r/ppp2ppp/4pb2/3p4/3PP3/2N2N2/PPP2PPP/R2QKB1R b KQkq -":[4,"b7b6"],"rnbqkbnr/ppp1pppp/8/3P4/8/8/PPPP1PPP/RNBQKBNR b KQkq -":[21,"d8d5"],"rnb1kbnr/ppp1pppp/8/3q4/8/2N5/PPPP1PPP/R1BQKBNR b KQkq -":[19,"d5a5"],"rnb1kbnr/ppp1pppp/8/q7/3P4/2N5/PPP2PPP/R1BQKBNR b KQkq -":[5,"g8f6"],"rnbqkbnr/ppp1pppp/8/3p4/8/P1N5/1PPPPPPP/R1BQKBNR b KQkq -":[4,"g8f6"],"rnbqkbnr/pp2pppp/8/2pp4/8/3P4/PPPNPPPP/R1BQKBNR w KQkq -":[4,"g2g3"],"r1bqkb1r/pp2pppp/2n2n2/2pp4/8/3P2P1/PPPNPPBP/R1BQK1NR w KQkq -":[5,"g1f3"],"rnbqkbnr/ppp1pppp/8/3p4/8/3P4/PPP1PPPP/RNBQKBNR w KQkq -":[14,"b1d2"],"r1bq1rk1/pp2bppp/2n1pn2/2pp4/4P3/3P1NP1/PPPN1PBP/R1BQ1RK1 w - -":[4,"e4e5"],"rnbqkbnr/pppp1ppp/8/4p3/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[5,"d2d3"],"rnbqkbnr/pppp1ppp/4p3/8/4P3/3P4/PPP2PPP/RNBQKBNR b KQkq -":[12,"d7d5"],"rnbqkbnr/pppp1ppp/4p3/8/8/6P1/PPPPPPBP/RNBQK1NR b KQkq -":[5,"d7d5"],"rnbqkb1r/pppppppp/5n2/8/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq -":[5,"d7d5"],"rnbqkb1r/ppp1pppp/5n2/3P4/8/2N5/PPPP1PPP/R1BQKBNR b KQkq -":[4,"f6d5"],"rnbqkb1r/pppppp1p/5np1/8/8/5NP1/PPPPPP1P/RNBQKB1R w KQkq -":[9,"f1g2"],"rnbqk2r/ppppppbp/5np1/8/8/5NP1/PPPPPPBP/RNBQK2R w KQkq -":[9,"e1g1"],"rnbqk2r/ppp1ppbp/3p1np1/8/8/5NP1/PPPPPPBP/RNBQ1RK1 w kq -":[5,"d2d4"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3PP3/2N1B3/PPP2PPP/R2QKBNR b KQkq -":[5,"a7a6"],"rnbqkbnr/pppp1ppp/8/4p3/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[5,"g1f3"],"rnbqkbnr/ppp2ppp/4p3/3p4/3PP3/8/PPPN1PPP/R1BQKBNR b KQkq -":[24,"g8f6"],"rnbqkb1r/ppp2ppp/4pn2/3pP3/3P4/8/PPPN1PPP/R1BQKBNR b KQkq -":[17,"f6d7"],"rnbqkb1r/pppn1ppp/4p3/3pP3/3P4/3B4/PPPN1PPP/R1BQK1NR b KQkq -":[6,"c7c5"],"rnbqkb1r/pp1n1ppp/4p3/2ppP3/3P4/2PB4/PP1N1PPP/R1BQK1NR b KQkq -":[6,"b8c6"],"r1bqkb1r/pp1n1ppp/2n1p3/2ppP3/3P4/2PB4/PP1NNPPP/R1BQK2R b KQkq -":[6,"a7a5"],"rnbqkbnr/pppppppp/8/8/8/4P3/PPPP1PPP/RNBQKBNR b KQkq -":[6,"c7c5"],"rnbqkbnr/pp2pppp/8/3p4/3P4/5N2/PPP2PPP/RNBQKB1R b KQkq -":[6,"b8c6"],"rnbqkbnr/pppppp1p/6p1/8/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[17,"g2g3"],"rnbq1rk1/ppppppbp/5np1/8/8/5NP1/PPPPPPBP/RNBQ1RK1 w - -":[7,"d2d4"],"rnbq1rk1/pp1pppbp/5np1/2p5/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w - -":[5,"b2b3"],"rnbqkb1r/p1pp1ppp/1p2pn2/8/3P4/5NP1/PPP1PP1P/RNBQKB1R w KQkq -":[6,"f1g2"],"rn1qkb1r/pbpp1ppp/1p2pn2/8/3P4/5NP1/PPP1PPBP/RNBQK2R w KQkq -":[8,"e1g1"],"rnbqk2r/ppp1ppbp/3p1np1/8/2BPP3/2N2N2/PPP2PPP/R1BQK2R b KQkq -":[4,"e8g8"],"rnbqkb1r/ppp1pppp/5n2/8/3P4/2N2N2/PPP2PPP/R1BQKB1R b KQkq -":[4,"g7g6"],"rnbqkb1r/pp1n1ppp/4p3/2ppP3/3P1P2/2N2N2/PPP3PP/R1BQKB1R b KQkq -":[5,"b8c6"],"rnbqkbnr/ppp1pppp/8/3p4/3P4/2N5/PPP1PPPP/R1BQKBNR b KQkq -":[5,"g8f6"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq -":[4,"d2d4"],"rnbqkbnr/1p1p1ppp/p3p3/2p5/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[7,"d2d4"],"rnbqkbnr/1p1p1ppp/p3p3/8/3pP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[7,"f3d4"],"rnb1kbnr/1pqp1ppp/p3p3/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[6,"c1e3"],"rnbqkb1r/ppppnppp/4p3/8/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[11,"b7b6"],"rnbqkbnr/ppp1pppp/8/3p4/8/2N5/PPPPPPPP/R1BQKBNR w KQkq -":[7,"e2e4"],"rnbqkb1r/ppp1pppp/5n2/8/4N3/8/PPPP1PPP/R1BQKBNR w KQkq -":[8,"e4f6"],"rnbqkb1r/ppp2ppp/5p2/8/8/8/PPPP1PPP/R1BQKBNR w KQkq -":[4,"f1c4"],"rnbqkbnr/ppp2ppp/4p3/3p4/8/5NP1/PPPPPP1P/RNBQKB1R w KQkq -":[4,"f1g2"],"r1bqkb1r/pppn1ppp/3p1n2/4p3/3PP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[4,"g2g4"],"rnbqkb1r/ppp1pppp/5n2/3p4/8/5NP1/PPPPPPBP/RNBQK2R b KQkq -":[8,"c7c5"],"rnbqkb1r/pp1p1ppp/4pn2/2p5/3P4/5NP1/PPP1PP1P/RNBQKB1R w KQkq -":[4,"f1g2"],"r1bqk1nr/pp2ppbp/2np2p1/2p5/4PP2/2NP1N2/PPP3PP/R1BQKB1R w KQkq -":[5,"h2h3"],"rnbqkbnr/pppp1ppp/4p3/8/3P1B2/8/PPP1PPPP/RN1QKBNR b KQkq -":[4,"g8f6"],"rnbqkb1r/ppp2ppp/4pn2/3p4/3P1B2/4PN2/PPP2PPP/RN1QKB1R b KQkq -":[5,"f8d6"],"rnbqk2r/ppp2ppp/3bpn2/3p4/3P1B2/4PN2/PPPN1PPP/R2QKB1R b KQkq -":[4,"d6f4"],"rnbqkbnr/ppp1pppp/8/3p4/2P5/5N2/PP1PPPPP/RNBQKB1R b KQkq -":[5,"d5d4"],"rnbqkbnr/ppp2ppp/4p3/3P4/3P4/8/PPP2PPP/RNBQKBNR b KQkq -":[14,"e6d5"],"rnbqkbnr/ppp2ppp/8/3p4/3P4/5N2/PPP2PPP/RNBQKB1R b KQkq -":[10,"g8f6"],"rnbqkbnr/p1pppppp/1p6/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -":[9,"b1c3"],"rn1qkbnr/pbpp1ppp/1p2p3/8/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq -":[5,"d2d4"],"rn1qk1nr/pbpp1ppp/1p2p3/8/1b1PP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[4,"f1d3"],"rnbqk1nr/ppppppbp/6p1/8/2P5/5N2/PP1PPPPP/RNBQKB1R w KQkq -":[4,"b1c3"],"r1bq1rk1/pppn1pbp/3p1np1/4p3/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 w - -":[5,"e2e4"],"rnbqkbnr/pppppp1p/6p1/8/8/5NP1/PPPPPP1P/RNBQKB1R b KQkq -":[7,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/8/5NP1/PPPPPPBP/RNBQK2R b KQkq -":[8,"g8f6"],"rnbqk2r/ppppppbp/5np1/8/8/5NP1/PPPPPPBP/RNBQ1RK1 b kq -":[11,"e8g8"],"rnbq1rk1/ppppppbp/5np1/8/2P5/5NP1/PP1PPPBP/RNBQ1RK1 b - -":[4,"d7d6"],"rnbqkbnr/pp2pppp/2p5/3P4/3P4/8/PPP2PPP/RNBQKBNR b KQkq -":[4,"c6d5"],"rnbqkb1r/pppn1ppp/4p3/3pP3/3P4/2N5/PPP2PPP/R1BQKBNR w KQkq -":[4,"f2f4"],"rnbqkb1r/pp1n1ppp/4p3/2ppP3/3P1P2/2N5/PPP3PP/R1BQKBNR w KQkq -":[4,"g1f3"],"r1bqkb1r/pp1n1ppp/2n1p3/2ppP3/3P1P2/2N2N2/PPP3PP/R1BQKB1R w KQkq -":[4,"c1e3"],"rnbqkbnr/pppp1ppp/4p3/8/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[14,"d7d5"],"rnbqkbnr/ppp2ppp/4p3/3p4/4P3/2N2N2/PPPP1PPP/R1BQKB1R b KQkq -":[7,"g8f6"],"rnbqkbnr/pppppppp/8/8/2P5/8/PP1PPPPP/RNBQKBNR b KQkq -":[33,"e7e6"],"rnbqkbnr/ppp1pppp/8/3p4/8/1P6/PBPPPPPP/RN1QKBNR b KQkq -":[4,"c7c5"],"rnbqk1nr/ppppppbp/6p1/8/8/5NP1/PPPPPP1P/RNBQKB1R w KQkq -":[7,"f1g2"],"rnbqk1nr/ppp1ppbp/3p2p1/8/8/5NP1/PPPPPPBP/RNBQK2R w KQkq -":[6,"e1g1"],"rnbqkbnr/pppp1ppp/8/4p3/8/3P4/PPP1PPPP/RNBQKBNR w KQkq -":[6,"b1c3"],"rnbqk1nr/ppp1ppbp/3p2p1/8/3PP3/2N5/PPP2PPP/R1BQKBNR w KQkq -":[4,"h2h4"],"rnbqkb1r/pp2nppp/4p3/2ppP3/3P4/2P2N2/PP3PPP/RNBQKB1R b KQkq -":[4,"b8c6"],"rnbqkb1r/ppp1pppp/5n2/3p4/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[5,"e4e5"],"r1bqk2r/pppp1ppp/2n2n2/1B2p3/1b2P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq -":[6,"e1g1"],"r1bq1rk1/pppp1ppp/2n2n2/1B2p3/1b2P3/2N2N2/PPPP1PPP/R1BQ1RK1 w - -":[4,"d2d3"],"r1bq1rk1/ppp2ppp/2np1n2/1B2p3/1b2P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - -":[4,"c1g5"],"rnbqkb1r/pppppp1p/5np1/8/2PP4/8/PP2PPPP/RNBQKBNR w KQkq -":[6,"b1c3"],"rnbq1rk1/pp2bppp/2p1pn2/3p4/2PP4/5NP1/PP2PPBP/RNBQ1RK1 w - -":[8,"d1c2"],"rnbqkb1r/pppppppp/5n2/8/8/5NP1/PPPPPP1P/RNBQKB1R b KQkq -":[10,"d7d5"],"rnbqkb1r/ppp2ppp/4pn2/3p4/8/5NP1/PPPPPPBP/RNBQ1RK1 b kq -":[4,"f8d6"],"rnbqkbnr/ppp1pp1p/3p2p1/8/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[5,"g1f3"],"rnbqk2r/ppp1ppbp/3p1np1/8/3PP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[5,"f1e2"],"rnbqkbnr/ppppp1pp/8/5p2/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[6,"g1f3"],"rnbqkb1r/ppppp1pp/5n2/5p2/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[6,"g2g3"],"rnbqkbnr/ppp1pppp/8/3p4/8/1P3N2/P1PPPPPP/RNBQKB1R b KQkq -":[8,"c7c6"],"rnbqkb1r/ppppnppp/4p3/8/3PP3/8/PPPN1PPP/R1BQKBNR b KQkq -":[5,"b7b6"],"rnbqkb1r/pppp1ppp/4pn2/8/8/5NP1/PPPPPPBP/RNBQK2R b KQkq -":[5,"f8e7"],"rnbqk2r/ppppppbp/5np1/8/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq -":[4,"e2e4"],"rnbqkbnr/pp2pppp/2p5/3p4/3P1B2/5N2/PPP1PPPP/RN1QKB1R b KQkq -":[4,"g8f6"],"rnbqkb1r/pp2pppp/2p2n2/3p4/3P1B2/4PN2/PPP2PPP/RN1QKB1R b KQkq -":[4,"c8f5"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PP4/5NP1/PP2PPBP/RNBQK2R b KQkq -":[4,"e8g8"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PP4/5NP1/PP2PPBP/RNBQ1RK1 b - -":[11,"c7c6"],"rnbqkbnr/ppp1pppp/8/8/3pP3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[4,"c3e2"],"rnbqkbnr/ppp1pppp/8/3p4/3P4/4P3/PPP2PPP/RNBQKBNR b KQkq -":[4,"c8f5"],"rnbq1rk1/ppppppbp/5np1/8/3P4/5NP1/PPP1PPBP/RNBQ1RK1 b - -":[7,"d7d6"],"rnbqkbnr/ppp1pppp/3p4/8/8/5N2/PPPPPPPP/RNBQKB1R w KQkq -":[6,"g2g3"],"r1bqkb1r/pppp1ppp/5n2/1B2p3/3nP3/2N2N2/PPPP1PPP/R1BQK2R w KQkq -":[4,"e1g1"],"rnbqkbnr/pppp1ppp/4p3/8/2P5/2N5/PP1PPPPP/R1BQKBNR b KQkq -":[9,"g8f6"],"rnb1kb1r/ppp1pppp/5n2/q7/3P4/2N2N2/PPP2PPP/R1BQKB1R b KQkq -":[6,"c7c6"],"rnb1kb1r/pp2pppp/2p2n2/q7/2BP4/2N2N2/PPP2PPP/R1BQK2R b KQkq -":[5,"c8f5"],"rn1qk2r/pbppbppp/1p2pn2/8/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w kq -":[5,"c2c4"],"rn1q1rk1/pbppbppp/1p2pn2/8/2PP4/5NP1/PP2PPBP/RNBQ1RK1 w - -":[5,"b1c3"],"rnbqkbnr/ppp1pppp/3p4/8/3P4/2P5/PP2PPPP/RNBQKBNR b KQkq -":[4,"g8f6"],"r1bqkbnr/pppppppp/2n5/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq -":[6,"g1f3"],"r1bqkbnr/ppp1pppp/2n5/3p4/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[6,"g2g3"],"rnbqkb1r/p1ppnppp/1p2p3/8/3PP3/2N2N2/PPP2PPP/R1BQKB1R b KQkq -":[4,"c8b7"],"rnbqkbnr/pp1p1ppp/4p3/2p5/4P3/2P2N2/PP1P1PPP/RNBQKB1R b KQkq -":[4,"d7d5"],"rnbqkb1r/pp2pppp/2p5/8/4n3/5N2/PPPPQPPP/R1B1KB1R w KQkq -":[6,"e2e4"],"rnbqk1nr/ppppppbp/6p1/8/8/2NP4/PPP1PPPP/R1BQKBNR w KQkq -":[5,"e2e4"],"r1bq1rk1/pp2ppbp/2np1np1/2p5/4PPP1/2NP1N1P/PPP5/R1BQKB1R w KQ -":[4,"f1g2"],"rnbqkb1r/ppppnppp/4p3/8/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq -":[4,"b7b6"],"rnbqkb1r/ppppnppp/4p3/8/2P5/5NP1/PP1PPP1P/RNBQKB1R b KQkq -":[4,"b7b6"],"rnbqkbnr/ppp2ppp/4p3/3p4/4P3/3P4/PPP1QPPP/RNB1KBNR b KQkq -":[4,"g8f6"],"r1bqk1nr/pp2ppbp/2np2p1/2p5/8/3P1NP1/PPPNPPBP/R1BQK2R w KQkq -":[4,"e1g1"],"r1bq1rk1/pp2ppbp/2np1np1/2p5/8/2PP1NP1/PP1NPPBP/R1BQ1RK1 w - -":[4,"e2e4"],"rnbqkb1r/ppp2ppp/3p1n2/4p3/3PP3/2N2N2/PPP2PPP/R1BQKB1R b KQkq -":[4,"b8d7"],"r1bqkbnr/pppppppp/2n5/8/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[4,"e7e6"],"rnbqk2r/ppppppbp/5np1/8/2PP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[7,"b1c3"],"rnbqkb1r/ppp1pppp/3p1n2/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[8,"g2g3"],"rnbqkb1r/pppppppp/5n2/8/2P5/5N2/PP1PPPPP/RNBQKB1R b KQkq -":[5,"g7g6"],"rnbqkb1r/ppp1pppp/5n2/3p4/8/3P4/PPPNPPPP/R1BQKBNR w KQkq -":[5,"g1f3"],"r1bqkbnr/pp1ppp1p/2n3p1/8/3pP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[9,"f3d4"],"rnbqkbnr/pp2pppp/2p5/3p4/3PP3/2N5/PPP2PPP/R1BQKBNR b KQkq -":[5,"d5e4"],"rnbqkbnr/pp2pppp/8/2pp4/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[5,"g2g3"],"r1bqkb1r/pp1p1ppp/2n1pn2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[6,"d4c6"],"r1bqkb1r/p2p1ppp/2p1pn2/8/4P3/2N5/PPP2PPP/R1BQKB1R w KQkq -":[4,"e4e5"],"r1bqkb1r/p2p1ppp/2p1p3/3nP3/8/2N5/PPP2PPP/R1BQKB1R w KQkq -":[4,"c3e4"],"rnbqkbnr/pppp1ppp/4p3/8/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -":[10,"b1c3"],"rnbqkbnr/ppp2ppp/4p3/3p4/3P4/2N5/PPP1PPPP/R1BQKBNR w KQkq -":[5,"c1f4"],"rnbqkb1r/p1pppppp/1p3n2/8/3P4/5N2/PPP1PPPP/RNBQKB1R w KQkq -":[4,"c2c4"],"rnbq1rk1/p3bppp/1pp1pn2/3p4/2PP4/5NP1/PPQ1PPBP/RNB2RK1 w - -":[4,"f1d1"],"rnbq1rk1/pp2ppbp/5np1/3p4/3P4/5NP1/PP2PPBP/RNBQ1RK1 w - -":[4,"b1c3"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PP4/2N2NP1/PP2PPBP/R1BQK2R b KQ -":[5,"c7c6"],"rnbq1rk1/pp2ppbp/2pp1np1/8/2PPP3/2N2NP1/PP3PBP/R1BQK2R b KQ -":[4,"c8g4"],"rn1qkbnr/pbpppppp/1p6/8/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq -":[7,"g1f3"],"rnbqkbnr/ppp2ppp/4p3/3p4/2P5/2N5/PP1PPPPP/R1BQKBNR w KQkq -":[4,"d2d4"],"rnbqkbnr/pppppppp/8/8/5P2/8/PPPPP1PP/RNBQKBNR b KQkq -":[6,"e7e6"],"r2qkb1r/pbpnnppp/1p1pp3/8/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b kq -":[4,"g7g6"],"r1bqk2r/pp1pppbp/2n2np1/8/4P3/2N5/PPP1NPPP/R1BQKB1R w KQkq -":[6,"g2g3"],"r1bq1rk1/pp1pppbp/2n2np1/8/4P3/2N3P1/PPP1NP1P/R1BQKB1R w KQ -":[6,"f1g2"],"r1bqkbnr/pp2pppp/2np4/2p5/4PP2/2N5/PPPP2PP/R1BQKBNR w KQkq -":[4,"g1f3"],"rnbqkbnr/pp2pppp/2p5/3p4/8/5NP1/PPPPPP1P/RNBQKB1R w KQkq -":[6,"f1g2"],"r1bq1rk1/pppnppbp/3p1np1/8/2PP4/2N2NP1/PP2PPBP/R1BQ1RK1 b - -":[5,"e7e5"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PP4/2N2N2/PP2PPPP/R1BQKB1R w KQkq -":[8,"e2e4"],"rnbqk1nr/ppp1ppbp/3p2p1/8/2PP4/5N2/PP2PPPP/RNBQKB1R w KQkq -":[5,"b1c3"],"r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/2N5/PPPP1PPP/R1BQK1NR w KQkq -":[4,"d2d3"],"rnbqkb1r/ppp2ppp/4pn2/3p4/2PP4/2N2N2/PP2PPPP/R1BQKB1R b KQkq -":[7,"c7c6"],"rnbqk2r/ppp1bppp/4pn2/3p4/2PP4/5NP1/PP2PPBP/RNBQK2R b KQkq -":[4,"e8g8"],"rnbq1rk1/ppp1bppp/4pn2/3p4/2PP4/5NP1/PP2PPBP/RNBQ1RK1 b - -":[4,"d5c4"],"rnbqkb1r/ppp2ppp/4p3/3pP3/3Pn3/3B4/PPPN1PPP/R1BQK1NR b KQkq -":[5,"e4d2"],"rnbqkb1r/ppp2ppp/4p3/3pP3/3P4/3B4/PPPB1PPP/R2QK1NR b KQkq -":[5,"c7c5"],"rnbqkb1r/pp3ppp/4p3/2ppP3/3P4/2PB4/PP1B1PPP/R2QK1NR b KQkq -":[5,"b8c6"],"rnbqkb1r/pp2pppp/5n2/2pp4/8/5NP1/PPPPPPBP/RNBQ1RK1 b kq -":[4,"b8c6"],"r1bq1rk1/pppnppbp/3p1np1/8/2PP4/5NP1/PP2PPBP/RNBQ1RK1 w - -":[4,"b1c3"],"rnbqk2r/pp2ppbp/2p2np1/3p4/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w kq -":[4,"c2c4"],"rnbq1rk1/pp2ppbp/2p2np1/3p4/2PP4/5NP1/PP2PPBP/RNBQ1RK1 w - -":[8,"b1c3"],"rnbqkb1r/pppppp1p/5np1/8/2PP4/6P1/PP2PP1P/RNBQKBNR b KQkq -":[5,"f8g7"],"rnbqk2r/ppppppbp/5np1/8/2PP4/6P1/PP2PPBP/RNBQK1NR b KQkq -":[4,"d7d6"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PP4/2N3P1/PP2PPBP/R1BQK1NR b KQkq -":[4,"e8g8"],"rnbqkb1r/ppp2ppp/5n2/3p4/3P4/3B1N2/PPP2PPP/RNBQK2R b KQkq -":[4,"f8e7"],"rnbqkb1r/pp2pppp/2p2n2/3p4/3P4/5NP1/PPP1PP1P/RNBQKB1R w KQkq -":[11,"f1g2"],"r1bqkb1r/pppp1ppp/2n2n2/8/3pP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq -":[4,"f3d4"],"r2qkbnr/ppp1pppp/2n5/3p1b2/3P4/5NP1/PPP1PP1P/RNBQKB1R w KQkq -":[4,"f1g2"],"rnbqkbnr/ppp1pppp/3p4/8/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[4,"g7g6"],"rnb1kb1r/pp2pppp/2p5/3q4/4Q3/5N2/PPPP1PPP/R1B1KB1R w KQkq -":[5,"e4d5"],"rnbqkb1r/ppp2ppp/5n2/3p4/3P4/2N2N2/PPP2PPP/R1BQKB1R b KQkq -":[4,"f8e7"],"rnbq1rk1/pp2ppbp/6p1/3p4/3Pn3/2N2NP1/PP2PPBP/R1BQ1RK1 w - -":[4,"f3e5"],"rnbqkbnr/pppppp1p/6p1/8/8/6P1/PPPPPPBP/RNBQK1NR b KQkq -":[5,"f8g7"],"rnbqk1nr/ppppppbp/6p1/8/2PPP3/8/PP3PPP/RNBQKBNR b KQkq -":[6,"d7d6"],"rn1qkb1r/pp2pppp/2p2n2/3p1b2/3P4/5NP1/PPP1PPBP/RNBQK2R w KQkq -":[4,"e1g1"],"rn1qkb1r/pp3ppp/2p1pn2/3p1b2/3P4/5NP1/PPP1PPBP/RNBQ1RK1 w kq -":[5,"c2c4"],"rnbqkbnr/ppp1pppp/3p4/8/2P5/5N2/PP1PPPPP/RNBQKB1R b KQkq -":[5,"b8d7"],"rnbqkb1r/ppp1pppp/5n2/3p4/8/2NP4/PPP1PPPP/R1BQKBNR w KQkq -":[4,"e2e4"],"rnbqkbnr/ppp2ppp/8/3p4/3P4/3B4/PPP2PPP/RNBQK1NR b KQkq -":[4,"g8f6"],"rnbqk2r/ppp1ppbp/3p1np1/8/2PPP3/2N2N2/PP3PPP/R1BQKB1R b KQkq -":[4,"e8g8"],"rnbq1rk1/ppp1ppbp/3p1np1/8/2PPP3/2N2N2/PP2BPPP/R1BQK2R b KQ -":[4,"e7e5"],"rnbqkbnr/pp2pppp/2p5/3p4/4P3/2N2N2/PPPP1PPP/R1BQKB1R b KQkq -":[5,"d5d4"],"rnbqkbnr/pp1ppppp/2p5/8/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq -":[7,"d7d5"],"rnb1kbnr/ppp1pppp/8/q7/8/2N2N2/PPPP1PPP/R1BQKB1R b KQkq -":[5,"g8f6"],"rnbqkbnr/pp2pppp/2pp4/8/8/3P4/PPPNPPPP/R1BQKBNR w KQkq -":[4,"g2g3"]}};

  function findPremove(state,move,trigger){
    for(const reply of genMoves(state)){
      if(trigger && uci(reply)!==trigger)continue;
      const response=genMoves(applyMove(state,reply)).find(m=>uci(m)===move);
      if(response)return response;
    }
  }

  function smartPremove(state,player){
    const replies=genMoves(state);
    let best=null;
    for(const reply of replies){
      const next=applyMove(state,reply);
      const key=[placement(next.b),next.side,next.castle||'-','-'].join(' ');
      const line=repertoire[player][key];
      if(!line || (best && best.count>=line[0]))continue;
      const moves=genMoves(next);
      if(next.ep!==null && moves.some(m=>m.ep))continue;
      const move=moves.find(m=>uci(m)===line[1]);
      if(move)best={move,trigger:uci(reply),count:line[0]};
    }
    if(best)return best;

    // Outside the repertoire, suggest a forced reply or a concrete recapture.
    const last=state.trail.at(-1)?.move;
    const target=last && index(last.slice(2,4));
    const value={p:1,n:3,b:3,r:5,q:9,k:100};
    for(const reply of replies){
      if(replies.length>1 && (!reply.cap || reply.to!==target))continue;
      const next=applyMove(state,reply);
      const moves=genMoves(next);
      if(moves.length===1)return {move:moves[0],trigger:uci(reply)};
      if(!reply.cap)continue;
      const captures=moves.filter(m=>m.cap && m.to===reply.to && (!m.promo || m.promo==='q'));
      captures.sort((a,b)=>value[next.b[a.from].p]-value[next.b[b.from].p]);
      const move=captures[0];
      if(!move)continue;
      const after=applyMove(next,move);
      const defended=genMoves(after).some(m=>m.cap && m.to===move.to);
      if(defended && value[next.b[move.from].p]>value[next.b[move.to].p])continue;
      // Multiple plausible captures of the last piece make this line ambiguous.
      if(best)return null;
      best={move,trigger:uci(reply)};
    }
    return best;
  }

  let savedAt=null, arrowKind='', previewTrigger='', savedTrigger='';
  function savePremove(move,snap,trigger=''){
    savedAt={...snap,profile:settings.personality,mode:settings.mode};
    savedMove=move;savedTrigger=trigger;
    savedInput.value=trigger ? trigger+' '+move : move;
    savedInput.setCustomValidity('');
  }
  function clearPremove(){
    savedAt=null;savedMove='';savedTrigger='';savedInput.value='';savedInput.setCustomValidity('');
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
  function matchesPlan(expected,actual){
    if(!samePosition(expected,actual))return false;
    // A skipped frame has no trail. When moves were observed they must
    // agree with the forecast, even if a transposition has the same FEN.
    const n=Math.min(expected.trail.length,actual.trail.length);
    return !n || actual.trail.slice(-n).every((t,i)=>t.move===expected.trail.at(i-n).move);
  }
  function sameGame(a,b){
    return a.board===b.board && a.state.id===b.state.id && a.side===b.side;
  }
  let prepared=null;
  function startPlan(snap){
    const job=new AbortController();
    const plan=prepared={snap,job,lines:new Map(),index:0};
    plan.done=json(SERVER+'/premoves',{
      method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json','X-Move-Key':credential},
      body:JSON.stringify(moveBody(snap,'hiraku'))
    },3000,job.signal).then(data=>{
      if(prepared!==plan||job.signal.aborted||!allowed())return;
      if(data.player!=='caruana'||data.fen!==snap.state.fen||!Array.isArray(data.lines))throw Error();
      const replies=genMoves(snap.state);
      for(const row of data.lines.slice(0,3)){
        const trigger=replies.find(m=>uci(m)===row?.trigger);
        if(!trigger)continue;
        const after=project(snap.state,trigger);
        const move=genMoves(after).find(m=>uci(m)===row.move);
        if(move)plan.lines.set(row.trigger,{move,after});
      }
    }).catch(err=>{plan.error=err.message==='401'?'Check key':'Preview unavailable'});
    return plan;
  }
  function lookAhead(snap,move){
    if(!bulletPlans()||settings.preview!=='on'||!credential||!snap.mine||snap.side==='auto')return;
    const state=project(snap.state,move);
    if(genMoves(state).length)startPlan({...snap,state,mine:false});
  }
  function showLine(snap){
    const {lines,index}=prepared;
    const [trigger,line]=[...lines][index];
    previewTrigger=trigger;
    displayArrow(snap,line.move,'preview');
    nextLine.hidden=lines.size<2;
    nextLine.textContent=(index+1)+'/'+lines.size+' ›';
    output.title=[...lines].map(([t,l])=>'If '+t+' → '+uci(l.move)).join(' · ');
    connection.textContent='Caruana · '+lines.size+' prepared';
  }
  nextLine.onclick=()=>{
    const snap=snapshot();
    if(!prepared?.lines.size||!snap||snap.mine||snap.key!==lastKey||
       !sameGame(prepared.snap,snap)||arrowKind!=='preview')return;
    prepared.index=(prepared.index+1)%prepared.lines.size;
    showLine(snap);
  };
  async function prepare(snap){
    const plan=prepared||startPlan(snap);
    if(!plan.lines.size)show('busy','Preparing…','Caruana Bullet');
    await plan.done;
    if(prepared!==plan||plan.job.signal.aborted||!allowed()||lastKey!==snap.key||
       snapshot()?.key!==snap.key||findBoard()!==snap.board)return;
    if(!plan.lines.size){show('idle','Waiting',plan.error||'No clear premove');return}
    showLine(snap);
  }
  function reset(keepPlan=false){
    if(!keepPlan){prepared?.job.abort();prepared=null}
    nextLine.hidden=true;
    arrowKind='';previewTrigger='';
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
    return {board,state,mine,side,key:[id,state.fen,side,settings.personality,settings.mode,settings.preview].join('|')};
  }
  function displayArrow(snap,move,kind){
    suggestion=move;arrowKind=kind;drawing='';
    const saved=kind==='saved';
    output.title=saved?'Cancel saved premove':'Confirm and save this premove';
    const trigger=saved?savedTrigger:previewTrigger;
    const label=trigger && !snap.mine ? (saved?'Saved if ':'If ')+trigger
                                     : (snap.mine?'Saved · play':'Saved · cancel');
    show('ready',formatMove(uci(move)),label);
    paint(snap);
  }
  function paint({board}){
    if(!suggestion)return;
    const geometry=[board.getBoundingClientRect().width,flipped(board),board.getAttribute('orientation')].join('|');
    if(drawing===geometry&&board===overlay.board&&overlay.svg?.isConnected&&overlay.svg.querySelector('line'))return;
    overlay.clear();drawing=geometry;
    const dashed=arrowKind==='preview';
    const color=arrowKind==='saved'?'#ff4242':dashed?'#a9b2c0':profiles[settings.personality].color;
    overlay.arrow(suggestion.from,suggestion.to,color,{dashed});
  }

  const formatMove=u=>u.slice(0,2)+' → '+u.slice(2);
  let ourTurn=true;
  async function tick(){
    if(!allowed()){
      if(savedAt)clearPremove();
      if(lastKey||pending||prepared)reset();
      host.hidden=true;
      return;
    }
    host.hidden=false;
    if(document.hidden)return;
    let snap;
    try{snap=snapshot()}catch{}
    if(!snap){if(lastKey)reset();show('idle','No board','Computer practice');return}
    const {state,mine,key}=snap;
    ourTurn=mine;
    if(lastGame && lastGame!==state.id)reset();
    // A confirmed move belongs to this position and at most one opponent reply.
    if(savedAt){
      if(savedAt.profile!==settings.personality || savedAt.mode!==settings.mode)clearPremove();
      else if(isReply(savedAt,snap))savePremove(savedMove,snap);
      else if(savedAt.board!==snap.board||savedAt.state.id!==state.id||
              savedAt.side!==snap.side||savedAt.state.fen!==state.fen)clearPremove();
    }
    lastGame=state.id;
    const side=state.side==='w'?'White':'Black';
    if(lastKey===key){paint(snap);return}
    if(!mine && snap.side!=='auto'){
      const reuse=prepared && !savedMove && bulletPlans() && settings.preview==='on' &&
        sameGame(prepared.snap,snap) && matchesPlan(prepared.snap.state,state);
      reset(reuse);lastKey=key;
      if(savedMove){
        const move=findPremove(state,savedMove,savedTrigger);
        if(move){displayArrow(snap,move,'saved');return;}
        clearPremove();
      }
      if(settings.preview==='on' && bulletPlans()){
        if(!credential){show('idle','Connect','Existing move key');return}
        return prepare(snap);
      }
      if(settings.preview==='on'){
        const plan=smartPremove(state,profiles[settings.personality].player);
        if(plan){
          previewTrigger=plan.trigger;
          displayArrow(snap,plan.move,'preview');
          return;
        }
      }
      show('idle','Waiting',side+' to move');
      return;
    }
    if(snap.side==='auto'){if(lastKey)reset();show('idle','Set color','Settings');return;}
    const moves=genMoves(state);
    if(!moves.length){clearPremove();reset();lastKey=key;show('idle','Game over',side);return;}
    if(savedMove){
      const saved=moves.find(m=>uci(m)===savedMove);
      if(saved){
        reset();lastKey=key;displayArrow(snap,saved,'saved');return;
      }
      clearPremove();
    }
    // Some boards render both half-moves in one frame. Confirm the full
    // resulting position even when the intermediate board wasn't rendered.
    if(prepared && bulletPlans() && settings.preview==='on' && sameGame(prepared.snap,snap)){
      for(const [trigger,line] of prepared.lines){
        if(!matchesPlan(line.after,state))continue;
        const legal=moves.find(m=>uci(m)===uci(line.move));
        if(!legal)break;
        reset();lastKey=key;arrowKind='engine';suggestion=legal;
        output.title='Caruana prepared this reply to '+trigger;
        show('ready',formatMove(uci(legal)),'Prepared · '+trigger);
        paint(snap);countGame(state.id);
        lookAhead(snap,legal);return;
      }
    }
    // A speculative arrow expires when the opponent completes their move.
    if(lastKey)reset();
    if(!credential){show('idle','Connect','Existing move key');return;}
    if(!woke){show('busy','Starting…','Warming the existing API');warm();return;}
    if(busyWarm){show('busy','Starting…','Waiting for server');return;}
    // One ordinary request for an uncovered position.
    reset();lastKey=key;
    const job=pending=new AbortController(),personality=settings.personality,p=profiles[personality];
    const requestMode=settings.mode, started=performance.now();
    const current=()=>allowed()&&!job.signal.aborted&&pending===job&&
      snapshot()?.key===key&&findBoard()===snap.board;
    show('busy','Thinking…',side);
    connection.textContent='Requesting move…';
    try{
      const d=await json(SERVER+'/move',{
        method:'POST', cache:'no-store',
        headers:{'Content-Type':'application/json','X-Move-Key':credential},
        body:JSON.stringify(moveBody(snap,personality))
      },requestMode==='bullet'?4200:45000,job.signal);
      if(!current())return;
      const matches=d.backend_selector==='player-onnx-v1'&&d.player===p.player&&d.backend_model===p.player+'/net.onnx';
      if(!matches||d.personality!==personality||d.style_version!=='tuned-v1')throw Error('Profile mismatch');
      const move=moves.find(m=>uci(m)===d.uci);
      if(!move)throw Error('Illegal move');
      drawing='';arrowKind='engine';suggestion=move;
      const ms=Math.round(performance.now()-started);
      const source=d.book_count>0?'Book + net':'Network';
      connection.textContent=source+' · '+ms+' ms';
      output.title=p.name+' · '+source+' · '+d.uci+' · '+ms+' ms total';
      show('ready',formatMove(d.uci),source+' · '+ms+' ms');
      paint(snap);countGame(state.id);
      lookAhead(snap,move);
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
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick()});
  setInterval(()=>{if(dialog.open)updateSession()},1000);
  function loop(){tick();setTimeout(loop,settings.mode==='bullet'?(ourTurn?70:65):(ourTurn?120:260))}
  loop();
})();
