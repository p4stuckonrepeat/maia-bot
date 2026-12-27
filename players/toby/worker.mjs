import * as ort from 'onnxruntime-node';
import {createInterface} from 'node:readline';
import {creerToby} from './toby.mjs';
import {lieuDe} from './elo.mjs';


const net = await creerToby(ort, 'toby2_b.body.b8lot.onnx', 'toby2_b.heads.onnx', {},
  {intraOpNumThreads: 2, interOpNumThreads: 1, enableCpuMemArena: true});
// Exact input includes the entire history and both clocks. Cache only
// the distribution. Each turn gets an independent draw.
const distributions = new Map();
console.log('ready');
for await (const line of createInterface({input: process.stdin})) {
  try {
    if (distributions.has(line)) {
      console.log(distributions.get(line));
      continue;
    }
    const {fen, moves, base, clock, opponent, rating, control, increment} = JSON.parse(line);
    const input = await net.preparer(fen, moves, rating, rating, control, lieuDe('fide', control),
      {base, inc: increment, clk: clock, clko: opponent});
    const {legal, logp} = await net.distribution(input, null);
    const result = JSON.stringify(Object.fromEntries(legal.map((m,i) => [m, Math.exp(logp[i])])));
    if (legal.length && legal.every((_, i) => Number.isFinite(logp[i]))) {
      distributions.set(line, result);
      if (distributions.size > 256) distributions.delete(distributions.keys().next().value);
    }
    console.log(result);
  } catch {
    console.log('{}');
  }
}
