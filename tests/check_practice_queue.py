"""Simulate the isolated practice protocol with deliberately delayed replies."""
import os
from pathlib import Path

import chess
from playwright.sync_api import sync_playwright


def state(board):
    return dict(session_id='s'*32, revision=board.ply()//2, white_ms=60000, black_ms=60000,
                turn='white', running='white', moves=[m.uci() for m in board.move_stack],
                legal_moves=[m.uci() for m in board.legal_moves],
                board={chess.square_name(s):p.symbol() for s,p in board.piece_map().items()})


def run():
    html = (Path(__file__).parents[1]/'profiles/isolated_board.html').read_text()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE'),
                                     args=['--no-sandbox','--disable-dev-shm-usage'])
        page = browser.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.route('https://practice.test/**', lambda route: route.fulfill(content_type='text/html', body=html))
        page.goto('https://practice.test/practice')
        page.evaluate('''start=>{
          window.calls=[];window.fetch=async (url, opts)=>{
            if(url.endsWith('/start'))return Response.json(start);
            calls.push(JSON.parse(opts.body));
            return new Promise(resolve=>{window.finish=next=>resolve(Response.json(next))});
          };
        }''', state(chess.Board()))
        page.fill('#key','fixture')
        page.click('#start')

        def play(squares):
            for sq in squares.split():
                page.locator('[data-square="'+sq+'"]').click()

        board=chess.Board()
        def finish(white, black):
            page.wait_for_function('n=>calls.length===n',arg=board.ply()//2+1)
            assert page.evaluate('calls.at(-1).move')==white
            board.push_uci(white)
            board.push_uci(black)
            page.evaluate('s=>finish(s)',state(board))

        def drag(a,b):
            source=page.locator(f'[data-square="{a}"]')
            target=page.locator(f'[data-square="{b}"]')
            source.drag_to(target)
            assert page.locator('.floating').count()==0
        drag('e2','e4')
        page.wait_for_function('calls.length===1')
        drag('g1','f3')
        play('f1 c4 d2 d4')
        page.click('#undo')
        assert page.locator('.queued').count()==2
        play('d2 d3')
        page.keyboard.press('Backspace')
        assert page.locator('.queued').count()==2
        play('e1 g1')
        assert page.locator('.queued').count()==3
        finish('e2e4','e7e5')
        finish('g1f3','b8c6')
        finish('f1c4','g8f6')
        page.wait_for_function('calls.length===4')
        play('d2 d3')
        page.keyboard.press('Escape')
        assert page.is_hidden('#cancel')
        play('a2 a4 a4 a5')
        finish('e1g1','a7a5')
        page.wait_for_function('calls.length===5')
        finish('a2a4','d7d6')
        page.wait_for_selector('#error:text("canceled")')
        assert page.evaluate('calls.length')==5 and page.is_hidden('#cancel')
        assert not errors,errors
        print('Drag and tap, three conditional premoves, cancellation, castling and blocked follow-up passed')
        browser.close()


if __name__ == '__main__':
    run()
