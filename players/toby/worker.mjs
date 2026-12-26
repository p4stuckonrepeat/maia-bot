import * as ort from 'onnxruntime-node';
import {createInterface} from 'node:readline';
import {creerToby} from './toby.mjs';
import {versFide} from './elo.mjs';

const rating = versFide(2700, 'lichess', 'bullet');
const net = await creerToby(ort, 'toby2_b.body.b8lot.onnx', 'toby2_b.heads.onnx', {},
  {intraOpNumThreads: 2, interOpNumThreads: 1, enableCpuMemArena: true});
console.log('ready');
for await (const line of createInterface({input: process.stdin})) {
  try {
    const {fen, moves, base, clock, opponent} = JSON.parse(line);
    const input = await net.preparer(fen, moves, rating, rating, 'bullet', 'online',
      {base, inc: 0, clk: clock, clko: opponent ?? clock});
    const {legal, logp} = await net.distribution(input, null);
    console.log(JSON.stringify(Object.fromEntries(legal.map((m,i) => [m, Math.exp(logp[i])]))));
  } catch {
    console.log('{}');
  }
}
