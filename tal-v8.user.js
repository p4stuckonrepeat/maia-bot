// ==UserScript==
// @name         Tal v8
// @namespace    chess-overlay
// @version      4.6
// @description  Tal and Hikaru notch and one green move arrow for Chess.com
// @match        *://*.chess.com/*
// @match        *://chess.com/*
// @run-at       document-idle
// @grant        GM_xmlhttpRequest
// @connect      maia-bot.fly.dev
// ==/UserScript==

(function () {
  'use strict';
  document.querySelectorAll('.mg-notch, .mg-menu, .mg-arrows').forEach((n) => n.remove());

  const API = 'https://maia-bot.fly.dev/move';
  const profiles = {tal: ['Tal', 2720, 'tal.half.pt'], hiraku: ['Hikaru', 3200, 'hikaru.half.pt']};
  let profile = 'tal', credential = '';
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
      max-width: 96vw;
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
    .mg-profile { color: white; font: inherit; background: transparent; padding: 3px; border: 0; }
    .mg-profile[aria-pressed=true] { color: #81ffc2; text-decoration: underline; }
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
    .mg-arrows { position: fixed; inset: 0; z-index: 2147483640; pointer-events: none; overflow: visible; }
  `;
  document.documentElement.appendChild(css);

  const notch = document.createElement('div');
  notch.className = 'mg-notch';
  notch.innerHTML = '<i class="mg-dot"></i><b class="mg-side">\u2014</b><b class="mg-ev">\u2014</b><i class="mg-rule"></i><b class="mg-mv">Tal</b><button class="mg-x" type="button">\u00d7</button>';
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'mg-arrows');
  document.body.appendChild(svg);
  document.body.appendChild(notch);

  const dot = notch.querySelector('.mg-dot');
  const sideEl = notch.querySelector('.mg-side');
  const evEl = notch.querySelector('.mg-ev');
  const mvEl = notch.querySelector('.mg-mv');
  let showArrow = true;

  notch.querySelector('.mg-x').onclick = (e) => {
    e.stopPropagation();
    notch.remove();
    svg.remove();
    window.__magnusDead = true;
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
      const from = target + pawnDir;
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

  function legalMoves(pos) {
    const white = pos.turn === 'w';
    const moves = [];
    const add = (m) => {
      const next = pos.sq.slice();
      const piece = next[m.from];
      next[m.from] = null;
      if (m.ep) next[m.to + (white ? 8 : -8)] = null;
      if (m.castle === 'K') {
        next[m.to] = piece;
        next[white ? 63 : 7] = null;
        next[white ? 61 : 5] = white ? 'R' : 'r';
      } else if (m.castle === 'Q') {
        next[m.to] = piece;
        next[white ? 56 : 0] = null;
        next[white ? 59 : 3] = white ? 'R' : 'r';
      } else if (m.promo) {
        next[m.to] = white ? m.promo : m.promo.toLowerCase();
      } else {
        next[m.to] = piece;
      }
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
          const ep = pos.ep && nameOf(to) === pos.ep;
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
          if (rights.includes(kSide) && !pos.sq[i + 1] && !pos.sq[i + 2]
              && !attacked(pos.sq, i + 1, !white) && !attacked(pos.sq, i + 2, !white)) {
            add({ from: i, to: i + 2, castle: 'K' });
          }
          if (rights.includes(qSide) && !pos.sq[i - 1] && !pos.sq[i - 2] && !pos.sq[i - 3]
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

  function sideFromClocks(board) {
    const boardRect = board.getBoundingClientRect();
    const flipped = isFlipped(board);
    const clocks = document.querySelectorAll('.clock-component, .clock-top, .clock-bottom, .clock-white, .clock-black');
    for (const clock of clocks) {
      if (!clock.classList.contains('clock-player-turn') && !clock.classList.contains('clock-running')) continue;
      const r = clock.getBoundingClientRect();
      if (r.width < 8 || r.height < 8) continue;
      const isBottom = r.top > boardRect.top + boardRect.height / 2;
      return isBottom ? (flipped ? 'b' : 'w') : (flipped ? 'w' : 'b');
    }
    return null;
  }

  function sideFromMoves() {
    const selected = document.querySelector('.node.selected, .move-node.selected, .move.selected, [data-ply].selected');
    if (selected) {
      const ply = selected.getAttribute('data-ply');
      if (ply && /^\d+$/.test(ply)) return (+ply % 2 === 1) ? 'b' : 'w';
    }
    const nodes = document.querySelectorAll('.move-text-component, .node');
    if (!nodes.length) return null;
    let count = 0;
    for (const n of nodes) {
      const t = (n.textContent || '').trim();
      if (t && !/^\d+\.?$/.test(t)) count++;
    }
    if (!count) return null;
    return count % 2 === 0 ? 'w' : 'b';
  }

  function sideToMove(board) {
    const text = (document.body.innerText || '').slice(0, 12000);
    if (/black to move/i.test(text)) return 'b';
    if (/white to move/i.test(text)) return 'w';
    return sideFromClocks(board) || sideFromMoves();
  }

  function readFen() {
    const board = findBoard();
    if (!board) return null;
    try {
      const g = board.game || board.chessboard;
      const direct = (g && g.getFEN && g.getFEN()) || (g && g.getFen && g.getFen()) || (g && g.fen) || board.getAttribute('fen') || board.fen;
      if (direct && String(direct).includes('/')) {
        const fen = String(direct).trim();
        const side = (fen.split(/\s+/)[1] || '').toLowerCase();
        if (side === 'w' || side === 'b') return fen;
      }
    } catch (e) {}
    const PIECE = { wp:'P', wn:'N', wb:'B', wr:'R', wq:'Q', wk:'K', bp:'p', bn:'n', bb:'b', br:'r', bq:'q', bk:'k' };
    const roots = [board];
    if (board.shadowRoot) roots.push(board.shadowRoot);
    const pieces = [];
    for (const root of roots) root.querySelectorAll('.piece').forEach((el) => pieces.push(el));
    if (pieces.length < 2) return null;
    const grid = Array.from({ length: 8 }, () => Array(8).fill(''));
    for (const el of pieces) {
      const cls = typeof el.className === 'string' ? el.className : (el.className.baseVal || '');
      let ch = null;
      for (const c of cls.split(/\s+/)) if (PIECE[c]) ch = PIECE[c];
      const m = cls.match(/square-(\d)(\d)/);
      if (!ch || !m) continue;
      grid[8 - (+m[2])][+m[1] - 1] = ch;
    }
    let body = '';
    for (let row = 0; row < 8; row++) {
      let empty = 0;
      for (let col = 0; col < 8; col++) {
        if (!grid[row][col]) empty++;
        else { if (empty) { body += empty; empty = 0; } body += grid[row][col]; }
      }
      if (empty) body += empty;
      if (row < 7) body += '/';
    }
    // Piece placement alone cannot prove castling or en passant rights.
    if (body === 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR') return body + ' w KQkq - 0 1';
    const side = sideToMove(board);
    return side ? body + ' ' + side + ' - - 0 1' : null;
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

  let last = '', inflight = null;
  const buttons = {};
  for (const [id, [label]] of Object.entries(profiles)) {
    const button = buttons[id] = document.createElement('button');
    button.className = 'mg-profile';
    button.textContent = label;
    button.setAttribute('aria-pressed', String(id === profile));
    button.onclick = event => {
      event.stopPropagation();
      if (!credential) credential = (window.prompt('Fly move key for this tab') || '').trim();
      profile = id;
      for (const name in buttons) buttons[name].setAttribute('aria-pressed', String(id === name));
      last = '';
      tick();
    };
    notch.insertBefore(button, dot);
  }

  let wakeSent = false;
  function tick() {
    if (window.__magnusDead) return;
    // Wake a stopped machine while the user is still choosing a profile.
    if (!wakeSent && typeof GM_xmlhttpRequest === 'function' && findBoard()) {
      wakeSent = true;
      GM_xmlhttpRequest({method: 'GET', url: 'https://maia-bot.fly.dev/health',
        anonymous: true, redirect: 'error', timeout: 60000});
    }
    if (!credential) { mvEl.textContent = 'Tap profile'; return; }
    const fen = readFen();
    if (last === fen) return;
    last = fen;
    const old = inflight;
    inflight = null;
    old?.abort();
    bestMove = null;
    draw();
    evEl.textContent = '';
    dot.className = 'mg-dot';
    if (!fen) { mvEl.textContent = 'no board'; return; }
    if (typeof GM_xmlhttpRequest !== "function") { mvEl.textContent = "Need GM support"; return; }
    const id = profile, [label, target_elo, model] = profiles[id];
    sideEl.textContent = fen.split(' ')[1].toUpperCase();
    dot.className = 'mg-dot wait';
    mvEl.textContent = 'thinking';
    const start = performance.now();
    const current = () => !window.__magnusDead && inflight === request && profile === id && fen === readFen();
    function fail(message) {
      if (!current()) return;
      dot.className = 'mg-dot';
      mvEl.textContent = message;
    }
    const request = inflight = GM_xmlhttpRequest({
      method: 'POST', url: API, timeout: 60000, anonymous: true, redirect: 'error',
      headers: {'Content-Type': 'application/json', 'X-Move-Key': credential},
      data: JSON.stringify({fen, personality: id, target_elo, style_version: 'tuned-v1',
                            pipeline_version: 'multipv_reweight'}),
      onerror: () => fail('offline'), ontimeout: () => fail('timeout'),
      onload(res) {
        if (!current()) return;
        if (res.status === 401) { credential = ''; return fail('bad key'); }
        if (res.status !== 200) return fail('API ' + res.status);
        let d;
        try { d = JSON.parse(res.responseText); } catch { return fail('bad JSON'); }
        if (d.src !== 'maia' || d.style_version !== 'tuned-v1' ||
            d.personality !== id || d.model !== model) return fail('check server');
        bestMove = resolveUci(fen, d.uci);
        if (!bestMove) return fail('illegal move');
        const received = performance.now();
        mvEl.textContent = label + ' ' + d.uci;
        dot.className = 'mg-dot on';
        draw();
        requestAnimationFrame(() => {
          if (current()) notch.title = JSON.stringify({profile:id, model, revision:d.revision,
            ...d.timing, server_ms:d.think_ms, transport_ms:Math.round(received-start)-d.think_ms,
            frame_ms:Math.round(performance.now()-received)});
        });
      }
    });
  }

  setInterval(tick, 75);
  tick();
  window.addEventListener('scroll', draw, true);
  window.addEventListener('resize', draw);
})();
