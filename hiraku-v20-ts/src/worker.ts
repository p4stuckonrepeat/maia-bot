import { Hono } from 'hono';
import { cors } from 'hono/cors';
import { Chess } from 'chess.js';
import { Engine, boardArrayToFen } from './engine.js';

const app = new Hono();
app.use('/*', cors());

app.get('/health', (c) => c.json({ status: 'ok', engine: 'hiraku-v20-ts' }));

app.post('/move', async (c) => {
  const body = await c.req.json();
  const { fen, board, side, castle, depth = 6, max_seconds = 2.0 } = body;
  let chess: Chess;
  try {
    if (fen) chess = new Chess(fen);
    else if (board) chess = new Chess(boardArrayToFen(board, side, castle));
    else return c.json({ error: 'no fen or board' }, 400);
  } catch (e) {
    return c.json({ error: 'bad board: ' + (e as Error).message }, 400);
  }
  if (chess.isGameOver()) return c.json({ error: 'game over' }, 400);
  const t0 = Date.now();
  const eng = new Engine(depth, Math.round(max_seconds * 1000));
  const result = eng.bestMove(chess);
  if (!result) return c.json({ error: 'no move' }, 500);
  return c.json({ uci: result.uci, san: result.san, eval_cp: result.eval_cp, depth, nodes: eng.nodes, ms: Date.now() - t0 });
});

export default app;
