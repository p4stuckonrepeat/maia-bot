// ==UserScript==
// @name         Tal v10
// @namespace    chess-overlay
// @version      10.0.1
// @description  Tal v10 analysis overlay with Bullet, Blitz, Rapid and Classical profiles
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

  const css = document.createElement('style');
  css.textContent = `
    .mg-notch {
      position: fixed;
      z-index: 2147483646;
      top: calc(env(safe-area-inset-top, 0px) + 6px);
      left: 50%;
      transform: translateX(-50%);
      height: 32px;
      max-width: 78vw;
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 0 4px 0 11px;
      border-radius: 999px;
      background: linear-gradient(180deg, rgba(48,48,52,0.55) 0%, rgba(14,14,16,0.78) 100%);
      color: #f5f5f7;
      border: 0.5px solid rgba(255,255,255,0.28);
      box-shadow:
        inset 0 1px 0 rgba(255,255,255,0.18),
        0 10px 28px rgba(0,0,0,0.32);
      backdrop-filter: saturate(160%) blur(22px);
      -webkit-backdrop-filter: saturate(160%) blur(22px);
      font: 600 13px/1 -apple-system, BlinkMacSystemFont, "SF Pro Text", system-ui, sans-serif;
      letter-spacing: -0.015em;
      -webkit-font-smoothing: antialiased;
      touch-action: manipulation;
    }
    .mg-dot {
      width: 7px; height: 7px; border-radius: 50%; background: #636366; flex: none;
      box-shadow: 0 0 0 3px rgba(255,255,255,0.04);
    }
    .mg-dot.on { background: #30d158; box-shadow: 0 0 0 3px rgba(48,209,88,0.16); }
    .mg-dot.wait { background: #ffd60a; box-shadow: 0 0 0 3px rgba(255,214,10,0.14); }
    .mg-ev {
      font-variant-numeric: tabular-nums;
      font-weight: 600;
      color: rgba(255,255,255,0.62);
      min-width: 2.2em;
    }
    .mg-ev.up { color: #b6f0c4; }
    .mg-ev.dn { color: #ffb4b0; }
    .mg-side {
      font-weight: 700;
      letter-spacing: 0.02em;
      color: rgba(255,255,255,0.9);
      min-width: 0.8em;
    }
    .mg-rule { width: 1px; height: 12px; background: rgba(255,255,255,0.16); flex: none; }
    .mg-mv {
      color: #fff;
      font-weight: 650;
      letter-spacing: -0.02em;
      white-space: nowrap;
    }
    .mg-x {
      width: 24px; height: 24px; margin-left: 2px;
      border: 0; border-radius: 50%;
      background: rgba(255,255,255,0.08);
      color: rgba(255,255,255,0.72);
      font: 500 15px/24px -apple-system, system-ui, sans-serif;
      padding: 0;
    }
    .mg-mode { max-width: 76px; color: #fff; background: #303034; border: 0; border-radius: 9px; padding: 4px; font: inherit; }
    .mg-mv { overflow: hidden; text-overflow: ellipsis; min-width: 0; }
    .mg-arrows { position: fixed; inset: 0; z-index: 2147483640; pointer-events: none; overflow: visible; }
  `;
  document.documentElement.appendChild(css);

  const notch = document.createElement('div');
  notch.className = 'mg-notch';
  notch.innerHTML = '<i class="mg-dot"></i><select class="mg-mode" aria-label="Calculation mode"><option value="bullet">Bullet</option><option value="blitz">Blitz</option><option value="rapid">Rapid</option><option value="classical">Classical</option></select><b class="mg-side">\u2014</b><b class="mg-ev">\u2014</b><i class="mg-rule"></i><b class="mg-mv">Tal v10</b><button class="mg-x" type="button">\u00d7</button>';
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'mg-arrows');
  document.body.appendChild(svg);
  document.body.appendChild(notch);

  const dot = notch.querySelector('.mg-dot');
  const sideEl = notch.querySelector('.mg-side');
  const evEl = notch.querySelector('.mg-ev');
  const mvEl = notch.querySelector('.mg-mv');
  let showArrow = true;
  const modeEl = notch.querySelector('.mg-mode');
  modeEl.value = mode;
  modeEl.addEventListener('click', (e) => e.stopPropagation());
  modeEl.addEventListener('change', (e) => {
    e.stopPropagation();
    mode = modeEl.value;
    try { localStorage.setItem('tal10-mode', mode); } catch (_) {}
    invalidate();
    tick();
  });

  notch.querySelector('.mg-x').onclick = (e) => {
    e.stopPropagation();
    dispose();
  };
  notch.addEventListener('click', () => {
    showArrow = !showArrow;
    draw();
  });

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
    const cutoff = Math.max(2,.12*Math.max(...usable.map(e => e[1])));
    const established = usable.filter(e => e[1] >= cutoff);
    const options = (established.length ? established : usable).sort((a,b) => a[0].localeCompare(b[0]));
    // Stable weighted sampling from historical counts. It is reproducible
    // for the same causal history and does not change on every tick.
    const text = state.rootFen+'|'+state.moves.join(' ')+'|'+key;
    let hash = 2166136261;
    for (let i=0;i<text.length;i++) hash = Math.imul(hash^text.charCodeAt(i),16777619) >>> 0;
    const weights = options.map(e => e[1]**.75), total = weights.reduce((a,b) => a+b,0);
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
      source,api_version:'10.0.1-local',time_control:mode,history_plies:state.moves.length};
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
    for (const provider of [board.game, board.chessboard, board]) {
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

  function arrow(x1, y1, x2, y2, sq) {
    const dx = x2 - x1, dy = y2 - y1;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len, uy = dy / len;
    const px = -uy, py = ux;
    const head = Math.min(sq * 0.34, Math.max(10, len * 0.38));
    const shaft = Math.max(2.5, sq * 0.085);
    const startPad = Math.min(sq * 0.32, len * 0.28);
    const tipPad = Math.min(sq * 0.06, 6);
    let sx = x1 + ux * startPad, sy = y1 + uy * startPad;
    const tx = x2 - ux * tipPad, ty = y2 - uy * tipPad;
    let bx = tx - ux * head, by = ty - uy * head;
    if ((bx - sx) * ux + (by - sy) * uy < shaft) {
      sx = bx - ux * shaft;
      sy = by - uy * shaft;
    }
    const ns = 'http://www.w3.org/2000/svg';
    const line = document.createElementNS(ns, 'line');
    line.setAttribute('x1', sx.toFixed(1));
    line.setAttribute('y1', sy.toFixed(1));
    line.setAttribute('x2', bx.toFixed(1));
    line.setAttribute('y2', by.toFixed(1));
    line.setAttribute('stroke', '#15781B');
    line.setAttribute('stroke-width', shaft.toFixed(2));
    line.setAttribute('stroke-linecap', 'round');
    line.setAttribute('opacity', '0.9');
    const wing = head * 0.48;
    const poly = document.createElementNS(ns, 'polygon');
    poly.setAttribute('points', [
      [tx, ty],
      [bx + px * wing, by + py * wing],
      [bx - px * wing, by - py * wing]
    ].map((p) => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' '));
    poly.setAttribute('fill', '#15781B');
    poly.setAttribute('opacity', '0.9');
    svg.appendChild(line);
    svg.appendChild(poly);
  }

  let bestMove = null;
  function draw() {
    placeSvg();
    svg.replaceChildren();
    if (!showArrow || !bestMove) return;
    const board = findBoard();
    if (!board) return;
    const flipped = isFlipped(board);
    const a = centerOf(board, bestMove.from, flipped);
    const b = centerOf(board, bestMove.to, flipped);
    arrow(a.x, a.y, b.x, b.y, squareSize(board));
  }

  function paint(data, fen) {
    const side = (fen.split(/\s+/)[1] || 'w').toLowerCase();
    sideEl.textContent = side === 'b' ? 'B' : 'W';
    const src = data.source || '';
    const policy = data.policy != null ? Number(data.policy) : null;
    const ev = policy != null && !Number.isNaN(policy)
      ? (policy >= 0.5 ? '\u2605' : policy.toFixed(2))
      : (src || '\u2014');
    evEl.textContent = src.includes('BOOK') ? 'BOOK' : src.includes('FORCED') ? 'FORCED' : src.includes('MATE') ? 'MATE' : src === 'END' ? 'END' : 'TAL';
    evEl.title = src+(policy != null ? ' · policy mass '+policy.toFixed(3) : '');
    evEl.className = 'mg-ev' + (src === 'TAL_MODEL' || src === 'TAL' || src === 'BOOK' ? ' up' : '');
    const best = data.best || '';
    const uci = data.uci || '';
    mvEl.textContent = best || uci || (src === 'END' ? 'game over' : 'no move');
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
  let boardObserver = null, queuedTick = null;
  const results = new Map();
  function clearMove() { bestMove = null; svg.replaceChildren(); }
  function invalidate() {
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
  async function analyze(state, requestKey) {
    if (inflight) inflight.abort();
    inflight = null; busy = false;
    const local = localFastResult(state);
    if (local) {
      results.set(requestKey,local);
      if (results.size > 128) results.delete(results.keys().next().value);
      retryAt = Infinity; failures = 0;
      notch.title = 'Local '+local.source+' · '+mode+' · no server request';
      paint(local,state.fen);
      return;
    }
    const ctrl = new AbortController();
    inflight = ctrl; busy = true;
    clearMove();
    dot.className = 'mg-dot wait'; mvEl.textContent = 'thinking';
    const timeout = setTimeout(() => ctrl.abort(), 25000);
    if (!API_KEY) {
      busy = false; inflight = null; clearTimeout(timeout);
      mvEl.textContent = 'set API_KEY'; dot.className = 'mg-dot'; retryAt = Infinity;
      return;
    }
    try {
      const health = await getCapabilities(ctrl.signal);
      if (inflight !== ctrl || disposed) return;
      const supportsModes = health.modes && health.modes[mode];
      modeEl.disabled = !supportsModes;
      modeEl.title = supportsModes ? 'Calculation budget for '+mode : 'Connected API '+health.api_version+' does not support modes';
      const options = {signal:ctrl.signal, headers:authHeaders(), cache:'no-store'};
      let url = API+'/analyze';
      if (supportsModes) {
        options.method = 'POST'; options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify({fen:state.rootFen, moves:state.moves, expected_fen:state.fen, mode});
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
      notch.title = 'API '+data.api_version+' · '+(supportsModes ? mode : 'mode unavailable')+' · '+state.moves.length+' tracked plies';
      paint(data, state.fen);
    } catch (err) {
      if (inflight !== ctrl || disposed) return;
      clearMove();
      mvEl.textContent = err.name === 'AbortError' ? 'timed out' : (err.status || /mismatch/.test(err.message) ? err.message : 'offline');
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
    if (board !== currentBoard || location.pathname !== pageKey) {
      invalidate(); tracked = null; snapshots.clear(); results.clear();
      currentBoard = board; pageKey = location.pathname;
      observeBoard(board);
    }
    const state = readPosition();
    if (!state) {
      invalidate(); mvEl.textContent = board ? 'waiting for FEN' : 'no board'; dot.className = 'mg-dot';
      return;
    }
    const key = JSON.stringify([API, mode, state.fen, state.rootFen, state.moves]);
    if (key !== last) {
      invalidate(); last = key;
      if (results.has(key)) { retryAt = Infinity; paint(results.get(key), state.fen); }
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
    notch.remove(); svg.remove(); css.remove();
    if (window.__talOverlayDispose === dispose) delete window.__talOverlayDispose;
  }
  window.__talOverlayDispose = dispose;
  const timer = setInterval(tick, 600);
  const firstTick = setTimeout(tick, 0);
  window.addEventListener('scroll', draw, true);
  window.addEventListener('resize', draw);
})();
