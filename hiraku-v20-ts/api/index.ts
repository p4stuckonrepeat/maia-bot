import { handle } from 'hono/vercel';
import app from '../src/worker.js';

export const config = { runtime: 'nodejs' };
export default handle(app);
