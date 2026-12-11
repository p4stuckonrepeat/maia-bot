const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const assert = require('node:assert/strict');
const {test} = require('node:test');

process.env.TAL10_SCRIPT = resolve('extensions/tal-v15.user.js');
const shared = readFileSync('extensions/test-tal-v10.cjs', 'utf8')
  .split("test('v11 conditional Bullet")[0]
  .replace('analyze,invalidate,tick,dispose,paint,', 'analyze,invalidate,tick,dispose,paint,preparedState,');
const harness = new Function('require', 'process', '__dirname', shared + '\nreturn harness;')(
  require, process, resolve('extensions'));

test('Bullet caches a verified reply without previewing it on the opponent turn', () => {
  const {api, context} = harness();
  api.selectMode('bullet');
  context.Date = {now: () => 1000};
  const fen = '8/8/8/8/8/2k5/7r/K7 w - - 0 1';
  const position = {fen, rootFen: fen, moves: [], repertoire_seed: 'fixture_seed_123456'};
  assert.ok(api.prepareConditionalReplies(position, {uci: 'a1b1'}) > 0);
  const own = api.advanceFen(fen, api.resolveUci(fen, 'a1b1'));
  assert.equal(api.preparedState({...position, fen: own, moves: ['a1b1']}), null);
  const reply = api.advanceFen(own, api.resolveUci(own, 'h2h1'));
  assert.equal(api.conditionalReply({...position, fen: reply, moves: ['a1b1', 'h2h1']}).uci, 'b1a2');
});
