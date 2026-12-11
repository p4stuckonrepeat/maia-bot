// ==UserScript==
// @name         Tal v14
// @namespace    chess-overlay
// @version      14.0.4
// @description  Tal v14 client with conditional Bullet replies; backend version is reported separately with Bullet, Blitz, Rapid and Classical profiles
// @match        *://*.chess.com/*
// @match        *://chess.com/*
// @run-at       document-idle
// @grant        none
// ==/UserScript==

(function () {
  'use strict';
  if (typeof window.__talOverlayDispose === 'function') window.__talOverlayDispose();
  document.querySelectorAll('.mg-notch, .mg-menu, .mg-arrows').forEach((n) => n.remove());

  // Private Tal API; the health response identifies the deployed version.
  const API = 'https://tal-v72-opponent-production.up.railway.app';
  const API_KEY = ''; // Set your private API key; never commit it.
  const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
  // Filled by build_v10.py. The installed standalone file needs no book download.
  const LOCAL_BOOK = /*<tal-book>*/ {}; /*</tal-book>*/
  const MODE_NAMES = ['bullet', 'blitz', 'rapid', 'classical'];
  let mode = 'rapid';
  try { mode = localStorage.getItem('tal10-mode') || mode; } catch (_) {}
  if (!MODE_NAMES.includes(mode)) mode = 'rapid';
  let disposed = false;
  const FILES = 'abcdefgh';

  let arrowStyle = 'subtle', lastVisibleStyle = 'subtle';
  try { arrowStyle = localStorage.getItem('tal10-arrow-style') || arrowStyle; } catch (_) {}
  if (!['subtle','standard','off'].includes(arrowStyle)) arrowStyle = 'subtle';
  if (arrowStyle !== 'off') lastVisibleStyle = arrowStyle;
  let showArrow = arrowStyle !== 'off';
  const MODE_COPY = {bullet:['Bullet','Fastest'],blitz:['Blitz','Quick'],rapid:['Rapid','Balanced'],classical:['Classical','More time']};
  const icon = (path) => '<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="'+path+'" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const checkIcon = icon('M4.5 10.5 8 14l7.5-8');
  const guideIcon = icon('M5 15 15 5M7 5h8v8');
  const css = document.createElement('style');
  css.textContent = `
    .mg-notch,.mg-menu,.mg-notch *,.mg-menu * { box-sizing:border-box; }
    .mg-notch,.mg-menu { position:fixed; left:50%; transform:translateX(-50%); color:#e5ebe7; font:500 13px/1.3 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; letter-spacing:0; -webkit-font-smoothing:antialiased; isolation:isolate; color-scheme:dark; }
    .mg-notch { z-index:2147483646; top:calc(env(safe-area-inset-top,0px) + 8px); display:flex; align-items:center; width:272px; max-width:calc(100vw - 24px); height:44px; padding:0 3px 0 12px; border:1px solid #303731; border-radius:14px; background:#181d1a; box-shadow:0 5px 16px #0000001f; }
    .mg-notch button,.mg-menu button { appearance:none; -webkit-appearance:none; margin:0; border:0; box-shadow:none; text-transform:none; font:inherit; letter-spacing:inherit; cursor:pointer; touch-action:manipulation; -webkit-tap-highlight-color:transparent; }
    .mg-notch button:focus-visible,.mg-menu button:focus-visible { outline:2px solid #a2b9a8; outline-offset:-3px; }
    .mg-brand { flex:none; margin-right:12px; color:#d5ded7; font-size:13px; font-weight:650; letter-spacing:-.03em; user-select:none; }
    .mg-mode { display:flex; align-items:center; justify-content:space-between; gap:8px; flex:none; width:92px; min-height:42px; padding:0 9px; color:#aebbb1; background:transparent; border-radius:9px; }
    .mg-mode svg { width:12px; height:12px; opacity:.65; }
    .mg-mode[aria-expanded=true],.mg-mode:hover { background:#ffffff08; color:#edf1ee; }
    .mg-rule { flex:none; width:1px; height:14px; margin:0 9px 0 4px; background:#ffffff14; }
    .mg-readout { display:flex; align-items:center; justify-content:center; gap:7px; flex:1; min-width:0; padding-right:4px; }
    .mg-dot { width:4px; height:4px; flex:none; border-radius:50%; background:#67716a; }
    .mg-dot.on { background:#a0b7a5; }
    .mg-dot.wait { background:#c7b581; }
    .mg-mv { overflow:hidden; min-width:0; color:#e6ede8; font-size:14px; font-weight:600; font-variant-numeric:tabular-nums; letter-spacing:-.015em; text-overflow:ellipsis; white-space:nowrap; }
    .mg-guide-toggle { display:grid; place-items:center; flex:none; width:40px; min-height:42px; padding:0; border-radius:10px; color:#9caf9f; background:transparent; }
    .mg-guide-toggle:hover { background:#ffffff08; }
    .mg-guide-toggle[aria-pressed=false] { color:#657168; }
    .mg-menu { z-index:2147483647; top:calc(env(safe-area-inset-top,0px) + 60px); width:280px; max-width:calc(100vw - 24px); max-height:calc(100dvh - env(safe-area-inset-top,0px) - 80px); overflow:auto; padding:12px 8px 0; border:1px solid #303731; border-radius:16px; background:#181d1a; box-shadow:0 12px 32px #0000002e; }
    .mg-menu[hidden] { display:none !important; }
    .mg-label { margin:0; padding:2px 10px 8px; color:#929e95; font-size:11px; font-weight:500; }
    .mg-mode-row { display:flex; align-items:center; gap:8px; width:100%; min-height:44px; padding:0 10px; border-radius:8px; color:#e2e9e4; background:transparent; text-align:left; }
    .mg-mode-row[aria-checked=true] { background:#ffffff08; }
    .mg-mode-row:hover { background:#ffffff0b; }
    .mg-mode-row:disabled { opacity:.4; cursor:default; }
    .mg-mode-name { flex:1; font-size:13px; font-weight:550; }
    .mg-mode-copy { color:#8f9c93; font-size:11px; }
    .mg-mode-check { display:grid; place-items:center; width:18px; color:#aec2b2; opacity:0; }
    .mg-mode-row[aria-checked=true] .mg-mode-check { opacity:1; }
    .mg-guide-section { margin:10px 0 0; padding:11px 2px 10px; border-top:1px solid #ffffff0b; }
    .mg-guide-options { display:flex; gap:3px; margin:0 5px; padding:3px; border:1px solid #ffffff0a; border-radius:10px; }
    .mg-guide-option { flex:1; min-height:38px; padding:0 4px; border-radius:6px; background:transparent; color:#939f96; font-size:12px; }
    .mg-guide-option[aria-pressed=true] { color:#e0e9e2; background:#ffffff0b; }
    .mg-profile-note { margin:8px 10px; color:#bfb395; font-size:11px; }
    .mg-profile-note[hidden] { display:none; }
    .mg-menu-footer { display:flex; align-items:center; justify-content:space-between; gap:8px; min-height:46px; margin:0 -8px; padding:0 10px 0 18px; border-top:1px solid #ffffff0b; color:#8f9c93; font-size:11px; }
    .mg-meta { display:flex; align-items:center; gap:6px; min-width:0; white-space:nowrap; }
    .mg-meta-rule { opacity:.35; }
    .mg-close { display:flex; align-items:center; justify-content:center; gap:5px; min-height:44px; padding:0 8px; border-radius:8px; color:#939f96; background:transparent; font-size:11px; }
    .mg-close:hover { color:#e5ebe7; }
    .mg-close svg { width:12px; height:12px; }
    .mg-arrows { position:fixed; inset:0; z-index:2147483640; pointer-events:none; overflow:visible; }
    @media (pointer:coarse) { .mg-guide-toggle { width:44px; } .mg-guide-option { min-height:44px; } }
  `;
  document.documentElement.appendChild(css);

  const notch = document.createElement('div');
  notch.className = 'mg-notch';
  notch.setAttribute('role','group');
  notch.setAttribute('aria-label','Tal move guide');
  notch.innerHTML = '<span class="mg-brand">Tal</span><button class="mg-mode" type="button" aria-haspopup="dialog" aria-expanded="false" aria-controls="tal-mode-panel"><span class="mg-mode-label"></span>'+icon('m6 8 4 4 4-4')+'</button><i class="mg-rule" aria-hidden="true"></i><output class="mg-readout" aria-live="polite" aria-atomic="true"><i class="mg-dot" aria-hidden="true"></i><b class="mg-mv">Ready</b></output><button class="mg-guide-toggle" type="button">'+guideIcon+'</button>';
  const menu = document.createElement('div');
  menu.className = 'mg-menu'; menu.id = 'tal-mode-panel'; menu.hidden = true;
  menu.setAttribute('role','dialog'); menu.setAttribute('aria-labelledby','tal-mode-heading');
  menu.innerHTML = '<div class="mg-guide-section"><p class="mg-label">Your side</p><div class="mg-guide-options">'+[['auto','Auto'],['w','White'],['b','Black']].map(([value,label]) => '<button class="mg-guide-option" type="button" data-side="'+value+'">'+label+'</button>').join('')+'</div></div><p class="mg-label" id="tal-mode-heading">Time control</p><div class="mg-mode-list" role="menu" aria-label="Time control">'+MODE_NAMES.map(name => '<button class="mg-mode-row" type="button" data-mode="'+name+'" role="menuitemradio" aria-checked="false"><span class="mg-mode-name">'+MODE_COPY[name][0]+'</span><span class="mg-mode-copy">'+MODE_COPY[name][1]+'</span><span class="mg-mode-check">'+checkIcon+'</span></button>').join('')+'</div><p class="mg-profile-note" hidden>Mode switching is unavailable on this connection.</p><div class="mg-guide-section"><p class="mg-label">Move guide</p><div class="mg-guide-options" role="group" aria-label="Arrow appearance">'+[['subtle','Subtle'],['standard','Standard'],['off','Off']].map(([value,label]) => '<button class="mg-guide-option" type="button" data-guide="'+value+'" aria-pressed="false">'+label+'</button>').join('')+'</div></div><div class="mg-menu-footer"><span class="mg-meta"><span class="mg-side">Ready</span><span class="mg-meta-rule">·</span><span class="mg-ev">Tal</span></span><button class="mg-close" type="button">'+icon('m6 6 8 8M14 6l-8 8')+'Close</button></div>';
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('class','mg-arrows'); svg.setAttribute('aria-hidden','true');
  document.body.appendChild(svg); document.body.appendChild(notch); document.body.appendChild(menu);

  const dot = notch.querySelector('.mg-dot');
  const sideEl = menu.querySelector('.mg-side');
  const evEl = menu.querySelector('.mg-ev');
  const mvEl = notch.querySelector('.mg-mv');
  const modeEl = notch.querySelector('.mg-mode');
  const modeLabel = notch.querySelector('.mg-mode-label');
  const guideToggle = notch.querySelector('.mg-guide-toggle');
  const modeRows = Array.from(menu.querySelectorAll('[data-mode]'));
  const guideOptions = Array.from(menu.querySelectorAll('[data-guide]'));
  let sideOverride='auto', detectedSide=null;
  function playerSide(board) {
    if (sideOverride!=='auto') return sideOverride;
    if (!/^\/(?:play(?:\/|$)|game\/(?:live\/)?\d+|live(?:\/|$))/.test(location.pathname)) return null;
    for (const attr of ['data-player-color','player-color']) {
      let value='';try { value=String(board.getAttribute(attr) || '').toLowerCase(); } catch (_) {}
      if (value==='white' || value==='w') return detectedSide='w';
      if (value==='black' || value==='b') return detectedSide='b';
    }
    // Do not latch the initial unflipped loading state as White forever.
    detectedSide=isFlipped(board) ? 'b' : 'w';
    return detectedSide;
  }
  for (const button of menu.querySelectorAll('[data-side]')) button.onclick=()=>{
    sideOverride=button.getAttribute('data-side');detectedSide=null;visualPlan=null;
    for (const b of menu.querySelectorAll('[data-side]')) b.setAttribute('aria-pressed',String(b===button));
    invalidate();tick();
  };
  let autoMode=true;
  function modeFromControl(text) {
    text=String(text || '').trim().toLowerCase();
    if (MODE_NAMES.includes(text)) return text;
    const pair=/^(\d+(?:\.\d+)?)\s*[+|]\s*(\d+)$/.exec(text);
    const minutes=/^(\d+(?:\.\d+)?)\s*(?:min|minutes?)$/.exec(text);
    if (!pair && !minutes) return null;
    const seconds=Number((pair || minutes)[1])*60+(pair ? Number(pair[2])*40 : 0);
    if (!(seconds>0) || seconds>86400) return null;
    return seconds<180 ? 'bullet' : seconds<600 ? 'blitz' : 'rapid';
  }
  function detectMode(board) {
    for (const attr of ['data-time-control-type','data-game-type']) {
      let v;try { v=board.getAttribute(attr); } catch (_) {}
      if (v && MODE_NAMES.includes(String(v).toLowerCase())) return String(v).toLowerCase();
    }
    if (typeof document.querySelector!=='function') return null;
    const node=document.querySelector('[data-cy="game-time-control"], [data-cy="time-control"], .game-time-control, .time-control');
    if (!node) return null;
    return modeFromControl(node.textContent);
  }
  const autoButton=document.createElement('button');autoButton.type='button';
  autoButton.className='mg-mode-row';autoButton.textContent='Auto time control';
  autoButton.setAttribute('aria-pressed','true');menu.querySelector('.mg-mode-list').appendChild(autoButton);
  autoButton.onclick=()=>{autoMode=true;autoButton.setAttribute('aria-pressed','true');invalidate();tick();};
  let supportedModes = null;

  function refreshControls() {
    modeLabel.textContent = MODE_COPY[mode][0]; modeEl.value = mode;
    modeEl.setAttribute('aria-label',(autoMode ? 'Auto time control: ' : 'Manual time control: ')+MODE_COPY[mode][0]);
    for (const row of modeRows) {
      const selected = row.getAttribute('data-mode') === mode;
      row.setAttribute('aria-checked',String(selected)); row.tabIndex = selected ? 0 : -1;
      row.disabled = supportedModes !== null && !supportedModes.includes(row.getAttribute('data-mode'));
    }
    for (const option of guideOptions) option.setAttribute('aria-pressed',String(option.getAttribute('data-guide') === arrowStyle));
    guideToggle.setAttribute('aria-pressed',String(showArrow));
    guideToggle.setAttribute('aria-label',showArrow ? 'Hide move guide' : 'Show move guide');
    guideToggle.title = showArrow ? 'Hide move guide' : 'Show move guide';
  }
  function closeMenu(restoreFocus=false) {
    menu.hidden = true; modeEl.setAttribute('aria-expanded','false');
    if (restoreFocus) modeEl.focus({preventScroll:true});
  }
  function toggleMenu() {
    const opening = menu.hidden;
    menu.hidden = !opening; modeEl.setAttribute('aria-expanded',String(opening));
    if (opening) {
      const row = modeRows.find(row => row.getAttribute('data-mode') === mode && !row.disabled);
      if (row) row.focus({preventScroll:true});
    }
  }
  function setMode(value) {
    if (!MODE_NAMES.includes(value) || (supportedModes !== null && !supportedModes.includes(value))) return;
    const changed = mode !== value;
    mode = value;autoMode=false;autoButton.setAttribute('aria-pressed','false');
    try { localStorage.setItem('tal10-mode',mode); } catch (_) {}
    refreshControls(); closeMenu(true);
    if (changed) { invalidate(); tick(); }
  }
  function setArrowStyle(value) {
    if (!['subtle','standard','off'].includes(value)) return;
    arrowStyle = value; showArrow = value !== 'off';
    if (showArrow) lastVisibleStyle = value;
    try { localStorage.setItem('tal10-arrow-style',value); } catch (_) {}
    refreshControls(); draw();
  }
  function setSupportedModes(profiles) {
    supportedModes = profiles ? MODE_NAMES.filter(name => profiles[name]) : [];
    menu.querySelector('.mg-profile-note').hidden = supportedModes.length > 0;
    refreshControls();
  }
  function onOutsidePointer(event) {
    if (!notch.contains(event.target) && !menu.contains(event.target)) closeMenu();
  }
  function onControlKey(event) {
    if (menu.hidden) return;
    if (event.key === 'Escape') { event.preventDefault(); closeMenu(true); return; }
    if (!modeRows.includes(document.activeElement) || !['ArrowDown','ArrowUp','ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
    const rows = modeRows.filter(row => !row.disabled);
    if (!rows.length) return;
    const index = rows.indexOf(document.activeElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? rows.length-1
      : (index + (['ArrowDown','ArrowRight'].includes(event.key) ? 1 : -1) + rows.length)%rows.length;
    event.preventDefault(); rows[next].focus({preventScroll:true});
  }
  modeEl.onclick = toggleMenu;
  for (const row of modeRows) row.onclick = () => setMode(row.getAttribute('data-mode'));
  for (const option of guideOptions) option.onclick = () => setArrowStyle(option.getAttribute('data-guide'));
  guideToggle.onclick = () => setArrowStyle(showArrow ? 'off' : lastVisibleStyle);
  menu.querySelector('.mg-close').onclick = () => dispose();
  document.addEventListener('pointerdown',onOutsidePointer,true);
  document.addEventListener('keydown',onControlKey,true);
  refreshControls();

  function fileOf(i) { return i % 8; }
  function rankNum(i) { return 8 - Math.floor(i / 8); }
  function nameOf(i) { return FILES[fileOf(i)] + rankNum(i); }

  function parseFen(fen) {
    const parts = fen.trim().split(/\s+/);
    const sq = Array(64).fill(null);
    let i = 0;
    for (const ch of parts[0]) {
      if (ch === '/') continue;
      if (ch >= '1' && ch <= '8') i += +ch;
      else sq[i++] = ch;
    }
    return { sq, turn: parts[1] || 'w', castle: parts[2] || '-', ep: parts[3] && parts[3] !== '-' ? parts[3] : null };
  }

  function attacked(sq, target, byWhite) {
    const enemyPawn = byWhite ? 'P' : 'p';
    const pawnDir = byWhite ? 8 : -8;
    for (const df of [-1, 1]) {
      const from = target + pawnDir + df;
      if (from < 0 || from > 63) continue;
      if (Math.abs(fileOf(from) - fileOf(target)) !== 1) continue;
      if (sq[from] === enemyPawn) return true;
    }
    const knight = byWhite ? 'N' : 'n';
    for (const d of [-17, -15, -10, -6, 6, 10, 15, 17]) {
      const j = target + d;
      if (j < 0 || j > 63) continue;
      const df = Math.abs(fileOf(j) - fileOf(target));
      const dr = Math.abs(Math.floor(j / 8) - Math.floor(target / 8));
      if (((df === 1 && dr === 2) || (df === 2 && dr === 1)) && sq[j] === knight) return true;
    }
    const king = byWhite ? 'K' : 'k';
    for (let df = -1; df <= 1; df++) {
      for (let dr = -1; dr <= 1; dr++) {
        if (!df && !dr) continue;
        const f = fileOf(target) + df;
        const r = Math.floor(target / 8) + dr;
        if (f < 0 || f > 7 || r < 0 || r > 7) continue;
        if (sq[r * 8 + f] === king) return true;
      }
    }
    const rays = [
      [-1, 0, byWhite ? 'RQ' : 'rq'],
      [1, 0, byWhite ? 'RQ' : 'rq'],
      [0, -1, byWhite ? 'RQ' : 'rq'],
      [0, 1, byWhite ? 'RQ' : 'rq'],
      [-1, -1, byWhite ? 'BQ' : 'bq'],
      [1, -1, byWhite ? 'BQ' : 'bq'],
      [-1, 1, byWhite ? 'BQ' : 'bq'],
      [1, 1, byWhite ? 'BQ' : 'bq']
    ];
    for (const [df, dr, ok] of rays) {
      let f = fileOf(target) + df;
      let r = Math.floor(target / 8) + dr;
      while (f >= 0 && f <= 7 && r >= 0 && r <= 7) {
        const p = sq[r * 8 + f];
        if (p) {
          if (ok.includes(p)) return true;
          break;
        }
        f += df;
        r += dr;
      }
    }
    return false;
  }

  function kingIndex(sq, white) {
    const k = white ? 'K' : 'k';
    return sq.indexOf(k);
  }

  function afterMoveSquares(pos, m) {
    const white = pos.turn === 'w', next = pos.sq.slice(), piece = next[m.from];
    next[m.from] = null;
    if (m.ep) next[m.to + (white ? 8 : -8)] = null;
    next[m.to] = m.promo ? (white ? m.promo : m.promo.toLowerCase()) : piece;
    if (m.castle) {
      const rookFrom = white ? (m.castle === 'K' ? 63 : 56) : (m.castle === 'K' ? 7 : 0);
      next[m.to + (m.castle === 'K' ? -1 : 1)] = next[rookFrom];
      next[rookFrom] = null;
    }
    return next;
  }

  function legalMoves(pos) {
    const white = pos.turn === 'w';
    const moves = [];
    const add = (m) => {
      if (pos.sq[m.to] && pos.sq[m.to].toLowerCase() === 'k') return;
      const next = afterMoveSquares(pos, m);
      const k = kingIndex(next, white);
      if (k >= 0 && !attacked(next, k, !white)) moves.push(m);
    };

    for (let i = 0; i < 64; i++) {
      const p = pos.sq[i];
      if (!p || (p === p.toUpperCase()) !== white) continue;
      const kind = p.toLowerCase();
      const f = fileOf(i);
      const r = Math.floor(i / 8);

      if (kind === 'p') {
        const dir = white ? -1 : 1;
        const nr = r + dir;
        const one = nr * 8 + f;
        const promo = nr === 0 || nr === 7;
        if (nr >= 0 && nr <= 7 && !pos.sq[one]) {
          if (promo) 'QRBN'.split('').forEach((q) => add({ from: i, to: one, promo: q }));
          else add({ from: i, to: one });
          const start = white ? 6 : 1;
          const two = (r + dir * 2) * 8 + f;
          if (r === start && !pos.sq[two]) add({ from: i, to: two });
        }
        for (const df of [-1, 1]) {
          const cf = f + df;
          if (cf < 0 || cf > 7 || nr < 0 || nr > 7) continue;
          const to = nr * 8 + cf;
          const ep = pos.ep && nameOf(to) === pos.ep && !pos.sq[to]
            && pos.sq[to + (white ? 8 : -8)] === (white ? 'p' : 'P');
          if ((pos.sq[to] && (pos.sq[to] === pos.sq[to].toUpperCase()) !== white) || ep) {
            if (promo) 'QRBN'.split('').forEach((q) => add({ from: i, to, promo: q, ep }));
            else add({ from: i, to, ep });
          }
        }
      } else if (kind === 'n') {
        for (const d of [-17, -15, -10, -6, 6, 10, 15, 17]) {
          const j = i + d;
          if (j < 0 || j > 63) continue;
          const df = Math.abs(fileOf(j) - f);
          const dr = Math.abs(Math.floor(j / 8) - r);
          if (!((df === 1 && dr === 2) || (df === 2 && dr === 1))) continue;
          if (!pos.sq[j] || (pos.sq[j] === pos.sq[j].toUpperCase()) !== white) add({ from: i, to: j });
        }
      } else if (kind === 'k') {
        for (let df = -1; df <= 1; df++) {
          for (let dr = -1; dr <= 1; dr++) {
            if (!df && !dr) continue;
            const nf = f + df, nr = r + dr;
            if (nf < 0 || nf > 7 || nr < 0 || nr > 7) continue;
            const j = nr * 8 + nf;
            if (!pos.sq[j] || (pos.sq[j] === pos.sq[j].toUpperCase()) !== white) add({ from: i, to: j });
          }
        }
        const rights = pos.castle || '';
        const home = white ? 60 : 4;
        if (i === home && !attacked(pos.sq, i, !white)) {
          const kSide = white ? 'K' : 'k';
          const qSide = white ? 'Q' : 'q';
          if (rights.includes(kSide) && pos.sq[white ? 63 : 7] === (white ? 'R' : 'r') && !pos.sq[i + 1] && !pos.sq[i + 2]
              && !attacked(pos.sq, i + 1, !white) && !attacked(pos.sq, i + 2, !white)) {
            add({ from: i, to: i + 2, castle: 'K' });
          }
          if (rights.includes(qSide) && pos.sq[white ? 56 : 0] === (white ? 'R' : 'r') && !pos.sq[i - 1] && !pos.sq[i - 2] && !pos.sq[i - 3]
              && !attacked(pos.sq, i - 1, !white) && !attacked(pos.sq, i - 2, !white)) {
            add({ from: i, to: i - 2, castle: 'Q' });
          }
        }
      } else {
        const dirs = kind === 'b' ? [[1, 1], [1, -1], [-1, 1], [-1, -1]]
          : kind === 'r' ? [[1, 0], [-1, 0], [0, 1], [0, -1]]
          : [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];
        for (const [df, dr] of dirs) {
          let nf = f + df, nr = r + dr;
          while (nf >= 0 && nf <= 7 && nr >= 0 && nr <= 7) {
            const j = nr * 8 + nf;
            if (!pos.sq[j]) add({ from: i, to: j });
            else {
              if ((pos.sq[j] === pos.sq[j].toUpperCase()) !== white) add({ from: i, to: j });
              break;
            }
            nf += df;
            nr += dr;
          }
        }
      }
    }
    return moves;
  }

  function sanOf(pos, m, all) {
    if (m.castle === 'K') return 'O-O';
    if (m.castle === 'Q') return 'O-O-O';
    const piece = pos.sq[m.from];
    const pawn = piece.toLowerCase() === 'p';
    const capture = !!pos.sq[m.to] || m.ep;
    let s = '';
    if (!pawn) {
      s += piece.toUpperCase();
      const mates = all.filter((o) => o !== m && pos.sq[o.from] && pos.sq[o.from].toLowerCase() === piece.toLowerCase() && o.to === m.to && (o.promo || '') === (m.promo || ''));
      if (mates.length) {
        const sameFile = mates.some((o) => fileOf(o.from) === fileOf(m.from));
        const sameRank = mates.some((o) => Math.floor(o.from / 8) === Math.floor(m.from / 8));
        if (!sameFile) s += FILES[fileOf(m.from)];
        else if (!sameRank) s += String(rankNum(m.from));
        else s += FILES[fileOf(m.from)] + rankNum(m.from);
      }
    } else if (capture) s += FILES[fileOf(m.from)];
    if (capture) s += 'x';
    s += nameOf(m.to);
    if (m.promo) s += '=' + m.promo.toUpperCase();
    return s;
  }

  function normSan(s) {
    return String(s || '').replace(/[+#?!]/g, '').replace(/0-0-0/g, 'O-O-O').replace(/0-0/g, 'O-O').trim();
  }

  function resolve(fen, san) {
    try {
      const pos = parseFen(fen);
      const all = legalMoves(pos);
      const want = normSan(san);
      for (const m of all) if (sanOf(pos, m, all) === want) return m;
    } catch (e) {}
    return null;
  }

  function resolveUci(fen, uci) {
    try {
      const u = String(uci || '').toLowerCase();
      if (u.length < 4) return null;
      const fromSq = u.slice(0, 2);
      const toSq = u.slice(2, 4);
      const promo = u[4] ? u[4].toUpperCase() : null;
      const pos = parseFen(fen);
      const all = legalMoves(pos);
      for (const m of all) {
        if (nameOf(m.from) === fromSq && nameOf(m.to) === toSq) {
          if (promo) {
            if (m.promo && m.promo.toUpperCase() === promo) return m;
          } else if (!m.promo) return m;
        }
      }
    } catch (e) {}
    return null;
  }

  function findBoard() {
    let best = null, area = 0;
    for (const n of document.querySelectorAll('wc-chess-board, chess-board')) {
      const r = n.getBoundingClientRect();
      const a = r.width * r.height;
      if (r.width > 120 && a > area) { best = n; area = a; }
    }
    return best;
  }

  function isFlipped(board) {
    if (!board) return false;
    if (board.classList.contains('flipped')) return true;
    if (String(board.getAttribute('flipped')) === 'true') return true;
    const o = String(board.getAttribute('orientation') || board.orientation || '').toLowerCase();
    return o === 'black' || o === 'b';
  }

  function validFen(value) {
    if (typeof value !== 'string') return false;
    const p = value.trim().split(/\s+/);
    if (p.length !== 6 || !/^[wb]$/.test(p[1]) || !/^(?:-|K?Q?k?q?)$/.test(p[2])
        || !/^(?:-|[a-h][36])$/.test(p[3]) || !/^\d+$/.test(p[4])
        || !/^[1-9]\d*$/.test(p[5])) return false;
    const ranks = p[0].split('/');
    return ranks.length === 8 && ranks.every((r) => /^[prnbqkPRNBQK1-8]+$/.test(r)
      && [...r].reduce((n, c) => n + (/[1-8]/.test(c) ? Number(c) : 1), 0) === 8)
      && (p[0].match(/K/g) || []).length === 1 && (p[0].match(/k/g) || []).length === 1;
  }

  function canonicalFen(fen) {
    const p = fen.trim().split(/\s+/);
    if (p[3] !== '-' && !legalMoves(parseFen(fen)).some((m) => m.ep)) p[3] = '-';
    return p.join(' ');
  }

  function advanceFen(fen, move) {
    const pos = parseFen(fen), white = pos.turn === 'w';
    const piece = pos.sq[move.from], captured = pos.sq[move.to];
    const next = afterMoveSquares(pos, move);
    let rights = pos.castle.replace('-', '');
    if (piece === 'K') rights = rights.replace(/[KQ]/g, '');
    if (piece === 'k') rights = rights.replace(/[kq]/g, '');
    for (const [square, right] of [[63, 'K'], [56, 'Q'], [7, 'k'], [0, 'q']]) {
      if (move.from === square || move.to === square) rights = rights.replace(right, '');
    }
    const rows = [];
    for (let r = 0; r < 8; r++) {
      let text = '', empty = 0;
      for (let f = 0; f < 8; f++) {
        const p = next[8*r+f];
        if (!p) empty++;
        else { if (empty) text += empty; empty = 0; text += p; }
      }
      rows.push(text + (empty || ''));
    }
    const fields = fen.split(/\s+/);
    const ep = piece.toLowerCase() === 'p' && Math.abs(move.from-move.to) === 16
      ? nameOf((move.from+move.to)/2) : '-';
    const half = piece.toLowerCase() === 'p' || captured || move.ep ? 0 : Number(fields[4])+1;
    return canonicalFen(rows.join('/')+' '+(white ? 'b' : 'w')+' '+(rights || '-')+' '+ep+' '+half+' '+(Number(fields[5])+(white ? 0 : 1)));
  }

  let tracked = null;
  const snapshots = new Map();
  function remember(state) {
    tracked = state;
    snapshots.set(canonicalFen(state.fen), state);
    if (snapshots.size > 512) snapshots.delete(snapshots.keys().next().value);
    return state;
  }
  function uciOf(move) { return nameOf(move.from)+nameOf(move.to)+(move.promo || '').toLowerCase(); }

  function playableFen(fen) {
    if (!validFen(fen)) return false;
    const p = parseFen(fen), white = p.turn === 'w';
    const wk = kingIndex(p.sq, true), bk = kingIndex(p.sq, false);
    if (Math.max(Math.abs(fileOf(wk)-fileOf(bk)), Math.abs(rankNum(wk)-rankNum(bk))) <= 1) return false;
    if ([...p.sq.slice(0,8), ...p.sq.slice(56)].some(c => c && c.toLowerCase() === 'p')) return false;
    if (attacked(p.sq, white ? bk : wk, white)) return false;
    for (const [right, king, rook, square] of [['K','K','R',63],['Q','K','R',56],['k','k','r',7],['q','k','r',0]]) {
      if (p.castle.includes(right) && (p.sq[square] !== rook || p.sq[king === 'K' ? 60 : 4] !== king)) return false;
    }
    for (const side of [true,false]) {
      const pieces = p.sq.filter(c => c && (c === c.toUpperCase()) === side);
      if (pieces.length > 16 || pieces.filter(c => c.toLowerCase() === 'p').length > 8) return false;
    }
    if (p.ep) {
      const ep = (8-Number(p.ep[1]))*8+FILES.indexOf(p.ep[0]);
      if (p.ep[1] !== (white ? '6' : '3') || p.sq[ep]
          || p.sq[ep+(white ? 8 : -8)] !== (white ? 'p' : 'P')) return false;
    }
    return true;
  }

  function localDrawMayApply(state, pos) {
    // Let the server adjudicate claims/automatic draws; never manufacture
    // an instant suggestion in an ambiguous terminal state.
    if (Number(state.fen.split(/\s+/)[4]) >= 100) return true;
    const material = pos.sq.filter(c => c && c.toLowerCase() !== 'k');
    if (!material.some(c => /[prq]/i.test(c))) {
      if (material.length <= 1) return true;
      if (material.every(c => c.toLowerCase() === 'b')) {
        const colors = new Set(pos.sq.flatMap((c,i) => c && c.toLowerCase() === 'b' ? [(fileOf(i)+rankNum(i))%2] : []));
        if (colors.size === 1) return true;
      }
    }
    // Castling/EP and full history matter for repetitions. Check the full
    // tracked prefix only when the game could already have five occurrences.
    if (state.moves.length >= 16 && Number(state.fen.split(/\s+/)[4]) >= 16) {
      const current = canonicalFen(state.fen).split(' ').slice(0,4).join(' ');
      let fen = state.rootFen, count = 0;
      if (canonicalFen(fen).split(' ').slice(0,4).join(' ') === current) count++;
      for (const uci of state.moves) {
        const m = resolveUci(fen, uci);
        if (!m) return true;
        fen = advanceFen(fen,m);
        if (fen.split(' ').slice(0,4).join(' ') === current && ++count >= 5) return true;
      }
    }
    return false;
  }

  function localBookMove(state, all) {
    if (Number(state.fen.split(/\s+/)[5]) > 12) return null;
    const key = canonicalFen(state.fen).split(' ').slice(0,4).join(' ');
    const entries = LOCAL_BOOK[key];
    if (!entries) return null;
    const legal = new Set(all.map(uciOf));
    const usable = entries.filter(([u,n]) => legal.has(u) && Number.isFinite(n) && n > 0);
    if (!usable.length) return null;
    const options = usable.sort((a,b) => a[0].localeCompare(b[0]));
    if (!state.repertoire_seed) return options.slice().sort((a,b) => b[1]-a[1] || a[0].localeCompare(b[0]))[0][0];
    // Stable weighted sampling from historical counts. It is reproducible
    // for the same causal history and does not change on every tick.
    const text = state.rootFen+'|'+state.moves.join(' ')+'|'+key+'|'+state.repertoire_seed;
    let hash = 2166136261;
    for (let i=0;i<text.length;i++) hash = Math.imul(hash^text.charCodeAt(i),16777619) >>> 0;
    const weights = options.map(e => e[1]), total = weights.reduce((a,b) => a+b,0);
    let point = ((hash+.5)/4294967296)*total;
    for (let i=0;i<options.length;i++) {
      point -= weights[i];
      if (point <= 0) return options[i][0];
    }
    return options.at(-1)[0];
  }

  function localFastResult(state) {
    if (!playableFen(state.fen)) return null;
    const pos = parseFen(state.fen), all = legalMoves(pos);
    if (localDrawMayApply(state,pos)) return null;
    let move = null, source = null;
    if (all.length === 0) source = 'END';
    else if (all.length === 1) { move = all[0]; source = 'FORCED_LOCAL'; }
    else {
      const book = localBookMove(state,all);
      if (book) { move = all.find(m => uciOf(m) === book); source = 'BOOK_TAL_LOCAL'; }
      else {
        const mates = all.filter(m => {
          const next = {sq:afterMoveSquares(pos,m),turn:pos.turn === 'w' ? 'b' : 'w',castle:'-',ep:null};
          return attacked(next.sq,kingIndex(next.sq,next.turn === 'w'),pos.turn === 'w')
            && legalMoves(parseFen(advanceFen(state.fen,m))).length === 0;
        });
        if (mates.length) { move = mates.sort((a,b) => uciOf(a).localeCompare(uciOf(b)))[0]; source = 'MATE_IN_ONE_LOCAL'; }
      }
    }
    if (!source) return null;
    return {ok:true,fen:state.fen,uci:move ? uciOf(move) : null,
      best:move ? sanOf(pos,move,all)+(source === 'MATE_IN_ONE_LOCAL' ? '#' : '') : null,
      source,api_version:'13.0.0-local',time_control:mode,history_plies:state.moves.length};
  }
  function transition(target, exact) {
    if (!tracked) return null;
    const matches = [];
    for (const move of legalMoves(parseFen(tracked.fen))) {
      const fen = advanceFen(tracked.fen, move);
      if ((exact ? canonicalFen(fen) : fen.split(' ')[0]) === target) matches.push({move, fen});
    }
    if (matches.length !== 1) return null;
    const {move, fen} = matches[0];
    return remember({rootFen: tracked.rootFen, moves: [...tracked.moves, uciOf(move)], fen});
  }
  function trackDirect(fen) {
    fen = canonicalFen(fen);
    if (tracked && canonicalFen(tracked.fen) === fen) return tracked;
    if (snapshots.has(fen)) return remember(snapshots.get(fen));
    return transition(fen, true) || remember({rootFen: fen, moves: [], fen});
  }
  function readPosition() {
    const board = findBoard();
    if (!board) return null;
    const providers = [];
    for (const property of ['game', 'chessboard']) {
      try { const provider = board[property]; if (provider) providers.push(provider); } catch (_) {}
    }
    providers.push(board);
    for (const provider of providers) {
      if (!provider) continue;
      for (const name of ['getFEN', 'getFen', 'fen']) {
        try {
          const candidate = typeof provider[name] === 'function' ? provider[name]() : provider[name];
          if (validFen(candidate)) return trackDirect(candidate.trim());
        } catch (_) {}
      }
    }
    const attribute = board.getAttribute('fen');
    if (validFen(attribute)) return trackDirect(attribute.trim());
    const PIECE = {wp:'P',wn:'N',wb:'B',wr:'R',wq:'Q',wk:'K',bp:'p',bn:'n',bb:'b',br:'r',bq:'q',bk:'k'};
    const grid = Array(64).fill(null);
    let collision = false;
    for (const root of rootsOf(board)) for (const el of root.querySelectorAll('.piece')) {
      const cls = typeof el.className === 'string' ? el.className : (el.className.baseVal || '');
      const square = cls.match(/(?:^|\s)square-([1-8])([1-8])(?:\s|$)/);
      const token = cls.split(/\s+/).find((c) => PIECE[c]);
      if (!square || !token) continue;
      const index = (8-Number(square[2]))*8+Number(square[1])-1;
      if (grid[index] && grid[index] !== PIECE[token]) collision = true;
      grid[index] = PIECE[token];
    }
    if (collision || grid.filter((p) => p === 'K').length !== 1 || grid.filter((p) => p === 'k').length !== 1) return null;
    const placement = Array.from({length:8}, (_, r) => {
      let text = '', empty = 0;
      for (const p of grid.slice(8*r,8*r+8)) {
        if (!p) empty++; else { if (empty) text += empty; empty = 0; text += p; }
      }
      return text+(empty || '');
    }).join('/');
    if (tracked && tracked.fen.split(' ')[0] === placement) return tracked;
    const advanced = transition(placement, false);
    if (advanced) return advanced;
    const known = [...snapshots.values()].filter((p) => p.fen.split(' ')[0] === placement);
    if (known.length === 1) return remember(known[0]);
    if (placement === START_FEN.split(' ')[0]) return trackDirect(START_FEN);
    // Piece placement cannot recover castling, en passant, counters, or history.
    return null;
  }

  function rootsOf(board) {
    const roots = [board];
    if (board.shadowRoot) roots.push(board.shadowRoot);
    return roots;
  }

  function placeSvg() {
    const w = window.innerWidth, h = window.innerHeight;
    svg.style.display = 'block';
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('width', w);
    svg.setAttribute('height', h);
  }

  function squareSize(board) {
    for (const root of rootsOf(board)) {
      const piece = root.querySelector('.piece');
      if (!piece) continue;
      const r = piece.getBoundingClientRect();
      if (r.width > 8) return r.width;
    }
    const r = board.getBoundingClientRect();
    return Math.min(r.width, r.height) / 8;
  }

  function centerOf(board, sqIndex, flipped) {
    const file = fileOf(sqIndex);
    const rank = rankNum(sqIndex);
    const want = '.piece.square-' + (file + 1) + rank;
    for (const root of rootsOf(board)) {
      const el = root.querySelector(want);
      if (el) {
        const r = el.getBoundingClientRect();
        if (r.width > 4) return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
      }
    }
    for (const root of rootsOf(board)) {
      const piece = root.querySelector('.piece');
      if (!piece) continue;
      const cls = typeof piece.className === 'string' ? piece.className : (piece.className.baseVal || '');
      const m = cls.match(/square-(\d)(\d)/);
      if (!m) continue;
      const r = piece.getBoundingClientRect();
      if (r.width < 8) continue;
      const dirX = flipped ? -1 : 1;
      const dirY = flipped ? 1 : -1;
      return {
        x: r.left + r.width / 2 + (file - (+m[1] - 1)) * r.width * dirX,
        y: r.top + r.height / 2 + (rank - +m[2]) * r.height * dirY
      };
    }
    const r = board.getBoundingClientRect();
    const side = Math.min(r.width, r.height);
    const sq = side / 8;
    const ox = r.left + (r.width - side) / 2;
    const oy = r.top + (r.height - side) / 2;
    const x = flipped ? 7 - file : file;
    const y = flipped ? rank - 1 : 8 - rank;
    return { x: ox + x * sq + sq / 2, y: oy + y * sq + sq / 2 };
  }

  function arrow(x1,y1,x2,y2,sq,tint,scale=1) {
    const dx=x2-x1,dy=y2-y1,len=Math.hypot(dx,dy);
    if (len < 1) return;
    const ux=dx/len,uy=dy/len,px=-uy,py=ux;
    const standard=arrowStyle === 'standard';
    const width=scale*Math.max(2.2,Math.min(standard ? 4.2 : 3.2,sq*(standard ? .085 : .065)));
    const head=scale*Math.max(7,Math.min(standard ? 13 : 10,sq*(standard ? .25 : .20)));
    const start=Math.min(sq*.25,len*.22),end=Math.min(sq*.24,len*.22);
    const sx=x1+ux*start,sy=y1+uy*start,tx=x2-ux*end,ty=y2-uy*end;
    const bx=tx-ux*head,by=ty-uy*head,wing=head*.55;
    const d='M'+sx.toFixed(2)+' '+sy.toFixed(2)+' L'+tx.toFixed(2)+' '+ty.toFixed(2)
      +' M'+(bx+px*wing).toFixed(2)+' '+(by+py*wing).toFixed(2)+' L'+tx.toFixed(2)+' '+ty.toFixed(2)
      +' L'+(bx-px*wing).toFixed(2)+' '+(by-py*wing).toFixed(2);
    const ns='http://www.w3.org/2000/svg';
    for (const [color,stroke,opacity] of [['#17231b',width+1.4,standard ? .3 : .2],[tint || '#f3f4f6',width,standard ? .94 : .76]]) {
      const path=document.createElementNS(ns,'path');
      path.setAttribute('d',d); path.setAttribute('fill','none'); path.setAttribute('stroke',color);
      path.setAttribute('stroke-width',stroke.toFixed(2)); path.setAttribute('stroke-opacity',String(opacity));
      path.setAttribute('stroke-linecap','round'); path.setAttribute('stroke-linejoin','round');
      if (tint==='#60a5fa' || tint==='#9ca3af') path.setAttribute('stroke-dasharray','5 4');
      svg.appendChild(path);
    }
  }

  let alternatives = [];
  let bestMove = null, moveTint = null, visualPlan = null, lastDrawKey = null;
  function draw() {
    if (!showArrow || !bestMove) {
      if (lastDrawKey !== null) svg.replaceChildren();
      lastDrawKey=null; return;
    }
    const board = findBoard();
    if (!board) return;
    const flipped = isFlipped(board);
    const a = centerOf(board, bestMove.from, flipped);
    const b = centerOf(board, bestMove.to, flipped);
    const size=squareSize(board);
    const expected=visualPlan && (visualPlan.stage==='waiting' || visualPlan.stage==='prepared') && visualPlan.kind==='conditional' ? resolveUci(visualPlan.afterOwnFen,visualPlan.expected) : null;
    const key=JSON.stringify([a.x,a.y,b.x,b.y,size,moveTint,arrowStyle,window.innerWidth,window.innerHeight,expected ? visualPlan.expected : null,alternatives.map(x=>x.uci)]);
    if (key===lastDrawKey) return;
    placeSvg();svg.replaceChildren();lastDrawKey=key;
    if (expected) {
      const x=centerOf(board,expected.from,flipped),y=centerOf(board,expected.to,flipped);
      arrow(x.x,x.y,y.x,y.y,size,'#9ca3af',.65);
    }
    for (const [i,option] of alternatives.entries()) {
      const x=centerOf(board,option.move.from,flipped),y=centerOf(board,option.move.to,flipped);
      arrow(x.x,x.y,y.x,y.y,size,'#cbd5e1',.65);
      const badge=document.createElementNS('http://www.w3.org/2000/svg','text');
      badge.setAttribute('x',y.x+size*.15);badge.setAttribute('y',y.y-size*.15);
      badge.setAttribute('fill','#fff');badge.setAttribute('stroke','#111');badge.setAttribute('stroke-width','2.5');
      badge.setAttribute('paint-order','stroke');badge.setAttribute('font-size',Math.max(11,size*.28));
      badge.setAttribute('font-family','system-ui');badge.setAttribute('font-weight','700');badge.textContent=String(i+2);svg.appendChild(badge);
    }
    if (visualPlan && visualPlan.stage==='prepared') {
      const x=centerOf(board,visualPlan.move.from,flipped),y=centerOf(board,visualPlan.move.to,flipped);
      arrow(x.x,x.y,y.x,y.y,size,visualPlan.kind==='premove' ? '#f87171' : '#60a5fa',.8);
    }
    arrow(a.x, a.y, b.x, b.y,size,moveTint);

  }

  function candidateMoves(data,fen) { return []; }
  function paint(data, fen) {
    alternatives=[];
    if (visualPlan && visualPlan.neural && visualPlan.stage==='confirmed') {
      if (canonicalFen(fen)===canonicalFen(visualPlan.futureFen) && data.uci===visualPlan.reply) data={...data,guide_state:'ready'};
      visualPlan=null;
    }
    if (data.guide_state) visualPlan=null;
    const side = (fen.split(/\s+/)[1] || 'w').toLowerCase();
    sideEl.textContent = side === 'b' ? 'Black' : 'White';
    const src = data.source || '';
    moveTint = data.guide_state==='premove' ? '#f87171' : data.guide_state==='ready' ? '#4ade80' : null;
    const policy = data.policy != null ? Number(data.policy) : null;
    evEl.textContent = src === 'END' ? 'Finished' : 'Play';
    evEl.title = src.includes('BOOK') ? 'Historical opening book' : src.includes('FORCED') ? 'Only legal move' : src.includes('MATE') ? 'Mate in one' : 'Tal move choice';
    if (src.startsWith('CONDITIONAL_')) {
      evEl.textContent = data.guide_state==='premove' ? 'Premove' : data.guide_state==='ready' ? 'Ready' : 'Play';
      evEl.title = data.guide_state==='premove' ? 'Red premove suggestion; never executed automatically.' : 'Expected reply, full history and legal move verified. Green means ready, not guaranteed best.';
    }
    const best = data.best || '';
    const uci = data.uci || '';
    mvEl.textContent = best || uci || (src === 'END' ? 'game over' : 'no move');
    if (alternatives.length) evEl.textContent='Play +'+alternatives.length;
    mvEl.title=alternatives.length ? 'Other options: '+alternatives.map(x=>sanOf(parseFen(fen),x.move,legalMoves(parseFen(fen)))).join(', ') : '';
    dot.className = 'mg-dot on';
    bestMove = null;
    if (uci) bestMove = resolveUci(fen, uci);
    if (!bestMove && best) bestMove = resolve(fen, best);
    draw();
  }

  function authHeaders() {
    const h = {};
    if (API_KEY) {
      h['X-API-Key'] = API_KEY;
      // A single authentication header is sufficient.
    }
    return h;
  }

  let last = '', inflight = null, busy = false, retryAt = 0, failures = 0;
  let capabilities = null;
  let currentBoard = null, pageKey = location.pathname;
  let gameSeed = null, boardContextNumber = 0;
  const gameSeeds = new Map();
  function gameContextKey(board) {
    const url = location.pathname.match(/\/(?:live|daily)\/(\d+)/);
    if (url) return 'game:'+url[1];
    for (const owner of [board && board.game,board && board.chessboard,board]) {
      if (!owner) continue;
      for (const name of ['gameId','game_id','id']) {
        let value;
        try { value = owner[name]; } catch (_) { continue; }
        if (name === 'id' && (owner === board || !/^\d{6,}$/.test(String(value)))) continue;
        if ((typeof value === 'string' || typeof value === 'number') && /^\d+$/.test(String(value))) return 'game:'+value;
      }
    }
    return location.pathname;
  }
  function seedForContext(key) {
    const stableId = /^game:\d+$/.test(key);
    const storageKey = 'tal10-repertoire:'+key;
    if (stableId) {
      try {
        const saved = sessionStorage.getItem(storageKey);
        if (saved && /^[a-f0-9]{32}$/.test(saved)) return saved;
      } catch (_) {}
    }
    if (gameSeeds.has(key)) return gameSeeds.get(key);
    const bytes = new Uint8Array(16);
    if (typeof crypto !== 'undefined' && crypto.getRandomValues) crypto.getRandomValues(bytes);
    else for (let i=0;i<bytes.length;i++) bytes[i]=Math.floor(Math.random()*256);
    const seed = Array.from(bytes,v => v.toString(16).padStart(2,'0')).join('');
    gameSeeds.set(key,seed);
    if (stableId) { try { sessionStorage.setItem(storageKey,seed); } catch (_) {} }
    return seed;
  }
  let boardObserver = null, queuedTick = null;
  const results = new Map();
  const conditionalReplies = new Map();
  let conditionalTimer = null;
  function stateKey(state) {
    return JSON.stringify([API,mode,canonicalFen(state.fen),canonicalFen(state.rootFen),state.moves,state.repertoire_seed]);
  }
  function prepareConditionalReplies(state, data) {
    if (!data.uci || !playableFen(state.fen)) return 0;
    const own = resolveUci(state.fen,data.uci);
    if (!own) return 0;
    const afterOwn = advanceFen(state.fen,own), deadline = Date.now()+12;
    const replies = legalMoves(parseFen(afterOwn));
    const forecast=localFastResult({...state,fen:afterOwn,moves:[...state.moves,data.uci]});
    visualPlan=null;
    let count = 0;
    const candidates=[];
    const ordered=forecast ? replies.slice().sort((a,b)=>Number(uciOf(b)===forecast.uci)-Number(uciOf(a)===forecast.uci)) : replies;
    for (const opponent of ordered) {
      if (Date.now() >= deadline) break;
      const opponentUci = uciOf(opponent);
      const future = {...state,fen:advanceFen(afterOwn,opponent),moves:[...state.moves,data.uci,opponentUci]};
      const fast = localFastResult(future);
      if (!fast || !fast.uci || !resolveUci(future.fen,fast.uci)) continue;
      conditionalReplies.set(stateKey(future), {mode,rootFen:future.rootFen,moves:future.moves,
        fen:future.fen,seed:future.repertoire_seed,
        data:{...fast,source:'CONDITIONAL_'+fast.source,expected_opponent_move:opponentUci}});
      if (conditionalReplies.size > 64) conditionalReplies.delete(conditionalReplies.keys().next().value);
      candidates.push({key:stateKey(future),opponentUci,future,fast});
      if (forecast && forecast.uci===opponentUci) {
        visualPlan={stage:'prepared',kind:'conditional',mode,seed:state.repertoire_seed,rootFen:state.rootFen,
          originFen:state.fen,afterOwnFen:afterOwn,originMoves:[...state.moves],own:data.uci,
          expected:opponentUci,expectedLabel:sanOf(parseFen(afterOwn),opponent,replies),futureFen:future.fen,reply:fast.uci,replyLabel:fast.best || fast.uci,move:resolveUci(future.fen,fast.uci)};
      }
      count++;
    }
    // Red premoves require the same fast reply for EVERY legal opponent move.
    // Partial enumeration or a missing local answer cannot certify a premove.
    const universal=replies.length>0 && candidates.length===replies.length
      && candidates.every(c => c.fast.uci===candidates[0].fast.uci);
    if (universal) {
      const c=candidates[0];
      visualPlan={stage:'prepared',kind:'premove',mode,seed:state.repertoire_seed,
        rootFen:state.rootFen,originFen:state.fen,afterOwnFen:afterOwn,
        originMoves:[...state.moves],own:data.uci,expected:null,
        reply:c.fast.uci,replyLabel:c.fast.best || c.fast.uci,move:resolveUci(c.future.fen,c.fast.uci)};
      for (const c of candidates) conditionalReplies.get(c.key).data.guide_state='premove';
    } else if (visualPlan) {
      const selected=candidates.find(c => c.opponentUci===visualPlan.expected);
      conditionalReplies.get(selected.key).data.guide_state='ready';
    }
    if (!visualPlan) for (const plan of (data.search && data.search.continuations || [])) {
      if (plan.after_move!==data.uci) continue;
      const opponent=resolveUci(afterOwn,plan.opponent);if (!opponent) continue;
      const fen=advanceFen(afterOwn,opponent);if (canonicalFen(fen)!==canonicalFen(plan.fen)) continue;
      const move=resolveUci(fen,plan.reply);if (!move) continue;
      visualPlan={stage:'prepared',kind:'conditional',neural:true,mode,seed:state.repertoire_seed,rootFen:state.rootFen,originFen:state.fen,afterOwnFen:afterOwn,originMoves:[...state.moves],own:data.uci,expected:plan.opponent,expectedLabel:sanOf(parseFen(afterOwn),opponent,replies),futureFen:fen,reply:plan.reply,replyLabel:sanOf(parseFen(fen),move,legalMoves(parseFen(fen))),move};break;
    }
    draw();
    return count;
  }
  function conditionalReply(state) {
    for (const [key, plan] of conditionalReplies) {
      const shared = Math.min(state.moves.length,plan.moves.length);
      if (plan.mode !== mode || plan.seed !== state.repertoire_seed || plan.rootFen !== state.rootFen
          || state.moves.length > plan.moves.length
          || state.moves.slice(0,shared).some((u,i) => u !== plan.moves[i])
          || (state.moves.length === plan.moves.length && canonicalFen(state.fen) !== canonicalFen(plan.fen))) {
        conditionalReplies.delete(key);
      }
    }
    const plan = conditionalReplies.get(stateKey(state));
    if (!plan || !resolveUci(state.fen,plan.data.uci)
        || localDrawMayApply(state,parseFen(state.fen))) return null;
    conditionalReplies.delete(stateKey(state));
    return plan.data;
  }
  function scheduleConditionalReplies(state,data,key) {
    if (conditionalTimer !== null) clearTimeout(conditionalTimer);
    conditionalTimer = setTimeout(() => {
      conditionalTimer = null;
      if (!disposed && last === key) prepareConditionalReplies(state,data);
    },0);
  }
  function preparedState(state) {
    const p=visualPlan;
    if (!p) return null;
    const same=p.mode===mode && p.seed===state.repertoire_seed && p.rootFen===state.rootFen;
    const prefix=JSON.stringify(state.moves.slice(0,p.originMoves.length))===JSON.stringify(p.originMoves);
    if (same && prefix && state.moves.length===p.originMoves.length && canonicalFen(state.fen)===canonicalFen(p.originFen)) { p.stage='prepared'; return 'prepared'; }
    if (same && prefix && state.moves.length===p.originMoves.length+1 && state.moves.at(-1)===p.own && canonicalFen(state.fen)===canonicalFen(p.afterOwnFen)) return 'waiting';
    if (same && prefix && p.neural && state.moves.length===p.originMoves.length+2 && state.moves.at(-2)===p.own && state.moves.at(-1)===p.expected && canonicalFen(state.fen)===canonicalFen(p.futureFen)) { p.stage='confirmed';return 'confirmed'; }
    visualPlan=null;return null;
  }
  function clearMove() { alternatives=[];bestMove = null; moveTint=null; lastDrawKey=null; svg.replaceChildren(); }
  function invalidate() {
    if (conditionalTimer !== null) clearTimeout(conditionalTimer);
    conditionalTimer = null;
    if (inflight) inflight.abort();
    inflight = null; busy = false; last = ''; retryAt = 0;
    clearMove();
  }
  async function getCapabilities(signal) {
    if (capabilities) return capabilities;
    const response = await fetch(API+'/health', {signal, cache:'no-store'});
    if (!response.ok) throw new Error('health '+response.status);
    capabilities = await response.json();
    return capabilities;
  }
  function readLiveClock(fen) {
    if (typeof document.querySelector !== "function") return null;
    // Require explicit side and increment metadata. Never infer them from mode
    // or board orientation; missing/ambiguous DOM means clock unavailable.
    const side = String(fen).split(' ')[1] === 'w' ? 'white' : 'black';
    const node = document.querySelector('.clock-'+side+' .clock-time-monospace, .clock-'+side+' .clock-time');
    if (!node) return null;
    const text = String(node.textContent || '').trim();
    const match = /^(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?$/.exec(text);
    if (!match || Number(match[3]) >= 60 || (match[1] && Number(match[2]) >= 60)) return null;
    const remaining = ((Number(match[1] || 0)*60+Number(match[2]))*60+Number(match[3]))*1000
      + Number((match[4] || '').padEnd(3,'0'));
    const control = document.querySelector('[data-increment-ms], [data-cy="time-control"], .time-control');
    if (!control) return null;
    const explicit = control.getAttribute('data-increment-ms');
    let increment;
    if (explicit !== null && /^\d+$/.test(explicit)) increment = Number(explicit);
    else {
      const tc = /^\s*\d+(?:\.\d+)?\s*[+|]\s*(\d+)\s*$/.exec(String(control.textContent || ''));
      if (!tc) return null;
      increment = Number(tc[1])*1000;
    }
    if (!Number.isFinite(remaining) || remaining < 0 || remaining > 86400000
        || !Number.isFinite(increment) || increment > 3600000) return null;
    return {remaining_ms:remaining, increment_ms:increment, age_ms:0};
  }

  async function analyze(state, requestKey) {
    if (inflight) inflight.abort();
    inflight = null; busy = false;
    const local = conditionalReply(state) || localFastResult(state);
    if (local) {
      results.set(requestKey,local);
      if (results.size > 128) results.delete(results.keys().next().value);
      retryAt = Infinity; failures = 0;
      notch.title = 'Tal · '+MODE_COPY[mode][0];
      paint(local,state.fen);
      scheduleConditionalReplies(state,local,requestKey);
      return;
    }
    const ctrl = new AbortController();
    inflight = ctrl; busy = true;
    clearMove();
    dot.className = 'mg-dot wait'; mvEl.textContent = 'Thinking';
    const initialClock = readLiveClock(state.fen);
    const requestLimit = initialClock ? Math.max(50,Math.min(120000,initialClock.remaining_ms-250)) : 25000;
    const timeout = setTimeout(() => ctrl.abort(), requestLimit);
    if (!API_KEY) {
      busy = false; inflight = null; clearTimeout(timeout);
      mvEl.textContent = 'Key needed'; dot.className = 'mg-dot'; retryAt = Infinity;
      return;
    }
    try {
      const health = await getCapabilities(ctrl.signal);
      if (inflight !== ctrl || disposed) return;
      const supportsModes = health.modes && health.modes[mode];
      setSupportedModes(health.modes);
      const options = {signal:ctrl.signal, headers:authHeaders(), cache:'no-store'};
      let url = API+'/analyze';
      if (supportsModes) {
        options.method = 'POST'; options.headers['Content-Type'] = 'application/json';
        const clock = readLiveClock(state.fen);
        options.body = JSON.stringify({fen:state.rootFen, moves:state.moves, expected_fen:state.fen, mode,repertoire_seed:state.repertoire_seed,...(clock ? {clock} : {})});
      } else {
        url += '?fen='+encodeURIComponent(state.fen);
      }
      const res = await fetch(url, options);
      if (inflight !== ctrl || disposed || last !== requestKey) return;
      if (!res.ok) {
        const err = new Error(res.status === 401 ? 'bad key' : res.status === 409 ? 'history mismatch' : 'API '+res.status);
        err.status = res.status; throw err;
      }
      const data = await res.json();
      if (inflight !== ctrl || disposed || last !== requestKey) return;
      if (data.fen && canonicalFen(data.fen) !== canonicalFen(state.fen)) throw new Error('position mismatch');
      results.set(requestKey, data);
      if (results.size > 128) results.delete(results.keys().next().value);
      failures = 0; retryAt = Infinity;
      notch.title = 'Tal · '+MODE_COPY[mode][0];
      paint(data, state.fen);
      scheduleConditionalReplies(state,data,requestKey);
    } catch (err) {
      if (inflight !== ctrl || disposed) return;
      clearMove();
      mvEl.textContent = err.name === 'AbortError' ? 'Timed out' : err.status === 401 ? 'Key needed' : err.status === 429 || err.status === 503 ? 'Busy' : /mismatch/.test(err.message) ? 'Position changed' : err.status ? 'Connection error' : 'Offline';
      dot.className = 'mg-dot';
      failures++;
      retryAt = err.status === 401 || err.status === 400 || err.status === 422 ? Infinity
        : Date.now()+Math.min(30000, 1500*2**Math.min(failures-1,4));
    } finally {
      clearTimeout(timeout);
      if (inflight === ctrl) { inflight = null; busy = false; }
    }
  }
  function queueTick() {
    if (disposed || queuedTick !== null) return;
    queuedTick = setTimeout(() => { queuedTick = null; tick(); },16);
  }
  function observeBoard(board) {
    if (boardObserver) boardObserver.disconnect();
    if (!board || typeof MutationObserver === 'undefined') return;
    boardObserver = new MutationObserver(queueTick);
    const options = {childList:true,subtree:true,attributes:true,attributeFilter:['class','fen','orientation','flipped']};
    boardObserver.observe(board,options);
    if (board.shadowRoot) boardObserver.observe(board.shadowRoot,options);
  }
  function tick() {
    if (disposed) return;
    const board = findBoard();
    const contextKey = gameContextKey(board);
    if (board !== currentBoard || contextKey !== pageKey) {
      invalidate(); tracked = null; snapshots.clear(); results.clear(); conditionalReplies.clear(); visualPlan=null;detectedSide=null;
      currentBoard = board; pageKey = contextKey;
      gameSeed = seedForContext(contextKey.startsWith('game:') ? contextKey : contextKey+':board:'+(++boardContextNumber));
      observeBoard(board);
    }
    if (autoMode && board) {
      const found=detectMode(board);
      if (found && found!==mode && (supportedModes===null || supportedModes.includes(found))) {
        mode=found;visualPlan=null;conditionalReplies.clear();invalidate();refreshControls();
      }
    }
    const position = readPosition();
    if (!position) {
      invalidate(); mvEl.textContent = board ? 'Waiting' : 'No board'; dot.className = 'mg-dot';
      return;
    }
    const state = {...position,repertoire_seed:gameSeed};
    const key = stateKey(state);
    const preparation=preparedState(state);
    if (preparation==='waiting') {
      if (key!==last) { invalidate();last=key; }
      visualPlan.stage='waiting';bestMove=visualPlan.move;
      moveTint=visualPlan.kind==='premove' ? '#f87171' : '#60a5fa';
      mvEl.textContent=visualPlan.replyLabel || visualPlan.reply;
      evEl.textContent=visualPlan.kind==='premove' ? 'Premove' : 'If '+(visualPlan.expectedLabel || visualPlan.expected);
      evEl.title=visualPlan.kind==='premove' ? 'Red premove suggestion; no automatic execution.'
        : 'Blue: prepared reply only if '+visualPlan.expected+' arrives. Green means verified.';
      draw();return;
    }
    const mine=playerSide(board);
    if (mine && state.fen.split(' ')[1]!==mine) {
      invalidate();last=key;sideEl.textContent='You: '+(mine==='w'?'White':'Black');
      mvEl.textContent='Opponent turn';evEl.textContent='Wait';return;
    }
    if (key !== last) {
      invalidate(); last = key;
      if (results.has(key)) {
        retryAt = Infinity; paint(results.get(key), state.fen);
        scheduleConditionalReplies(state,results.get(key),key);
      }
      else analyze(state, key);
    } else if (!busy && Date.now() >= retryAt) analyze(state, key);
    else draw();
  }
  function dispose() {
    if (disposed) return;
    disposed = true; invalidate(); clearInterval(timer); clearTimeout(firstTick);
    if (boardObserver) boardObserver.disconnect();
    if (queuedTick !== null) clearTimeout(queuedTick);
    window.removeEventListener('scroll', draw, true); window.removeEventListener('resize', draw);
    document.removeEventListener('pointerdown',onOutsidePointer,true);
    document.removeEventListener('keydown',onControlKey,true);
    notch.remove(); menu.remove(); svg.remove(); css.remove();
    if (window.__talOverlayDispose === dispose) delete window.__talOverlayDispose;
  }
  window.__talOverlayDispose = dispose;
  let lastPoll=-Infinity;
  function pollTick() {
    const now=Date.now();
    if (mode!=='bullet' && now-lastPoll<600) return;
    lastPoll=now;tick();
  }
  const timer = setInterval(pollTick, 100);
  const firstTick = setTimeout(tick, 0);
  window.addEventListener('scroll', draw, true);
  window.addEventListener('resize', draw);
})();
