const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const assert = require('node:assert/strict');
const {test} = require('node:test');

process.env.TAL10_SCRIPT = resolve('extensions/tal-v15.user.js');
const shared = readFileSync('extensions/test-tal-v10.cjs', 'utf8')
  .split("test('v11 conditional Bullet")[0]
  .replace('analyze,invalidate,tick,dispose,paint,', `analyze,invalidate,tick,dispose,paint,preparedState,
    plan(){ return visualPlan; }, setFast(fn){ localFastResult=fn; },`);
const harness = new Function('require', 'process', '__dirname', shared + '\nreturn harness;')(
  require, process, resolve('extensions'));

function openingFixture() {
  const {api, context} = harness();
  api.selectMode('bullet');
  context.Date = {now: () => 1000};
  const fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
  const position = {fen, rootFen: fen, moves: [], repertoire_seed: 'fixture_seed_123456'};
  const own = api.advanceFen(fen, api.resolveUci(fen, 'e2e4'));
  const opponentTurn = {...position, fen: own, moves:['e2e4']};
  const future = api.advanceFen(own, api.resolveUci(own, 'e7e5'));
  return {api, position, opponentTurn, future};
}

test('Bullet labels a branch as conditional until the exact reply appears', () => {
  const {api, position, opponentTurn, future} = openingFixture();
  api.setFast(s => s.fen === opponentTurn.fen ? {uci:'e7e5',source:'BOOK_TEST'} : null);
  const line = {after_move:'e2e4',opponent:'e7e5',reply:'g1f3',fen:future};
  const result = {uci:'e2e4',search:{bullet_followups:[line]}};
  assert.equal(api.prepareConditionalReplies(position,result),1);
  assert.equal(api.plan().kind,'conditional');
  assert.equal(api.preparedState(opponentTurn),'waiting');
  const actual = {...position,fen:future,moves:['e2e4','e7e5']};
  assert.equal(api.conditionalReply(actual).uci,'g1f3');

  line.fen = future.replace('0 2','1 2');
  assert.equal(api.prepareConditionalReplies(position,result),0);
  assert.equal(api.plan(),null);
});

test('Bullet labels a premove only after checking every opponent reply', () => {
  const {api, position, opponentTurn} = openingFixture();
  api.setFast(s => s.fen === opponentTurn.fen
    ? {uci:'e7e5',source:'BOOK_TEST'} : {uci:'g1f3',source:'BOOK_TEST'});
  assert.equal(api.prepareConditionalReplies(position,{uci:'e2e4'}),20);
  assert.equal(api.plan().kind,'premove');
  assert.equal(api.preparedState(opponentTurn),'waiting');
});
