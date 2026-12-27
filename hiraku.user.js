// ==UserScript==
// @name         Hiraku
// @description  Tal and Caruana for Chess.com Play Bots.
// @namespace    local
// @version      5.11.0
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
    if(['mode','personality','side','preview'].includes(k))clearPremove();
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
  add(sheet,'small','note','Caruana Bullet only. Up to three replies can be ready in a row. Dashed arrows need the indicated computer move. Use › to cycle lines. Tap to pin one in red. Make each move yourself.');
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
      else savePremove(uci(suggestion),snap,previewTrigger,prepared?.lines.get(previewTrigger)?.next);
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

  function moveBody(snap,personality){
    const bullet=personality==='hiraku' && settings.mode==='bullet';
    const trail=bullet?snap.state.trail:snap.state.trail.slice(-7);
    const history=trail.length ? {root_fen:trail[0].fen,moves:trail.map(t=>t.move)} : undefined;
    return {fen:snap.state.fen,history,personality,instant_book:true,time_control:settings.mode,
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

  let savedAt=null, savedNext=null, arrowKind='', previewTrigger='', savedTrigger='';
  function savePremove(move,snap,trigger='',next=null){
    savedNext=next;
    savedAt={...snap,profile:settings.personality,mode:settings.mode};
    savedMove=move;savedTrigger=trigger;
    savedInput.value=trigger ? trigger+' '+move : move;
    savedInput.setCustomValidity('');
  }
  function clearPremove(){
    savedAt=null;savedNext=null;savedMove='';savedTrigger='';savedInput.value='';savedInput.setCustomValidity('');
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
  const reasons=new Map([['recapture','Recapture'],['book','Book'],['forced','Forced'],
    ['evasion','Check reply'],['mate','Mate'],['defense','Defense'],
    ['promotion','Promotion'],['conversion','Winning endgame']]);
  function planDepth(snap){
    // Use only an identifiable, visible clock for our side. Some bot
    // boards have no timer, so simple endings always get full depth.
    if(snap.state.b.filter(Boolean).length<=7)return 3;
    for(const node of document.querySelectorAll(clockSel+bottom+', '+bottom+' '+clockSel)){
      if(!node.getClientRects().length || color(node)!==snap.side)continue;
      const text=node.innerText.trim();
      const m=/^(?:(\d{1,2}):)?([0-5]?\d)(?:[.,](\d{1,3}))?$/.exec(text);
      if(!m || (!m[1]&&!m[3]))continue;
      const seconds=Number(m[1]||0)*60+Number(m[2])+Number('0.'+(m[3]||0));
      return seconds<=10?3:2;
    }
    return 2;
  }
  function parseLines(state,rows,depth){
    const lines=new Map();
    if(!depth||!Array.isArray(rows)||!rows.length||rows.length>3)return lines;
    const replies=genMoves(state);
    for(const row of rows){
      if(!reasons.has(row?.reason)||lines.has(row.trigger))continue;
      const trigger=replies.find(m=>uci(m)===row.trigger);
      if(!trigger)continue;
      const after=project(state,trigger);
      const move=genMoves(after).find(m=>uci(m)===row.move);
      if(!move)continue;
      const next=depth>1 && row.next ? parseLines(project(after,move),row.next,depth-1) : new Map();
      const length=1+Math.max(0,...[...next.values()].map(l=>l.length));
      lines.set(row.trigger,{move,after,reason:reasons.get(row.reason),next,length});
    }
    return lines;
  }
  let prepared=null;
  function startPlan(snap){
    prepared?.job.abort();
    const job=new AbortController();
    const plan=prepared={snap,job,lines:new Map(),index:0,waiting:true};
    const depth=planDepth(snap);
    plan.done=json(SERVER+'/premoves',{
      method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json','X-Move-Key':credential},
      body:JSON.stringify({...moveBody(snap,'hiraku'),plan_depth:depth})
    },4000,job.signal).then(data=>{
      if(prepared!==plan||job.signal.aborted||!allowed())return;
      if(data.player!=='caruana'||data.plan_version!==2||data.fen!==snap.state.fen||
         !Array.isArray(data.lines)||data.lines.length>3)throw Error();
      plan.lines=parseLines(snap.state,data.lines,depth);
    }).catch(err=>{
      plan.lines.clear();
      plan.error=err.message==='401'?'Check key':'Preview unavailable';
    }).finally(()=>{plan.waiting=false});
    return plan;
  }
  function lookAhead(snap,move,next=null){
    if(!bulletPlans()||settings.preview!=='on'||!credential||!snap.mine||snap.side==='auto')return;
    const state=project(snap.state,move);
    if(!genMoves(state).length)return;
    const target={...snap,state,mine:false};
    if(!next?.size){startPlan(target);return}
    prepared?.job.abort();
    prepared={snap:target,job:new AbortController(),lines:next,index:0,waiting:false,done:Promise.resolve()};
  }
  function describeBranch(trigger,line,indent=''){
    const rows=[indent+'If '+trigger+' → '+uci(line.move)+' · '+line.reason];
    for(const [t,next] of line.next)rows.push(describeBranch(t,next,indent+'    '));
    return rows.join('\n');
  }
  function showLine(snap){
    const {lines,index}=prepared;
    const [trigger,line]=[...lines][index];
    previewTrigger=trigger;
    displayArrow(snap,line.move,'preview');
    const chain=line.length>1?' · ×'+line.length:'';
    show('ready',formatMove(uci(line.move)),'If '+trigger+' · '+line.reason+chain);
    nextLine.hidden=lines.size<2;
    nextLine.textContent=(index+1)+'/'+lines.size+' ›';
    output.title=describeBranch(trigger,line);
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
    if(!plan.lines.size){
      connection.textContent=plan.error||'No clear premove';
      show(plan.error?'error':'idle','Waiting',connection.textContent);return;
    }
    showLine(snap);
  }
  function usePlan(plan,snap,moves){
    if(prepared!==plan||plan.job.signal.aborted||!sameGame(plan.snap,snap))return false;
    for(const [trigger,line] of plan.lines){
      if(!matchesPlan(line.after,snap.state))continue;
      const legal=moves.find(m=>uci(m)===uci(line.move));
      if(!legal)return false;
      reset();lastKey=snap.key;arrowKind='engine';suggestion=legal;
      output.title=line.reason+' · Caruana prepared this reply to '+trigger;
      show('ready',formatMove(uci(legal)),'Prepared · '+trigger);
      paint(snap);countGame(snap.state.id);
      lookAhead(snap,legal,line.next);return true;
    }
    return false;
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

  const formatMove=u=>u.slice(0,2)+' → '+u.slice(2,4)+(u.length===5?'='+u[4].toUpperCase():'');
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
    if(!snap){if(lastKey||prepared)reset();show('idle','No board','Computer practice');return}
    const {state,mine,key}=snap;
    ourTurn=mine;
    if((lastGame && lastGame!==state.id)||(prepared && !sameGame(prepared.snap,snap)))reset();
    // A confirmed move belongs to this position and at most one opponent reply.
    if(savedAt){
      if(savedAt.profile!==settings.personality || savedAt.mode!==settings.mode)clearPremove();
      else if(isReply(savedAt,snap))savePremove(savedMove,snap,'',savedNext);
      else if(savedAt.board!==snap.board||savedAt.state.id!==state.id||
              savedAt.side!==snap.side||savedAt.state.fen!==state.fen)clearPremove();
    }
    lastGame=state.id;
    const side=state.side==='w'?'White':'Black';
    if(lastKey===key){paint(snap);return}
    if(!mine && snap.side!=='auto' && bulletPlans() && settings.preview==='on' && credential &&
       (!woke || busyWarm)){
      reset();show('busy','Starting…','Waiting for server');warm();return;
    }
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
      show('idle','Waiting',side+' to move');
      return;
    }
    if(snap.side==='auto'){if(lastKey)reset();show('idle','Set color','Settings');return;}
    const moves=genMoves(state);
    if(!moves.length){clearPremove();reset();lastKey=key;show('idle','Game over',side);return;}
    if(savedMove){
      const saved=moves.find(m=>uci(m)===savedMove);
      if(saved){
        reset();lastKey=key;displayArrow(snap,saved,'saved');
        if(savedNext?.size)lookAhead(snap,saved,savedNext);
        return;
      }
      clearPremove();
    }
    // The animation may skip the intermediate frame. Only keep a pending
    // request if the new position is exactly one legal reply to its root.
    let late=null;
    if(prepared && bulletPlans() && settings.preview==='on' && sameGame(prepared.snap,snap)){
      if(usePlan(prepared,snap,moves))return;
      const root=prepared.snap.state;
      if(prepared.waiting && genMoves(root).some(m=>matchesPlan(project(root,m),state)))late=prepared;
    }
    if(lastKey)reset(!!late);
    if(!credential){show('idle','Connect','Existing move key');return;}
    if(!woke){show('busy','Starting…','Warming the existing API');warm();return;}
    if(busyWarm){show('busy','Starting…','Waiting for server');return;}
    // One ordinary request for an uncovered position.
    reset(!!late);lastKey=key;
    const job=pending=new AbortController(),personality=settings.personality,p=profiles[personality];
    const requestMode=settings.mode, started=performance.now();
    const current=()=>allowed()&&!job.signal.aborted&&pending===job&&
      snapshot()?.key===key&&findBoard()===snap.board;
    // Never delay an ordinary request for a forecast. A late server plan
    // can win the race only while this same turn is still unresolved.
    if(late)late.done.then(()=>{
      if(current() && prepared===late && !savedMove)usePlan(late,snap,moves);
    });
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
        if(error.message!=='429'||!bulletPlans()||!current())throw error;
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
      const matches=d.backend_selector==='player-onnx-v1'&&d.player===p.player&&d.backend_model===p.player+'/net.onnx';
      if(!matches||d.personality!==personality||d.style_version!=='tuned-v1')throw Error('Profile mismatch');
      const move=moves.find(m=>uci(m)===d.uci);
      if(!move)throw Error('Illegal move');
      if(late && prepared===late){late.job.abort();prepared=null}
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
