/* Real-browser checks for the installed userscript, using a local board fixture. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require('playwright');

const source = fs.readFileSync(process.env.TAL10_SCRIPT,'utf8');
const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const figures = {r:'♜',n:'♞',b:'♝',q:'♛',k:'♚',p:'♟',R:'♖',N:'♘',B:'♗',Q:'♕',K:'♔',P:'♙'};
const rows = START.split(' ')[0].split('/');
let squares = '', pieces = '';
for (let row=0;row<8;row++) {
  let col=0;
  for (const c of rows[row]) {
    if (/\d/.test(c)) {col += Number(c); continue;}
    const side = c === c.toUpperCase() ? 'w':'b';
    pieces += `<span class="piece ${side+c.toLowerCase()} square-${col+1}${8-row}" style="left:${col*12.5}%;top:${row*12.5}%" data-side="${side}">${figures[c]}</span>`;
    col++;
  }
  for (let c=0;c<8;c++) squares += `<div class="square ${(row+c)%2 ? 'dark':'light'}"></div>`;
}
const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Tal interface check</title><style>
* {box-sizing:border-box} body {margin:0;min-height:100vh;background:#262823;color:#c5c9c1;font-family:Arial,sans-serif}
main {width:min(560px,calc(100vw - 24px));margin:116px auto 0} .player {height:44px;display:flex;align-items:center;justify-content:space-between;font-size:13px;color:#b9c0b5}
.clock {font-size:20px;letter-spacing:1px;color:#e3e7df;font-variant-numeric:tabular-nums} wc-chess-board {display:grid;grid-template-columns:repeat(8,1fr);aspect-ratio:1;position:relative;width:100%;overflow:hidden;border-radius:3px}
.square {aspect-ratio:1}.light {background:#eeeed2}.dark {background:#769656}.piece {position:absolute;width:12.5%;height:12.5%;display:grid;place-items:center;font-family:'DejaVu Sans',serif;font-size:clamp(24px,8.5vw,56px);line-height:1;pointer-events:none;color:#20231f;text-shadow:0 1px 1px #00000022}.piece[data-side=w] {color:#fafbf5;text-shadow:-1px 0 #333,0 1px #333,1px 0 #333,0 -1px #333}
.caption {margin:18px 0;color:#7f897c;font-size:12px;line-height:1.6}
</style><main><div class="player"><span>Black</span><span class="clock">10:00</span></div><wc-chess-board>${squares}${pieces}</wc-chess-board><div class="player"><span>White</span><span class="clock">10:00</span></div><p class="caption">Local interface fixture</p></main>`;

(async () => {
  const server = http.createServer((req,res) => {res.writeHead(200,{'Content-Type':'text/html'});res.end(html);});
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || undefined,
                                        headless:true,args:['--no-sandbox','--disable-dev-shm-usage']})
    .catch(error => {server.close();throw error;});
  const context = await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true,deviceScaleFactor:1});
  const page = await context.newPage();
  const errors = [], requests = [];
  page.on('pageerror',error => errors.push(error.message));
  await page.route('https://tal-v72-opponent-production.up.railway.app/**',route => {requests.push(route.request().url());return route.abort();});
  try {
    await page.goto('http://127.0.0.1:'+server.address().port);
    await page.evaluate(fen => {
      const board=document.querySelector('wc-chess-board');board.fen=fen;board.gameId='123456789';
    },START);
    await page.addScriptTag({content:source});
    await page.waitForFunction(() => document.querySelector('.mg-ev')?.textContent === 'Book');
    const openingMove=await page.locator('.mg-mv').innerText();
    const repertoireSeed=await page.evaluate(() => sessionStorage.getItem('tal10-repertoire:game:123456789'));
    assert.match(repertoireSeed,/^[a-f0-9]{32}$/);
    assert.equal(await page.locator('.mg-mode-label').innerText(),'Rapid');
    assert.equal(await page.locator('.mg-arrows polygon').count(),0);
    assert.equal(await page.locator('.mg-arrows path').count(),2);
    const subtleWidth = await page.locator('.mg-arrows path').last().getAttribute('stroke-width');
    if (process.env.TAL10_SNAPSHOTS) {
      fs.mkdirSync(process.env.TAL10_SNAPSHOTS,{recursive:true});
      await page.screenshot({path:path.join(process.env.TAL10_SNAPSHOTS,'mobile-closed.png')});
    }
    for (const value of ['Bullet','Blitz','Classical','Rapid']) {
      await page.locator('.mg-mode').click();
      await page.getByRole('menuitemradio',{name:new RegExp('^'+value)}).click();
      assert.equal(await page.locator('.mg-mode-label').innerText(),value);
      assert.equal(await page.evaluate(() => localStorage.getItem('tal10-mode')),value.toLowerCase());
      assert.equal(await page.locator('.mg-menu').isVisible(),false);
    }
    await page.locator('.mg-mode').click();
    if (process.env.TAL10_SNAPSHOTS) await page.screenshot({path:path.join(process.env.TAL10_SNAPSHOTS,'mobile-open.png')});
    await page.getByRole('button',{name:'Standard',exact:true}).click();
    assert.ok(Number(await page.locator('.mg-arrows path').last().getAttribute('stroke-width')) > Number(subtleWidth));
    await page.getByRole('button',{name:'Off',exact:true}).click();
    assert.equal(await page.locator('.mg-arrows path').count(),0);
    await page.locator('.mg-mode').click();
    await page.getByRole('button',{name:'Show move guide',exact:true}).click();
    assert.equal(await page.locator('.mg-arrows path').count(),2);
    assert.equal(await page.evaluate(() => localStorage.getItem('tal10-arrow-style')),'standard');
    await page.locator('.mg-mode').click();
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.mg-menu').isVisible(),false);
    assert.equal(await page.evaluate(() => document.activeElement.className),'mg-mode');
    await page.locator('.mg-mode').click();
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('.mg-mode-label').innerText(),'Classical');
    await page.locator('.mg-mode').click();
    await page.locator('main .caption').click();
    assert.equal(await page.locator('.mg-menu').isVisible(),false);
    for (const viewport of [{width:320,height:568},{width:390,height:844},{width:768,height:1024},{width:1440,height:900}]) {
      await page.setViewportSize(viewport);
      await page.locator('.mg-mode').click();
      for (const selector of ['.mg-notch','.mg-menu']) {
        const box=await page.locator(selector).boundingBox();
        assert.ok(box.x >= 8 && box.x+box.width <= viewport.width-8,selector+' overflows '+viewport.width);
        assert.ok(box.y >= 0 && box.y+box.height <= viewport.height,selector+' vertical overflow');
      }
      await page.keyboard.press('Escape');
    }
    // Reinstallation must preserve preferences and dispose the old UI.
    await page.addScriptTag({content:source});
    await page.waitForFunction(() => document.querySelector('.mg-ev')?.textContent === 'Book');
    assert.equal(await page.locator('.mg-mv').innerText(),openingMove);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('tal10-repertoire:game:123456789')),repertoireSeed);
    assert.equal(await page.locator('.mg-notch').count(),1);
    assert.equal(await page.locator('.mg-menu').count(),1);
    assert.equal(await page.locator('.mg-arrows').count(),1);
    assert.equal(await page.locator('.mg-mode-label').innerText(),'Classical');
    await page.locator('.mg-mode').click();
    await page.getByRole('button',{name:'Close',exact:true}).click();
    assert.equal(await page.locator('.mg-notch').count(),0);
    assert.equal(await page.locator('.mg-menu').count(),0);
    assert.equal(await page.locator('.mg-arrows').count(),0);
    assert.deepEqual(errors,[]);
    assert.deepEqual(requests,[]);
    console.log(JSON.stringify({status:'passed',viewports:[320,390,768,1440],mode_switching:true,keyboard:true,
      guide_presets:true,preferences:true,reinstall:true,close_cleanup:true,api_requests:requests.length}));
  } finally {
    await context.close();await browser.close();await new Promise(resolve => server.close(resolve));
  }
})().catch(error => {console.error(error);process.exitCode=1;});
