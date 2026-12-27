"""Browser regression check for the standalone Bullet practice board."""
import os
from pathlib import Path

import chess
from playwright.sync_api import sync_playwright

from profiles.players import premove_targets


def position(moves):
    board = chess.Board()
    san = []
    for uci in moves:
        move = board.parse_uci(uci)
        san.append(board.san(move))
        board.push(move)
    state = dict(fen=board.fen(), legal=[move.uci() for move in board.legal_moves],
                 turn='w' if board.turn else 'b', san=san, over=None, check=board.is_check())
    if not board.turn:
        state['premoves'] = premove_targets(board)
    return state


def check():
    after = position(['e2e4'])
    assert 'g1g3' not in after['premoves']
    assert after['premoves']['e4d5'] == ['d7d5']
    assert 'e7e5' in after['premoves']['g1f3']
    assert 'c5d4' in position('e2e4 c7c5 g1f3 d7d6 d2d4'.split())['premoves']['f3d4']
    html = (Path(__file__).parents[1] / 'players/src/board.html').read_text()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE'),
                                     args=['--no-sandbox', '--disable-dev-shm-usage'])
        page = browser.new_page()
        page.set_default_timeout(4000)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.route('https://practice.test/**', lambda route: route.fulfill(
            content_type='text/html', body=html) if route.request.resource_type == 'document'
            else route.abort())
        page.goto('https://practice.test/players?bot=hikaru')
        page.evaluate('''states=>{
          window.failures=window.extras=0;
          window.fetch=async (url, opts)=>{
            const data=JSON.parse(opts.body);
            if(url.endsWith('/prepare')){window.extras++;return Response.json({plan:null});}
            if(url.endsWith('/bot')&&window.failures>0){
              window.failures--;
              return Response.json({detail:'Busy'},{status:429});
            }
            if(url.endsWith('/load'))return Response.json({});
            if(url.endsWith('/bot'))return await new Promise(resolve=>{
              window.reply=()=>resolve(Response.json({...states[2],think:0,move:'e7e5',can_prepare:false}))
            });
            if(data.moves.length===3)await new Promise(r=>setTimeout(r,450));
            return Response.json(states[data.moves.length]);
          }
        }''', [position(['e2e4', 'e7e5', 'g1f3'][:i]) for i in range(4)])

        def play(squares):
            for sq in squares.split():
                page.locator('[data-s="'+sq+'"]').click()

        page.click('#new')
        play('e2 e4')
        page.wait_for_function('!!window.reply')
        play('g1 g3')
        assert page.is_hidden('#cancel')
        play('g1 f3')
        page.wait_for_selector('#cancel')
        page.keyboard.press('Escape')
        assert page.is_hidden('#cancel')
        play('e4 d5')
        assert 'if d7d5' in page.inner_text('#cancel')
        page.evaluate('reply()')
        page.wait_for_function('document.querySelector("#msg").textContent.includes("canceled")')
        assert page.is_hidden('#cancel')
        page.click('#new')
        play('e2 e4 g1 f3')
        page.evaluate('reply()')
        page.wait_for_function('G.moves.length===3')
        assert page.evaluate('G.last.w') < .12
        assert page.evaluate('G.moves.at(-1)') == 'g1f3'
        # Two transient failures, then explicit retry without resetting the game.
        page.click('#new')
        page.evaluate("window.failures=2;window.reply=null")
        play('e2 e4')
        page.wait_for_selector('#retry')
        assert page.evaluate('G.moves.length')==1
        page.click('#retry')
        page.wait_for_function('!!window.reply')
        page.evaluate('reply()')
        page.wait_for_function('G.moves.length===2')
        assert page.is_hidden('#retry') and page.evaluate('window.extras')==0
        assert page.evaluate('G.last.b')<1, 'Server retry sleep was charged to the chess clock'
        assert not errors, errors
        print('Legal premoves, canceled and accepted replies, clock during validation passed')
        browser.close()


if __name__ == '__main__':
    check()
