// ==UserScript==
// @name         Hiraku
// @namespace    local
// @version      5.4.2
// @description  Tal and Hikaru practice arrows and premoves for Chess.com Play Bots.
// @match        https://www.chess.com/play/computer*
// @match        https://chess.com/play/computer*
// @noframes
// @run-at       document-end
// @inject-into  content
// @grant        GM.getValue
// @grant        GM.setValue
// @grant        GM.deleteValue
// ==/UserScript==

(function () {
  'use strict';
  const SERVER = 'https://maia-bot.fly.dev';
  const allowed = () => ['https://www.chess.com','https://chess.com'].includes(location.origin) &&
    /^\/play\/computer\/?$/.test(location.pathname);
  if (!allowed() || window.top !== window || document.getElementById('hk-panel')) return;
  const hasOwn = (record,key) => Object.prototype.hasOwnProperty.call(record,key);
  const KEY_NAME='hiraku.private.move-key.v1';
  const vault = typeof GM!=='undefined' && GM && typeof GM.getValue==='function' &&
    typeof GM.setValue==='function' && typeof GM.deleteValue==='function' ? GM : null;
  let keyRevision=0;
  const FILES = 'abcdefgh';
  const findBoard = () => document.querySelector('wc-chess-board, chess-board, wc-board') ||
    document.querySelector('.board, .board-layout-chessboard');
  const playerSel = '[class*="player" i]:not([class*="clock" i])';
  const bottom = '[class*="bottom" i]', self = '[class*="self" i]';
  const clockSel = '[class*="clock" i]';
  function color(el) {
    const s = el?.getAttribute('class') || '';
    return /white/i.test(s) === /black/i.test(s) ? null : /white/i.test(s) ? 'w' : 'b';
  }
  function flipped(board) {
    for (let node = board, i = 0; node && i <= 5; node = node.parentElement, i++)
      if (node.classList.contains('flipped') || node.getAttribute('flipped')==='true' || node.getAttribute('orientation')==='black') return true;
    return false;
  }
  function detectSide(board, remembered) {
    for (const mark of [self, bottom])
      for (const el of document.querySelectorAll(playerSel + mark)) if (color(el)) return color(el);
    for (const el of document.querySelectorAll(clockSel + bottom)) if (color(el)) return color(el);
    // Orientation can seed Auto on first load but a visual flip isn't a color change.
    if (remembered === 'w' || remembered === 'b') return remembered;
    if (flipped(board)) return 'b';
    const orientation = board?.getAttribute('orientation');
    if (orientation === 'white' || orientation === 'black') return orientation[0];
    return 'auto';
  }

  const profiles = {
    tal:{name:'Tal',target:2720,model:'tal.half.pt',color:'#ffbc88'},
    hiraku:{name:'Hikaru',target:3200,model:'hikaru.half.pt',color:'#87e4d2'}
  };
  const premoveRed='#ff453a', premoveGray='#d5dde7', legacyBackend='maia-native-v1', dscBackend='chessds-dsc-v1';
  const strengths=[1600,1800,2000,2200,2400,2600,2720,3200];
  const choices = {mode:{rapid:'Rapid',bullet:'Bullet'},side:{auto:'Auto',w:'White',b:'Black'},
    position:{top:'Top',bottom:'Bottom'},autoPreview:{on:'On',off:'Off'}};
  const settings = {side:'auto',mode:'rapid',personality:'tal',target:1800,position:'top',autoPreview:'on'};
  function restore(){
    for(const k of Object.keys(settings)){
      try {
        const v=localStorage.getItem('hk_'+k);
        if(k==='target')settings.target=strengths.includes(Number(v))?Number(v):1800;
        else if(hasOwn(k==='personality'?profiles:choices[k],v)) settings[k]=v;
      } catch {}
    }
  }
  function restoreProfile(){
    const fallback=settings.mode==='rapid'?'tal':'hiraku';
    let saved;
    try{saved=localStorage.getItem('hk_profile_'+settings.mode)}catch{}
    settings.personality=hasOwn(profiles,saved)?saved:fallback;
  }
  restore();
  restoreProfile();
  let credential='',pending=null,lastKey='',suggestion=null,drawing='',woke=false,failed=false,health=0;
  let busyWarm=null,warmController=null,nativeReady=false,savedMove='',game=null,gameEpoch=0;
  let historyMaxPlies=0,backendSelector='',practiceControls=false,premoveReady=false,regular=null;
  let previewTrial=null,previewAdvice=null;
  const SAVED_ARROW='hk_saved_arrow_v2';
  function choose(k,v){
    if(settings[k]===v)return;
    settings[k]=v;
    if(k==='mode')restoreProfile();
    if(k==='personality'){
      try{localStorage.setItem('hk_profile_'+settings.mode,v)}catch{}
    }
    try{localStorage.setItem('hk_'+k,String(v))}catch{}
    highlight();
    if(k==='autoPreview'){
      if(v==='off'&&regular?.automatic)clearRegular();
      previewTrial=null;
      tick();return;
    }
    if(k==='target'&&!practiceControls)return;
    if(['side','mode','personality','target'].includes(k)){
      if(regular?.automatic)clearRegular();
      previewTrial=null;previewAdvice=null;
    }
    reset();tick();
  }
  const host = document.createElement('div');
  host.id = 'hk-panel';
  const root = host.attachShadow({mode:'closed'});
  function add(parent, tag, cls = '', label = '') {
    const el = document.createElement(tag);
    el.className = cls; el.textContent = label;
    parent.append(el);
    return el;
  }
  function icon(parent, d) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns,'svg'), path = document.createElementNS(ns,'path');
    svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('aria-hidden','true');
    path.setAttribute('d', d); svg.append(path); parent.append(svg);
  }

  add(root,'style').textContent=`
    :host{
      all:initial;display:block;position:fixed;inset:0;pointer-events:none;z-index:2147483647;
      color-scheme:light dark;--surface:#fbfbfa;--track:#ebebe9;--ink:#191919;--muted:#595959;
      --line:#22222220;--selected:#222;--selected-ink:#fff;--focus:#262626;
      --shadow:0 8px 26px #00000020,0 1px 5px #00000012;--red:#e7352e;
      --font:-apple-system,BlinkMacSystemFont,"Helvetica Neue",sans-serif;
    }
    :host([hidden]),[hidden]{display:none!important}
    *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
    .dock,dialog{pointer-events:auto;font:400 1rem/1.32 var(--font);color:var(--ink);font-variant-numeric:tabular-nums}
    button,input{appearance:none;-webkit-appearance:none;font:inherit;color:inherit;border:0;background:none;margin:0;padding:0}
    button,summary{cursor:pointer;touch-action:manipulation}
    button{font-weight:620}
    button:focus-visible,input:focus-visible,summary:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
    button:active{opacity:.70}
    .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
    .dock{
      position:fixed;top:8px;top:max(8px,env(safe-area-inset-top,0px));left:50%;transform:translateX(-50%);
      width:min(332px,calc(100vw - 20px));min-height:54px;padding:4px 4px 4px 8px;
      display:grid;grid-template-columns:minmax(0,1fr) max-content 44px;gap:3px;align-items:center;
      border:1px solid var(--line);border-radius:19px;background:var(--surface);box-shadow:var(--shadow);
    }
    .dock.bottom{top:auto;bottom:8px;bottom:calc(8px + env(safe-area-inset-bottom,0px))}
    .group{display:flex;gap:2px;min-width:0;padding:2px;background:var(--track);border-radius:11px}
    .group button{flex:1;min-width:44px;min-height:44px;padding:0 8px;border-radius:9px;color:var(--muted);font-size:.8125rem}
    .group [aria-pressed=true]{color:var(--selected-ink);background:var(--selected)}
    .dock .group{padding:0;background:none;gap:0}
    .dock .group button{padding:0 9px;border-radius:11px}
    .output{min-width:0;min-height:44px;display:grid;align-content:center;gap:1px;padding:3px 4px;text-align:left;border-radius:10px}
    .move{grid-row:1;display:block;max-width:100%;font-size:clamp(.875rem,4.4vw,1.0625rem);font-weight:700;letter-spacing:-.032em;line-height:1.15;overflow-wrap:anywhere}
    .caption{color:var(--muted);font-size:.6875rem;font-weight:450;line-height:1.18;max-width:100%;overflow-wrap:anywhere}
    .output[data-premove=queued] .move::after,.output[data-premove=ready] .move::after{
      content:"";display:inline-block;width:7px;height:7px;margin-left:6px;vertical-align:2px;border-radius:50%;border:1.5px solid var(--red);
    }
    .output[data-premove=ready] .move::after{background:var(--red)}
    .icon{display:grid;place-items:center;min-width:44px;min-height:44px;border-radius:11px;color:var(--ink);flex:none}
    @media(hover:hover){.icon:hover,.output:hover,.quiet:hover{background:var(--track)}}
    .icon svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.65;stroke-linecap:round;stroke-linejoin:round}
    dialog{
      padding:0;position:fixed;inset:auto 0 0;margin:0 auto;width:min(100%,410px);max-width:100%;
      max-height:91vh;max-height:91dvh;overflow-y:auto;overscroll-behavior:contain;
      border:1px solid var(--line);border-bottom:0;border-radius:24px 24px 0 0;background:var(--surface);box-shadow:var(--shadow);
    }
    dialog:not([open]){display:none}
    dialog[open]{z-index:2}
    dialog::backdrop{background:#0007}
    .sheet{padding:0 16px 18px;padding:0 max(16px,env(safe-area-inset-right,0px)) calc(18px + env(safe-area-inset-bottom,0px)) max(16px,env(safe-area-inset-left,0px))}
    .handle{width:31px;height:4px;border-radius:4px;margin:6px auto 0;background:var(--line)}
    header{position:sticky;top:0;z-index:1;display:flex;align-items:flex-start;justify-content:space-between;gap:8px;
      background:var(--surface);padding:9px 0 8px;border-bottom:1px solid var(--line);touch-action:none}
    h2{margin:0 0 3px;font-size:1.45rem;font-weight:720;letter-spacing:-.045em;line-height:1.06}
    .sheet-close{padding:0 9px;color:var(--ink);font-size:.875rem}
    .section-title{margin:12px 0 1px;font-size:1rem;font-weight:710;letter-spacing:-.02em}
    small,.note{display:block;color:var(--muted);font-size:.75rem;line-height:1.25;overflow-wrap:anywhere}
    .session-profile{display:block;font-size:.75rem;font-weight:620;color:var(--muted)}
    .style-status{font-weight:650;color:var(--ink);margin-top:2px}
    .row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 0;min-height:50px;font-size:.875rem;flex-wrap:wrap}
    .section .row + .row,.premove-row+.premove-row{border-top:1px solid var(--line)}
    .row .group{width:57%;min-width:min(100%,142px)}
    .row .strength-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));width:100%;gap:2px}
    .strength-grid button{min-width:0;padding:0 2px}
    .premove-row{padding:7px 0 8px}
    .premove-row label,.account label{display:block;margin:0 0 2px;font-size:.875rem;font-weight:680}
    .premove-row label::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:7px;vertical-align:1px;background:var(--muted)}
    .premove-row.saved label::before{background:var(--red)}
    .premove-row .note{margin-bottom:4px}
    .saved-entry{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
    .saved-entry input,.saved-entry button{min-height:44px;min-width:44px;border-radius:9px;padding:0 10px}
    .saved-entry input{min-width:5.1rem;flex:1;width:5.2rem;background:var(--track);font-size:16px;font-variant-numeric:tabular-nums}
    .saved-entry input::placeholder{color:var(--muted);opacity:1}
    .saved-entry button{font-size:.8125rem;background:var(--track);color:var(--ink)}
    .saved-entry button[type=button]{color:var(--muted);background:transparent}
    .connection-card{margin-top:8px;border-top:1px solid var(--line)}
    .connection-card summary{min-height:44px;display:list-item;padding:12px 0;color:var(--ink);font-size:.875rem;font-weight:660}
    .account{padding:1px 0 8px}.account .note{margin-top:5px}
    .account .saved-entry input{min-width:8rem}
    .session-stats{display:flex;flex-wrap:wrap;gap:8px;padding-bottom:7px;color:var(--muted);font-size:.75rem}
    .session-stats b{font-weight:620}
    .footer{margin-top:5px}
    @media(prefers-color-scheme:dark){
      :host{--surface:#171717;--track:#282828;--ink:#f5f5f4;--muted:#b6b6b4;--line:#ffffff24;
        --selected:#f5f5f4;--selected-ink:#191919;--focus:#e8e8e8;--shadow:0 8px 26px #0008,0 1px 5px #0006;--red:#ff453a}
    }
    @media(max-width:350px){
      .dock .group button{padding:0 6px}.output{padding-inline:3px}.sheet{padding-inline:12px}
    }
    @media (orientation:landscape) and (max-height:500px){
      dialog{max-height:94vh;max-height:94dvh}.sheet{padding-inline:max(16px,env(safe-area-inset-left,0px),env(safe-area-inset-right,0px))}
    }
    @media(prefers-reduced-motion:reduce){*,*::backdrop{transition:none!important;animation:none!important}}
  `;
  const dock=add(root,'div','dock'),buttons=[];
  dock.setAttribute('role','region');dock.setAttribute('aria-label','Hiraku dock');
  function group(parent,label,k,items){
    const g=add(parent,'div','group');
    g.setAttribute('role','group');g.setAttribute('aria-label',label);
    for(const [v,title] of Object.entries(items)){
      const b=add(g,'button','',title);
      b.type='button';b.onclick=()=>choose(k,v);buttons.push({b,k,v});
    }
  }
  const output=add(dock,'button','output'),cap=add(output,'span','caption');
  const subtitle=add(cap,'span'),moveLabel=add(output,'span','move');
  output.type='button';
  output.setAttribute('aria-haspopup','dialog');
  const spoken=add(root,'span','sr');spoken.setAttribute('role','status');spoken.setAttribute('aria-atomic','true');
  group(dock,'Profile','personality',{tal:'Tal',hiraku:'Hikaru'});
  function iconButton(parent,title,path){
    const b=add(parent,'button','icon');
    b.type='button';b.setAttribute('aria-label',title);icon(b,path);return b;
  }
  const gear=iconButton(dock,'Settings','M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0');
  const dialog=add(root,'dialog'),sheet=add(dialog,'div','sheet');
  dialog.setAttribute('role','dialog');
  dialog.setAttribute('aria-labelledby','hk-settings-title');
  add(sheet,'div','handle').setAttribute('aria-hidden','true');
  const header=add(sheet,'header'),heading=add(header,'div');
  add(heading,'h2','','Hiraku').id='hk-settings-title';
  const active=add(heading,'span','session-profile');
  const connection=add(heading,'small','','Waiting for board'),styleStatus=add(heading,'small','style-status');
  styleStatus.hidden=true;
  const close=add(header,'button','icon sheet-close','Done');close.type='button';
  close.setAttribute('aria-label','Close settings');close.setAttribute('autofocus','');
  add(sheet,'h3','section-title','Premoves');
  const premoveCard=add(sheet,'div','section');
  const savedRow=add(premoveCard,'div','premove-row saved');
  const savedLabel=add(savedRow,'label','','Saved move');savedLabel.htmlFor='hk-saved';
  add(savedRow,'span','note','Red stays saved if blocked.');
  const savedForm=add(savedRow,'form','saved-entry');
  const savedInput=add(savedForm,'input');savedInput.id='hk-saved';savedInput.placeholder='g1f3';savedInput.maxLength=5;
  savedInput.autocapitalize='none';savedInput.spellcheck=false;
  const savedSave=add(savedForm,'button','','Save');savedSave.type='submit';
  const savedClear=add(savedForm,'button','','Clear');savedClear.type='button';
  savedClear.setAttribute('aria-label','Clear saved premove');
  const regularRow=add(premoveCard,'div','premove-row');
  const regularLabel=add(regularRow,'label','','Regular move');regularLabel.htmlFor='hk-regular';
  add(regularRow,'span','note','Gray waits. Color means checked after the reply.');
  const regularForm=add(regularRow,'form','saved-entry');
  const regularInput=add(regularForm,'input');regularInput.id='hk-regular';regularInput.placeholder='b1c3';
  regularInput.maxLength=5;regularInput.autocapitalize='none';regularInput.spellcheck=false;
  const regularSave=add(regularForm,'button','','Queue');regularSave.type='submit';
  const regularClear=add(regularForm,'button','','Clear');regularClear.type='button';
  regularClear.setAttribute('aria-label','Clear regular premove');
  const previewRow=add(premoveCard,'div','row');add(previewRow,'span','','Auto preview');
  group(previewRow,'Auto preview','autoPreview',choices.autoPreview);
  add(sheet,'h3','section-title','Play');
  const playCard=add(sheet,'div','section');
  for(const [k,title] of Object.entries({mode:'Time control',side:'Your color',position:'Dock position'})){
    const row=add(playCard,'div','row');add(row,'span','',title);group(row,title,k,choices[k]);
  }
  const strengthRow=add(playCard,'div','row');add(strengthRow,'span','','Strength preset');
  const strengthGrid=add(strengthRow,'div','group strength-grid');strengthGrid.setAttribute('role','group');
  strengthGrid.setAttribute('aria-label','Strength');
  for(const v of strengths){
    const b=add(strengthGrid,'button','',String(v));b.type='button';b.onclick=()=>choose('target',v);
    buttons.push({b,k:'target',v});
  }
  const validUci=m=>typeof m==='string'&&/^[a-h][1-8][a-h][1-8][qrbn]?$/.test(m)&&m.slice(0,2)!==m.slice(2,4);
  savedForm.onsubmit=e=>{
    e.preventDefault();const move=savedInput.value.trim().toLowerCase();
    if(!validUci(move)){
      savedInput.setCustomValidity('Enter a move like g1f3 or a7a8q');savedInput.reportValidity();return;
    }
    savedMove=move;if(regular?.uci===move)clearRegular();persistSaved();dismiss();reset();tick();
  };
  savedInput.oninput=()=>savedInput.setCustomValidity('');
  savedClear.onclick=()=>{clearSaved();reset();tick()};
  regularForm.onsubmit=e=>{
    e.preventDefault();const move=regularInput.value.trim().toLowerCase();
    if(!validUci(move)||move===savedMove){
      regularInput.setCustomValidity(move===savedMove?'That move is already saved in red':'Enter a move like b1c3 or a7a8q');
      regularInput.reportValidity();return;
    }
    regular={uci:move,stage:'queued'};dismiss();tick();
  };
  regularInput.oninput=()=>regularInput.setCustomValidity('');
  regularClear.onclick=()=>{
    const confirmed=regular?.stage==='confirmed';clearRegular();
    regularInput.value='';
    if(confirmed&&!premoveReady&&suggestion)show('ready',formatMove(uci(suggestion)),'Current suggestion');
    tick();
  };
  function clearRegular(){const wasAuto=regular?.automatic;regular=null;if(!wasAuto)regularInput.value='';}
  function clearSaved(){
    savedMove=''; savedInput.value='';premoveReady=false;
    if(game)game.armed=null;
    try{sessionStorage.removeItem(SAVED_ARROW)}catch{}
  }
  function persistSaved(){
    if(!game?.id||!savedMove)return;
    try{sessionStorage.setItem(SAVED_ARROW,JSON.stringify({id:game.id,move:savedMove}))}catch{}
  }
  function restoreSaved(){
    if(!game?.id||savedMove)return;
    try{
      const saved=JSON.parse(sessionStorage.getItem(SAVED_ARROW)||'null');
      if(saved?.id===game.id&&validUci(saved.move)){
        savedMove=saved.move;savedInput.value=saved.move;
      }
    }catch{}
  }
  const connectionCard=add(sheet,'details','connection-card');
  add(connectionCard,'summary','','Connection');
  const account=add(connectionCard,'div','account');
  const stats=add(account,'div','session-stats'),games=add(stats,'b'),elapsed=add(stats,'span');
  add(sheet,'span','note footer','Play Bots only. You play each move.');
  const label=add(account,'label','','Move Key');label.htmlFor='hk-private-key';
  const keyForm=add(account,'form','saved-entry');
  const field=add(keyForm,'input');field.id='hk-private-key';field.type='password';
  field.autocomplete='off';field.autocapitalize='none';field.spellcheck=false;field.maxLength=256;
  field.placeholder='Existing key';
  const manage=add(keyForm,'button','manage','Save key');manage.type='submit';
  const forget=add(keyForm,'button','manage','Forget');forget.type='button';
  add(account,'span','note',vault?
    'Stored by your Safari userscript manager. Arrows are only shown in Play Bots.':
    'Private storage unavailable. The key stays in this tab only.');
  keyForm.onsubmit=async e=>{
    e.preventDefault();const next=field.value.trim();if(!next)return;
    const rev=++keyRevision;
    credential=next;field.value='';
    try{if(vault)await vault.setValue(KEY_NAME,next)}catch{connection.textContent='Key kept for this tab only';}
    if(rev===keyRevision){highlight();dismiss();reset();tick();}
  };
  forget.onclick=async()=>{
    const rev=++keyRevision;credential='';field.value='';
    try{if(vault)await vault.deleteValue(KEY_NAME)}catch{}
    if(rev===keyRevision){highlight();reset();tick();}
  };
  function highlight(){
    for(const {b,k,v} of buttons)b.setAttribute('aria-pressed',String(settings[k]===v));
    const p=profiles[settings.personality];
    active.textContent=p.name+' · '+choices.mode[settings.mode]+' · '+settings.target;
    dock.classList.toggle('bottom',settings.position==='bottom');
    manage.textContent=credential?'Update key':'Save key';

    forget.hidden=!credential;
  }
  function show(state,title,detail){
    output.dataset.state=state;
    output.dataset.premove=savedMove&&title!=='Game over'?(premoveReady?'ready':'queued'):'';
    if(moveLabel.textContent!==title)moveLabel.textContent=title;
    if(subtitle.textContent!==detail)subtitle.textContent=detail;
    failed=state==='error';
    const retry=failed&&!!credential;
    if(retry)output.removeAttribute('aria-haspopup');else output.setAttribute('aria-haspopup','dialog');
    const speech=[title,detail.replace(/\s*·\s*\d+ ms$/,'')].filter(Boolean).join('. ');
    output.setAttribute('aria-label',speech+(retry?'. Retry':'. Open settings'));
    if(spoken.textContent!==speech)spoken.textContent=speech;
  }
  function showStyleStatus(reply,isDsc,candidates,name){
    const evidence=reply.style_evidence;
    const on=isDsc&&reply.selector==='profiles-v2'&&reply.personality_style==='dsc-middlegame-v1'&&
      reply.timing?.opening_hit!==true&&reply.profile_source!=='dsc-historical-opening'&&
      new Set(candidates).size>1&&(evidence?.eligible_candidates==null||evidence.eligible_candidates>1)&&
      (evidence?.source==null||['features','maia','features-plus-maia'].includes(evidence.source));
    styleStatus.hidden=!on;
    styleStatus.textContent=on?name+' style':'';
  }
  let settingsOpener=null;
  const sheetOpen=()=>dialog.open===true||dialog.getAttribute('open')!==null;
  function openSettings(opener=gear){
    updateSession();
    if(sheetOpen())return;
    settingsOpener=opener;
    if(!credential)connectionCard.open=true;
    try{
      if(typeof dialog.showModal==='function')dialog.showModal();
      else dialog.setAttribute('open','');
    }catch{dialog.setAttribute('open','');}
    gear.setAttribute('aria-expanded','true');
    close.focus?.({preventScroll:true});
  }
  function finishDismiss(){
    if(sheetOpen())return;
    field.value='';
    gear.setAttribute('aria-expanded','false');
    const opener=settingsOpener;settingsOpener=null;
    if(opener&&allowed()&&!document.hidden)opener.focus?.({preventScroll:true});
  }
  function dismiss(){
    if(typeof dialog.close==='function'&&dialog.open)dialog.close();
    else if(sheetOpen())dialog.removeAttribute('open');
    finishDismiss();
  }
  gear.setAttribute('aria-haspopup','dialog');
  gear.setAttribute('aria-expanded','false');
  gear.onclick=()=>openSettings(gear);close.onclick=dismiss;
  dialog.oncancel=e=>{e.preventDefault();dismiss()};
  dialog.onclose=finishDismiss;
  dialog.onkeydown=e=>{if(e.key==='Escape'){e.preventDefault();dismiss()}};
  dialog.onclick=e=>{if(e.target===dialog)dismiss()};
  output.onclick=()=>{if(failed&&credential){if(!nativeReady)woke=false;reset();tick()}else openSettings(output)};
  async function syncKey(){
    if(!vault)return;
    const rev=keyRevision;
    try{
      const data=await vault.getValue(KEY_NAME,'');
      if(rev===keyRevision && !credential && typeof data==='string' && data){
        credential=data;highlight();reset();tick();
      }
    }catch{}
  }
  highlight();
  let drag = null;
  header.onpointerdown = e => {
    if (!e.isPrimary || close.contains(e.target) || drag !== null) return;
    header.setPointerCapture(e.pointerId); drag = e.clientY; sheet.style.transition = 'none';
  };
  header.onpointermove = e => {
    if (drag !== null && header.hasPointerCapture(e.pointerId)) sheet.style.transform = `translateY(${Math.max(0,e.clientY-drag)}px)`;
  };
  header.onpointerup = header.onpointercancel = e => {
    if (drag === null) return;
    const down = e.clientY - drag;
    drag = null; sheet.style.transition = ''; sheet.style.transform = '';
    if (down > 64 && e.type === 'pointerup') dismiss();
  };

  const overlay = {
    svg: null, board: null,
    attach() {
      const board = findBoard();
      if (!board) return false;
      if (this.board === board && this.svg && this.svg.isConnected && board.contains(this.svg)) return true;
      const cs = getComputedStyle(board);
      if (cs.position === 'static') board.style.position = 'relative';
      let svg = board.querySelector('svg.bot-overlay');
      if (!svg) {
        svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', 'bot-overlay');
        Object.assign(svg.style, { position: 'absolute', inset: '0', width: '100%', height: '100%', pointerEvents: 'none', zIndex: '50' });
        board.insertBefore(svg, board.firstChild);
      }
      this.svg = svg; this.board = board;
      return true;
    },
    isFlipped() {
      return flipped(this.board) || this.board?.getAttribute('orientation') === 'black';
    },
    coord(sq) {
      const rect = this.board.getBoundingClientRect();
      const size = rect.width / 8;
      let f = sq & 7, r = sq >> 3;
      if (this.isFlipped()) { f = 7 - f; r = 7 - r; }
      return { x: (f + 0.5) * size, y: (r + 0.5) * size, size };
    },
    clear() { if (this.svg) this.svg.replaceChildren(); },
    arrow(from, to, color, { dashed = false, width = null } = {}) {
      if (!this.attach()) return;
      const f = this.coord(from), t = this.coord(to);
      const ns = 'http://www.w3.org/2000/svg';
      const id = 'ah' + Math.random().toString(36).slice(2, 9);
      const defs = document.createElementNS(ns, 'defs');
      const mk = document.createElementNS(ns, 'marker');
      const head=Math.max(14,Math.min(18,f.size*.37));
      mk.setAttribute('id',id);mk.setAttribute('markerUnits','userSpaceOnUse');
      mk.setAttribute('viewBox','0 0 6 6');
      mk.setAttribute('markerWidth',String(head));mk.setAttribute('markerHeight',String(head));
      mk.setAttribute('refX','4.5');mk.setAttribute('refY','3');mk.setAttribute('orient','auto');
      const pg = document.createElementNS(ns, 'polygon');
      pg.setAttribute('points','0.25,0.25 5.75,3 0.25,5.75');pg.setAttribute('fill',color);
      pg.setAttribute('stroke', '#151817');pg.setAttribute('stroke-width', '.3');
      pg.setAttribute('stroke-linejoin', 'round');
      mk.appendChild(pg); defs.appendChild(mk); this.svg.appendChild(defs);
      const dx=t.x-f.x,dy=t.y-f.y,len=Math.hypot(dx,dy)||1,trim=Math.max(head*.55,f.size*.27);
      const x2 = t.x - (dx / len) * trim, y2 = t.y - (dy / len) * trim;
      const lineWidth = width ?? Math.max(5, f.size * 0.13);
      const outline = document.createElementNS(ns,'path');
      outline.setAttribute('d',`M${f.x} ${f.y} L${x2} ${y2}`);
      outline.setAttribute('fill','none');outline.setAttribute('stroke','#151817');
      outline.setAttribute('stroke-width',String(lineWidth+2));
      outline.setAttribute('stroke-linecap',dashed?'butt':'round');outline.setAttribute('opacity','.86');
      if(dashed)outline.setAttribute('stroke-dasharray','12 9');
      this.svg.appendChild(outline);
      const ln = document.createElementNS(ns, 'line');
      ln.setAttribute('x1', f.x); ln.setAttribute('y1', f.y);
      ln.setAttribute('x2', x2);   ln.setAttribute('y2', y2);
      ln.setAttribute('stroke', color);
      ln.setAttribute('stroke-width', String(lineWidth));
      ln.setAttribute('stroke-linecap',dashed?'butt':'round');
      ln.setAttribute('marker-end', `url(#${id})`);
      ln.setAttribute('opacity', '0.9');
      if (dashed) ln.setAttribute('stroke-dasharray', '12 9');
      this.svg.appendChild(ln);
    }
  };

  const opp = c => (c === 'w' ? 'b' : 'w');
  const dirs = {n:[[-2,-1],[-2,1],[-1,-2],[-1,2],[1,-2],[1,2],[2,-1],[2,1]],
    b:[[-1,-1],[-1,1],[1,-1],[1,1]], r:[[-1,0],[1,0],[0,-1],[0,1]]};
  dirs.q = dirs.k = [...dirs.r,...dirs.b];
  function inCheck(b, side) {
    const king = b.findIndex(p=>p?.p === 'k' && p.c === side);
    return squareAttacked(b,king,side);
  }
  function squareAttacked(b, target, side) {
    for (const kind of ['n','b','r']) for (const [dr,df] of dirs[kind]) {
      for (let d=1; d<=7; d++) {
        const r = (target>>3)+d*dr, f = (target&7)+d*df;
        if (r<0 || r>7 || f<0 || f>7) break;
        const p = b[8*r+f];
        if (p && p.c !== side) {
          if (p.p === kind) return true;
          if (kind !== 'n' && (p.p === 'q' || (d === 1 && p.p === 'k'))) return true;
          if (kind === 'b' && d === 1 && p.p === 'p' && dr === (side === 'w' ? -1 : 1)) return true;
        }
        if (p || kind === 'n') break;
      }
    }
    return false;
  }
  function genMoves(state) {
    const {b,side,ep,castle} = state, moves = [], white = side === 'w';
    for (let from=0; from<64; from++) {
      if (b[from]?.c !== side) continue;
      const kind = b[from].p, r = from>>3, f = from&7;
      if (kind === 'p') {
        const step = white ? -8 : 8, ahead = from+step;
        if (ahead<0 || ahead>63) continue;
        for (const df of [0,-1,1]) {
          const to = ahead+df, capture = b[to]?.c === opp(side);
          const passant = !!df && to === ep && !b[to] && b[to-step]?.p === 'p' && b[to-step].c !== side;
          if (f+df<0 || f+df>7 || (df ? !capture && !passant : !!b[to])) continue;
          for (const promo of (to<8 || to>=56 ? 'qrbn' : ['']))
            moves.push({from,to,promo,cap:capture || passant,ep:passant});
          if (!df && r === (white ? 6 : 1) && !b[to+step]) moves.push({from,to:to+step,double:true,cap:false});
        }
      } else for (const [dr,df] of dirs[kind]) {
        for (let y=r+dr,x=f+df; y>=0 && y<8 && x>=0 && x<8; y+=dr,x+=df) {
          const to = y*8+x;
          if (b[to]?.c !== side) moves.push({from,to,cap:!!b[to]});
          if (b[to] || kind === 'n' || kind === 'k') break;
        }
      }
    }
    const home = side === 'w' ? 60 : 4;
    if (castle && b[home]?.p === 'k' && b[home].c === side && !inCheck(b, side)) {
      for (const dir of [-1,1]) {
        const right = (side === 'w' ? 'QK' : 'qk')[dir > 0 ? 1 : 0];
        const rook = b[home + (dir > 0 ? 3 : -4)];
        if (!castle.includes(right) || rook?.p !== 'r' || rook.c !== side || b[home+dir] ||
            b[home+2*dir] || (dir < 0 && b[home-3])) continue;
        if (!inCheck(applyMove(state, {from:home,to:home+dir}).b,side))
          moves.push({from:home,to:home+2*dir,castle:right,cap:false});
      }
    }
    return moves.filter(m => !inCheck(applyMove(state, m).b, side));
  }

  function applyMove(state, m) {
    const b = state.b.slice(), {from,to} = m, p = b[from];
    b[from] = null; b[to] = m.promo ? {p:m.promo,c:p.c} : p;
    if (m.ep) b[to + (p.c === 'w' ? 8 : -8)] = null;
    if (m.castle) {
      const rook = from + (to > from ? 3 : -4);
      b[(from+to)/2] = b[rook]; b[rook] = null;
    }
    let castle = state.castle || '';
    if (p.p === 'k') castle = castle.replace(p.c === 'w' ? /[KQ]/g : /[kq]/g, '');
    for (const sq of [from,to]) castle = castle.replace(({63:'K',56:'Q',7:'k',0:'q'})[sq] || '', '');
    return {b,side:opp(p.c),ep:m.double ? (from+to)/2 : null,castle};
  }

  const square = n => FILES[n & 7] + (8-(n >> 3));
  const index = s => (8-Number(s[1]))*8 + FILES.indexOf(s[0]);
  const uci = m => square(m.from)+square(m.to)+(m.promo || '');
  const start = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR';
  const pieceChar = p => !p ? '.' : p.c === 'w' ? p.p.toUpperCase() : p.p;
  const placement = b => b.map(pieceChar).join('').match(/.{8}/g).join('/').replace(/\.+/g,s=>s.length);
  const historyLimit=7; // Maia consumes the current board and up to seven previous plies.
  let previous;

  function legalEp(state){
    const to=state.ep;if(to===null || state.b[to])return null;
    const row=state.side==='w'?8:-8,captured=state.b[to+row];
    if(captured?.p!=='p'||captured.c===state.side)return null;
    for(const df of [-1,1]){
      const file=(to&7)+df,from=to+row+df,pawn=state.b[from];
      if(file>=0&&file<8&&pawn?.p==='p'&&pawn.c===state.side&&
         !inCheck(applyMove(state,{from,to,ep:true}).b,state.side))return to;
    }
    return null;
  }
  function historyAnchor(state){
    const {b,side,castle,ep,half,full}=state;
    if(!Number.isSafeInteger(half)||!Number.isSafeInteger(full)||inCheck(b,opp(side)))return false;
    let white=0,black=0,wp=0,bp=0;
    for(const [i,p] of b.entries())if(p){
      if(p.c==='w')white++;else black++;
      if(p.p==='p'){
        if(i<8||i>55)return false;
        if(p.c==='w')wp++;else bp++;
      }
    }
    if(white>16||black>16||wp>8||bp>8)return false;
    for(const [right,k,r,c] of [['K',60,63,'w'],['Q',60,56,'w'],['k',4,7,'b'],['q',4,0,'b']]){
      if(castle.includes(right)&&!(b[k]?.p==='k'&&b[k].c===c&&b[r]?.p==='r'&&b[r].c===c))return false;
    }
    if(ep!==null){
      const row=side==='w'?8:-8,p=b[ep+row];
      if((ep>>3)!==(side==='w'?2:5)||b[ep]||b[ep-row]||p?.p!=='p'||p.c===side)return false;
    }
    return true;
  }
  function extendHistory(last,state,observed){
    if(!last?.historyAnchor||!state.historyAnchor)return [];
    if(samePosition(last,state))return last.recent;
    const line=observed||observedLine(last,state);
    if(!line)return [];
    return [...last.recent,...line.map(step=>({fen:step.from.fen,move:uci(step.move)}))].slice(-historyLimit);
  }
  function samePosition(a,b){
    return a.fen===b.fen||(a.layout===b.layout&&a.side===b.side&&a.full===b.full&&
      a.half===b.half&&a.castle===b.castle&&legalEp(a)===legalEp(b));
  }
  function matchesTransition(last,state,move,ep=legalEp(state)){
    if(last.side===state.side||state.full!==last.full+Number(last.side==='b'))return false;
    const half=move.cap||last.b[move.from].p==='p'?0:last.half+1;
    if(half!==state.half)return false;
    const next=applyMove(last,move);
    return (next.castle||'-')===state.castle&&placement(next.b)===state.layout&&legalEp(next)===ep;
  }
  function advanceObserved(from,move){
    const next=applyMove(from,move),layout=placement(next.b),castle=next.castle||'-';
    const half=move.cap||from.b[move.from].p==='p'?0:from.half+1;
    const full=from.full+Number(from.side==='b');
    const fen=[layout,next.side,castle,next.ep===null?'-':square(next.ep),half,full].join(' ');
    return {...next,layout,castle,half,full,fen};
  }
  function couldFollowWithReply(first,target,mover){
    // The reply cannot add any of the first mover's pieces, and can capture at most one.
    let captured=0;
    for(let i=0;i<64;i++){
      const a=first.b[i],b=target.b[i];
      if(b?.c===mover&&(a?.c!==mover||a.p!==b.p))return false;
      if(a?.c===mover&&b?.c!==mover&&++captured>1)return false;
    }
    return true;
  }
  function observedLine(last,target){
    if(!last||last.layout===target.layout)return null;
    const exact=Number.isSafeInteger(target.full)&&Number.isSafeInteger(target.half);
    const canOne=(!target.side||target.side!==last.side)&&(!exact||target.full===last.full+Number(last.side==='b'));
    const canTwo=(!target.side||target.side===last.side)&&(!exact||target.full===last.full+1);
    if(!canOne&&!canTwo)return null;
    const endEp=exact?legalEp(target):null;
    const matches=end=>end.layout===target.layout&&(!target.side||end.side===target.side)&&
      (!exact||(end.half===target.half&&end.full===target.full&&end.castle===target.castle&&legalEp(end)===endEp));
    let found=null,budget=4096;
    for(const move of genMoves(last)){
      const mid=advanceObserved(last,move),first={from:last,move,to:mid};
      if(canOne&&matches(mid)){if(found)return null;found=[first];}
      if(!canTwo||!couldFollowWithReply(mid,target,last.side))continue;
      for(const reply of genMoves(mid)){
        if(--budget<0)return null;
        const end=advanceObserved(mid,reply);
        if(matches(end)){if(found)return null;found=[first,{from:mid,move:reply,to:end}];}
      }
    }
    return found;
  }
  function forgetHistory(){
    if(previous)previous={...previous,recent:[],historyAnchor:false};
    parsed=null;
  }

  let watched, parsed, wake, boardGeneration=0;
  const positionMutation=m=>m.target!==overlay.svg&&!overlay.svg?.contains(m.target)&&
    (m.type!=='childList'||[...m.addedNodes,...m.removedNodes].some(n=>n!==overlay.svg));
  const observer=new MutationObserver(records=>{
    if(!records.some(positionMutation))return;
    parsed=null;
    if(!wake&&!document.hidden)wake=requestAnimationFrame(()=>{wake=null;tick()});
  });
  function readPosition(board,id){
    if(watched!==board){
      observer.disconnect();
      watched=board; parsed=null;
      if(previous?.id!==id)previous=null;else forgetHistory();
      boardGeneration++;
      const options={subtree:true,childList:true,attributes:true,
        attributeFilter:['class','fen','data-fen','turn','data-turn']};
      observer.observe(board,options);
      if(board.shadowRoot)observer.observe(board.shadowRoot,options);
    }
    const raw=boardFen(board),clock=activeClockSide();
    const turn=({w:'w',white:'w',b:'b',black:'b'})[board.dataset.turn||board.getAttribute('turn')]||null;
    const rendered=renderedPosition(board);
    // Include actual squares in the cache key even when board metadata and clock
    // remain untouched. WebKit can coalesce callbacks for fast piece animations.
    const stamp=[...raw,clock,turn,rendered===false?'partial':rendered?.layout||'-'].join('|');
    if(observer.takeRecords().some(positionMutation))parsed=null;
    if(parsed?.id===id&&parsed.stamp===stamp)return parsed.state;
    // Keep the last proven board through animation frames. Invalid snapshots
    // cannot paint or send a request, but need not break legal reconstruction.
    const state=parsePosition(id,raw,clock,turn,rendered);
    parsed={id,stamp,state};
    return state;
  }
  function boardFen(board){
    return [...new Set([board.getAttribute('fen'),board.getAttribute('data-fen'),board.dataset.fen]
      .filter(s=>typeof s==='string'&&s.trim()).map(s=>s.trim()))];
  }
  function activeClockSide(){
    const sides=new Set();
    for(const clock of document.querySelectorAll('.clock-player-turn,[data-clock-running="true"]')){
      for(let node=clock,depth=0;node&&depth<3;node=node.parentElement,depth++){
        const side=color(node);if(side){sides.add(side);break;}
      }
    }
    return sides.size===1?[...sides][0]:null;
  }
  function renderedPosition(board){
    const inside=board.shadowRoot?.querySelectorAll('.piece');
    const pieces=inside?.length?inside:board.querySelectorAll('.piece');
    if(!pieces.length)return null; // No compatible piece markup, e.g. a closed shadow root.
    const b=Array(64).fill(null);
    let placed=0;
    const squareClass=/(?:^|\s)square-([1-8])([1-8])(?=\s|$)/,pieceClass=/(?:^|\s)([wb])([prnbqk])(?=\s|$)/;
    for(const el of pieces){
      const classes=el.getAttribute('class')||'';
      const pc=classes.match(pieceClass);
      const pos=classes.match(squareClass)||
        (pc?(el.closest('[class*="square-"]')?.getAttribute('class')||'').match(squareClass):null);
      if(!pos&&!pc)continue;
      if(!pos||!pc)return false; // An intermediate animation is not a complete position.
      const n=(8-Number(pos[2]))*8+Number(pos[1])-1;
      if(b[n])return false;
      b[n]={c:pc[1],p:pc[2]};placed++;
    }
    if(!placed)return null;
    const layout=placement(b);
    return (layout.match(/K/g)||[]).length===1&&(layout.match(/k/g)||[]).length===1?{layout,b}:false;
  }
  function parseExactFen(raw,id){
    const fields=raw.split(/\s+/);
    if(fields.length!==6)return null;
    const [layout,side,castle,ep,half,full]=fields;
    if(!/^[wb]$/.test(side)||!/^(K?Q?k?q?|-)$/.test(castle)||!/^(-|[a-h][36])$/.test(ep)||
       !/^\d+$/.test(half)||!/^[1-9]\d*$/.test(full))return null;
    const rows=layout.split('/').map(r=>r.replace(/[1-8]/g,n=>'.'.repeat(+n)));
    if(rows.length!==8||rows.some(r=>!/^[prnbqk.]{8}$/i.test(r))||
       (layout.match(/K/g)||[]).length!==1||(layout.match(/k/g)||[]).length!==1)return null;
    const b=[...rows.join('')].map(p=>p==='.'?null:{c:p===p.toLowerCase()?'b':'w',p:p.toLowerCase()});
    const state={id,layout,fen:fields.join(' '),b,side,castle,ep:ep==='-'?null:index(ep),half:+half,full:+full};
    return historyAnchor(state)?state:null;
  }
  const plyOf=state=>2*(state.full-1)+Number(state.side==='b');
  function parsePosition(id,raw,clock,turn,rendered){
    const last=previous?.id===id?previous:null;
    if(rendered===false)return;
    const exact=[];
    for(const fen of raw){
      const candidate=parseExactFen(fen,id);
      if(candidate&&!exact.some(p=>samePosition(p,candidate)))exact.push(candidate);
    }
    const matches=rendered?exact.filter(p=>p.layout===rendered.layout):exact;
    const active=clock||turn;
    let state,observed;
    if(matches.length===1){
      state=matches[0];
      if(rendered&&exact.some(p=>plyOf(p)>plyOf(state)&&observedLine(state,p)))return;
      // A lagging clock cannot override a unique legal transition to a new
      // exact FEN, even when the board omits compatible rendered pieces.
      if(clock&&state.side!==clock){
        observed=last?observedLine(last,state):null;
        if(!observed)return;
      }
      if(rendered&&last&&state.layout===last.layout&&state.side!==last.side)return;
    }else if(matches.length>1){
      // Prefer the newer full FEN only when the older one can legally reach it.
      const newest=matches.reduce((a,b)=>plyOf(a)>plyOf(b)?a:b);
      if(matches.every(p=>p===newest||(plyOf(p)<plyOf(newest)&&observedLine(p,newest))))state=newest;
      else if(last){
        const proven=matches.filter(p=>!!observedLine(last,p));
        if(proven.length===1)state=proven[0];
      }
      if(!state||(clock&&state.side!==clock&&!(last&&observedLine(last,state))))return;
    }else if(rendered&&last){
      if(rendered.layout===last.layout){
        // A FEN that ran ahead of the pieces isn't ready; an older FEN still
        // lagging behind an already verified board must not roll the turn back.
        if(exact.some(p=>plyOf(p)>=plyOf(last))||(!exact.length&&active&&active!==last.side))return;
        return last;
      }
      observed=observedLine(last,rendered); // Side, castling, EP and counters come from legal replay.
      if(!observed)return;
      state={...observed[observed.length-1].to,id};
      const ep=legalEp(state);
      if(ep!==state.ep){
        state.ep=ep;
        state.fen=[state.layout,state.side,state.castle,ep===null?'-':square(ep),state.half,state.full].join(' ');
      }
      if(exact.some(p=>plyOf(p)>plyOf(state)||(plyOf(p)===plyOf(state)&&!samePosition(p,state))))return;
    }else if(rendered?.layout===start&&!exact.length&&(!active||active==='w')&&
        !document.querySelectorAll('wc-move-list .node,.move-list .node,.vertical-move-list .node').length){
      state=parseExactFen(start+' w KQkq - 0 1',id);
    }else return;

    const newStart=state.layout===start&&state.side==='w'&&state.castle==='KQkq'&&state.full===1&&state.half===0;
    if(last&&plyOf(state)<plyOf(last)&&!newStart)return;
    // Keep an anchor during initial capability discovery, but don't add move
    // generation overhead once an older server is known not to accept history.
    state.historyAnchor=!woke||!!busyWarm||historyMaxPlies>0;
    state.recent=extendHistory(last,state,observed);
    return previous=state;
  }

  function updateSession(){
    try{
      const data=JSON.parse(sessionStorage.getItem('hk_tab_games')||'{}');
      const n=(data.ids||[]).length;
      games.textContent=n+' game'+(n===1?'':'s');
      elapsed.textContent=Math.floor((Date.now()-(data.since||Date.now()))/60000)+' min this tab';
    }catch{games.textContent='Session';elapsed.textContent='Private'}
  }
  function countGame(id){
    try{
      const data=JSON.parse(sessionStorage.getItem('hk_tab_games')||'null')||{since:Date.now(),ids:[]};
      if(!data.ids.includes(id)){data.ids.push(id);sessionStorage.setItem('hk_tab_games',JSON.stringify(data))}
    }catch{}
  }
  async function json(url, options, timeout, signal) {
    if(!allowed()||signal?.aborted)throw new DOMException('Cancelled','AbortError');
    const move=url===SERVER+'/move', health=url===SERVER+'/health';
    if(!move&&!health)throw Error('403');
    const controller=new AbortController();
    const abort=()=>controller.abort();
    signal?.addEventListener('abort',abort,{once:true});
    const timer=setTimeout(abort,timeout);
    try{
      const request={cache:'no-store',credentials:'omit',redirect:'error',signal:controller.signal};
      if(move){
        if(!credential)throw Error('401');
        request.method='POST';request.body=options.body;
        request.headers={'Content-Type':'application/json','X-Move-Key':credential};
      }
      const result=await fetch(url,request);
      if(!result.ok)throw Error(String(result.status));
      return await result.json();
    }finally{
      clearTimeout(timer);
      signal?.removeEventListener('abort',abort);
    }
  }

  function warm(){
    if(!allowed() || busyWarm)return busyWarm;
    woke=true;
    nativeReady=false;historyMaxPlies=0;backendSelector='';practiceControls=false;
    const seq=++health;
    connection.textContent='Starting server…';
    warmController=new AbortController();
    busyWarm=json(SERVER+'/health',{cache:'no-store'},35000,warmController.signal).then(info=>{
      if(seq!==health||!allowed())return;
      nativeReady=info.ok===true&&info.uses_stockfish===false&&[legacyBackend,dscBackend].includes(info.selector);
      if(nativeReady)backendSelector=info.selector;
      practiceControls=backendSelector===dscBackend&&info.practice_controls_version===1;
      if(nativeReady&&Number.isInteger(info.history_max_plies)&&info.history_max_plies>0)
        historyMaxPlies=Math.min(historyLimit,info.history_max_plies);
      connection.textContent=nativeReady?(practiceControls?'DSC ready':
        (backendSelector===dscBackend?'DSC':'Maia')+' · preset not applied'):'Stockfish-free API not ready';
    }).catch(()=>{if(seq===health && allowed())connection.textContent='Server did not answer'}).finally(()=>{
      busyWarm=null;warmController=null;
      if(allowed())tick();
    });
    return busyWarm;
  }

  const bottomPlayerSelector='[class*="player"][class*="bottom"]';
  const topPlayerSelector='[class*="player"][class*="top"]';
  const sessionWindow=6*60*60*1000,opponentWindow=24*60*60*1000;
  let practiceSession=null,gameRun=null;
  function readLocal(name){try{return localStorage.getItem(name)}catch{return null}}
  function writeLocal(name,value){try{localStorage.setItem(name,String(value))}catch{}}
  function readTab(name){try{return sessionStorage.getItem(name)}catch{return null}}
  function writeTab(name,value){try{sessionStorage.setItem(name,String(value))}catch{}}
  function readJson(value){try{return JSON.parse(value)}catch{return null}}
  const uuidOk=id=>typeof id==='string'&&/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(id);
  const positiveInt=v=>Number.isSafeInteger(v)&&v>0;
  function currentPracticeSession(){
    if(practiceSession)return practiceSession;
    let id=readTab('hk_session_id');
    if(!uuidOk(id)){
      try{id=typeof crypto!=='undefined'?crypto.randomUUID?.():null}catch{id=null}
      if(uuidOk(id))writeTab('hk_session_id',id);else id=null;
    }
    const stored=readJson(readTab('hk_game_state'));
    const last=stored&&stored.session===id&&positiveInt(stored.number)?stored:null;
    return practiceSession={id,last};
  }
  function savePracticeGame(run){
    const prior=practiceSession.last;
    const record={session:run.session,id:run.id,fen:run.id?'':run.fen,starting:run.starting,
      number:run.number,decision:run.decision};
    if(prior&&prior.id===record.id&&prior.fen===record.fen&&prior.starting===record.starting&&
      prior.number===record.number&&prior.decision===record.decision)return;
    practiceSession.last=record;
    writeTab('hk_game_state',JSON.stringify(record));
    if(run.session)writeLocal('hk_session_id',run.session);
    writeLocal('hk_game_number',run.number);
  }
  function practiceGame(id,state){
    const session=currentPracticeSession(),starting=state.layout===start&&state.full===1&&state.side==='w'&&state.castle==='KQkq';
    if(!gameRun||gameRun.epoch!==gameEpoch){
      const last=session.last;
      const resumed=!gameRun&&last&&!(starting&&!last.starting)&&
        (id?last.id===id:!last.id&&last.fen===state.fen);
      const decision=resumed&&last.decision&&(['Session cap','Opponent limit',''].includes(last.decision.code))?
        last.decision:null;
      gameRun={epoch:gameEpoch,session:session.id,id,fen:state.fen,starting,
        number:resumed?last.number:(last?.number||0)+1,decision,checking:false};
    }else{
      gameRun.id=id;gameRun.fen=state.fen;gameRun.starting=starting;
    }
    savePracticeGame(gameRun);
    return gameRun;
  }

  function ratingValue(el){
    const raw=el?.textContent?.trim();
    if(!raw||!/^(?:\d{1,5}|\d{1,2},\d{3})\??$/.test(raw))return null;
    const value=Number.parseInt(raw.replace(/\D/g,''),10);
    return positiveInt(value)?value:null;
  }
  function ownRating(){
    const bottom=document.querySelector(bottomPlayerSelector);
    const candidates=[document.querySelector(bottomPlayerSelector+' [class*="rating"]'),
      bottom?.querySelector('.user-tagline-rating'),bottom?.querySelector('[class*="rating"]')];
    if(!candidates[1]){
      const tagged=document.querySelector('.user-tagline-rating');
      if(tagged?.closest(bottomPlayerSelector))candidates.push(tagged);
    }
    const clock=document.querySelector('.clock-bottom');
    for(const node of [clock?.previousElementSibling,clock?.nextElementSibling]){
      if(node&&!node.closest(topPlayerSelector))candidates.push(node.querySelector('[class*="rating"]')||node);
    }
    for(const el of candidates){const value=ratingValue(el);if(value!==null)return value;}
    return null;
  }
  function ownClock(){
    const clock=document.querySelector('.clock-bottom');
    for(const el of [clock?.querySelector('[class*="time"]'),clock]){
      const match=el?.textContent?.trim().match(/^(\d{1,3}):([0-5]\d)$/);
      if(match)return (Number(match[1])*60+Number(match[2]))*1000;
    }
    return null;
  }
  function opponentUsername(){
    const scoped=document.querySelector(topPlayerSelector)||document.querySelector('.player-component.opponent');
    const candidates=[document.querySelector(topPlayerSelector+' [data-username]'),
      document.querySelector('.player-component.opponent [data-username]'),scoped?.querySelector('.user-username-component')];
    for(const el of candidates){
      const value=el?.getAttribute('data-username')||el?.textContent;
      const name=value?.trim().toLowerCase();
      if(name&&/^[a-z0-9_-]{1,32}$/.test(name))return name;
    }
    return null;
  }
  function opponentHash(name){
    if(!name||typeof crypto==='undefined'||!crypto.subtle||typeof TextEncoder==='undefined')return null;
    try{return crypto.subtle.digest('SHA-256',new TextEncoder().encode(name)).then(buffer=>
      Array.from(new Uint8Array(buffer),b=>b.toString(16).padStart(2,'0')).join(''),()=>null)}catch{return null}
  }
  function admitGame(run,hash){
    if(gameRun!==run||!allowed())return null;
    const now=Date.now();
    let since=Number(readLocal('hk_sess_start')),count=Number(readLocal('hk_sess_count'));
    if(!positiveInt(since)||since>now||now-since>sessionWindow){since=now;count=0;}
    if(!Number.isSafeInteger(count)||count<0)count=0;
    if(count>=30)return {code:'Session cap',until:since+sessionWindow};
    if(hash){
      const data=readJson(readLocal('hk_opponents')),ledger={};
      for(const [h,entries] of Object.entries(data&&typeof data==='object'?data:{})){
        if(!/^[a-f0-9]{64}$/.test(h)||!Array.isArray(entries))continue;
        const remaining=entries.filter(ts=>positiveInt(ts)&&ts<=now&&now-ts<opponentWindow).sort((a,b)=>a-b);
        if(remaining.length)ledger[h]=remaining;
      }
      const previous=ledger[hash]||[];
      if(previous.length>=2)return {code:'Opponent limit',until:previous[previous.length-2]+opponentWindow};
      ledger[hash]=[...previous,now];writeLocal('hk_opponents',JSON.stringify(ledger));
    }
    writeLocal('hk_sess_start',since);writeLocal('hk_sess_count',count+1);
    return {code:'',until:0};
  }
  function registerGame(run){
    if(run.decision?.code&&Date.now()>run.decision.until)run.decision=null;
    if(run.decision||run.checking)return;
    const digest=opponentHash(opponentUsername());
    const check=hash=>{
      if(typeof navigator!=='undefined'&&navigator.locks?.request){
        try{return navigator.locks.request('hiraku-practice-limits',()=>admitGame(run,hash))}catch{}
      }
      return admitGame(run,hash);
    };
    const settle=decision=>{
      run.checking=false;
      if(gameRun!==run||!allowed()||!decision)return;
      run.decision=decision;savePracticeGame(run);
    };
    const decision=digest?digest.then(check):check(null);
    if(decision&&typeof decision.then==='function'){
      run.checking=true;
      decision.then(settle,()=>settle(admitGame(run,null))).finally(()=>{if(allowed())tick()});
    }else settle(decision);
  }

  function moveBody(snap,personality,backend){
    const controls=backend===dscBackend&&practiceControls;
    const body={fen:snap.state.fen,personality,target_elo:controls?settings.target:profiles[personality].target,
      pipeline_version:'multipv_reweight',style_version:'tuned-v1',
      mode:settings.mode==='bullet'?'raw':'signature'};
    if(snap.side==='w'||snap.side==='b')body.side=snap.side;
    if(backend===dscBackend)body.time_control=settings.mode;
    if(controls){
      body.strength_mode='clamped';
      const rating=ownRating(),clock=ownClock();
      if(rating!==null)body.account_rating=rating;
      if(clock!==null)body.clock_ms=clock;
      if(snap.practice?.session){body.session_id=snap.practice.session;body.session_game_number=snap.practice.number;}
    }
    if(historyMaxPlies>0&&snap.state.recent.length){
      const recent=snap.state.recent.slice(-historyMaxPlies);
      body.history={root_fen:recent[0].fen,moves:recent.map(entry=>entry.move)};
    }
    return body;
  }

  function reset(){
    pending?.abort();pending=null;lastKey='';suggestion=null;drawing='';premoveReady=false;
    deferredIssue=null;boardResumeStatus=null;output.title='';overlay.clear();
    styleStatus.hidden=true;styleStatus.textContent='';
  }
  function previewPreference(state,move){
    const piece=state.b[move.from],file=move.to&7,rank=move.to>>3;
    const center=7-Math.abs(3.5-file)-Math.abs(3.5-rank);
    const home=piece.c==='w'?7:0;
    if(move.castle)return 12;
    if(piece.p==='n'||piece.p==='b')return center+((move.from>>3)===home?5:1);
    if(piece.p==='p')return center+(file===3||file===4?3:0);
    return center-(piece.p==='k'?5:1);
  }
  function pickAutomaticPreview(state,preferred=[],exclude=''){
    // Neutral preview only: cover all enumerated legal replies, not a guessed
    // reply. Deliberately skip very wide or slow positions and noisy captures.
    const began=performance.now(),within=()=>performance.now()-began<20;
    const replies=genMoves(state),limit=32;
    if(!replies.length||replies.length>limit)return null;
    const needed=Math.ceil(replies.length*.80),side=opp(state.side),pool=new Map();
    const ranks=new Map(preferred.map((move,i)=>[move,preferred.length-i]));
    for(const reply of replies){
      if(!within())return null;
      const branch=applyMove(state,reply);
      for(const move of genMoves(branch)){
        if(move.cap||move.promo)continue;
        const code=uci(move);if(code.slice(0,4)===exclude.slice(0,4))continue;
        let entry=pool.get(code);
        if(!entry)pool.set(code,entry={code,branches:[],preference:previewPreference(branch,move),prior:ranks.get(code)||0});
        entry.branches.push({branch,move});
      }
    }
    const rank=(a,b)=>b.branches.length-a.branches.length||b.prior-a.prior||b.preference-a.preference||
      (a.code<b.code?-1:a.code>b.code?1:0);
    const best=[...pool.values()].filter(entry=>entry.branches.length>=needed).sort(rank).slice(0,10);
    let winner=null,maxSafe=0;
    for(const entry of best){
      if(!within())return null;
      let safe=0;
      for(const {branch,move} of entry.branches){
        if(!squareAttacked(applyMove(branch,move).b,move.to,side))safe++;
      }
      if(safe>=needed&&safe>maxSafe){winner=entry.code;maxSafe=safe;}
      if(maxSafe===replies.length)break;
    }
    return winner;
  }
  function maybeAutomaticPreview(snap){
    if(settings.autoPreview!=='on'||regular||snap.mine||snap.side==='auto'||
      (nativeReady&&backendSelector!==dscBackend))return;
    const {board,state,side}=snap,epoch=gameEpoch;
    if(previewTrial?.epoch===epoch&&previewTrial.board===board&&previewTrial.side===side&&samePosition(previewTrial.state,state))return;
    previewTrial={epoch,board,state,side};
    const evidence=previewAdvice;
    const preferred=evidence?.epoch===epoch&&evidence.board===board&&evidence.side===side&&
      evidence.mode===settings.mode&&evidence.personality===settings.personality&&evidence.target===settings.target&&
      observedLine(evidence.state,state)?.length===1?evidence.candidates:[];
    const move=pickAutomaticPreview(state,preferred,savedMove);
    if(move)regular={uci:move,stage:'waiting',automatic:true,anchor:{board,state,side}};
  }
  function trackRegular(board,state,side){
    if(!regular)return;
    if(side==='auto'){if(regular.anchor)clearRegular();return;}
    if(['review','confirmed'].includes(regular.stage)){
      if(regular.board!==board||regular.side!==side||!samePosition(regular.state,state))clearRegular();
      return;
    }
    if(!regular.anchor){
      regular.anchor={board,state,side};
      regular.stage=state.side===side?'queued':'waiting';
      return;
    }
    const anchor=regular.anchor;
    if(anchor.board!==board||anchor.side!==side){clearRegular();return;}
    if(samePosition(anchor.state,state))return;
    const line=observedLine(anchor.state,state);
    if(regular.stage==='queued'&&state.side!==side&&line?.length===1){
      regular.anchor={board,state,side};regular.stage='waiting';return;
    }
    // Both plies may arrive between frames. Never use an ambiguous or guessed reply.
    if(state.side===side&&line?.length===(regular.stage==='waiting'?1:2)){
      regular.stage='review';regular.state=state;regular.board=board;regular.side=side;
    }else clearRegular();
  }
  function snapshot(){
    if(!allowed())return;
    const board=findBoard();if(!board){forgetHistory();return;}
    const explicitId=board.dataset.gameId||board.closest('[data-game-id]')?.dataset.gameId||
      new URLSearchParams(location.search).get('gameId')||'';
    const read=()=>readPosition(board,'practice:'+gameEpoch);
    const newGame=()=>{gameEpoch++;game=null;previous=null;parsed=null;clearSaved();clearRegular();reset()};
    if(game&&explicitId&&game.id&&explicitId!==game.id)newGame();
    let state=read();if(!state)return;
    let remountVerified=false;
    if(game&&game.board!==board){
      remountVerified=!!(explicitId&&explicitId===game.id)||samePosition(game.state,state);
      if(remountVerified){
        if(regular?.anchor?.board===game.board)regular.anchor.board=board;
        if(regular?.board===game.board)regular.board=board;
      }else{newGame();state=read();if(!state)return;}
    }
    if(game && game.layout!==start&&state.layout===start&&state.full===1&&state.side==='w'&&state.castle==='KQkq'){
      newGame();state=read();if(!state)return;
    }
    const id=explicitId||game?.id||'';
    const autoSide=settings.side==='auto'?detectSide(board,game?.autoSide):game?.autoSide;
    const side=settings.side==='auto'?autoSide:settings.side;
    const identityChanged=id!==game?.id;
    const sameBoard=game&&(game.board===board||remountVerified)&&game.side===side&&(!identityChanged||!game.id);
    const armed=sameBoard&&savedMove&&game.armed?.uci===savedMove?game.armed:null;
    // Only consume the saved move on a proven legal transition on this board.
    // Changing sides, switching games, or an opponent capture does not play it.
    const jumped=armed&&game.state.side===side&&state.side===side?observedLine(game.state,state):null;
    const played=armed&&game.state.side===side&&(matchesTransition(game.state,state,armed.move)||
      (jumped?.length===2&&uci(jumped[0].move)===armed.uci));
    game={id,board,fen:state.fen,layout:state.layout,state,side,autoSide,
      armed:armed&&samePosition(state,game.state)?armed:null};
    if(played)clearSaved();
    if(identityChanged){if(savedMove)persistSaved();else restoreSaved();}
    trackRegular(board,state,side);
    const mine=side!=='auto'&&side===state.side;
    const positionKey=[state.layout,state.side,state.castle,legalEp(state)??'-',state.half,state.full].join(' ');
    const practice=practiceGame(id,state);
    const target=practiceControls?settings.target:profiles[settings.personality].target;
    return {board,state,mine,side,practice,key:[gameEpoch,boardGeneration,positionKey,side,settings.personality,settings.mode,target,savedMove].join('|')};
  }
  function paint({board,state,mine,side}){
    const from=savedMove?index(savedMove.slice(0,2)):-1;
    const drawPremove=from>=0&&side!=='auto'&&state.b[from]?.c===side;
    const confirmed=regular?.stage==='confirmed'&&samePosition(regular.state,state);
    const manual=regular?.anchor&&side!=='auto'&&(!drawPremove||regular.uci.slice(0,4)!==savedMove.slice(0,4))&&
      state.b[index(regular.uci.slice(0,2))]?.c===side?regular.uci:'';
    const normal=mine&&!confirmed&&suggestion;
    if(!normal&&!drawPremove&&!manual){if(drawing){drawing='';overlay.clear()}return;}
    const accent=profiles[settings.personality].color;
    const boardWidth=board.getBoundingClientRect().width;
    const geometry=[boardWidth,flipped(board),board.getAttribute('orientation'),
      normal?uci(normal):'',accent,drawPremove?savedMove:'',premoveReady,manual,confirmed].join('|');
    if(drawing===geometry&&board===overlay.board&&overlay.svg?.isConnected&&overlay.svg.querySelector('line'))return;
    overlay.clear();drawing=geometry;
    const width=Math.max(7,boardWidth*.18/8);
    if(normal&&(!drawPremove||uci(normal).slice(0,4)!==savedMove.slice(0,4))&&
      (!manual||uci(normal).slice(0,4)!==manual.slice(0,4)))overlay.arrow(normal.from,normal.to,accent);
    if(manual)overlay.arrow(index(manual.slice(0,2)),index(manual.slice(2,4)),confirmed?accent:premoveGray,{dashed:!confirmed,width});
    if(drawPremove)overlay.arrow(from,index(savedMove.slice(2,4)),premoveRed,{dashed:!premoveReady,width:width+1});
  }

  const formatMove=u=>u.slice(0,2)+' → '+u.slice(2);
  let ourTurn=true,heldReply=null,boardResumeStatus=null,deferredIssue=null;
  function showBotTurn(side){
    show('idle',savedMove?formatMove(savedMove):regular?formatMove(regular.uci):'Waiting',
      savedMove?'Saved premove · bot to move':regular?.automatic?'Tentative · wait for reply':
      regular?'Regular premove · awaiting reply':side+' to move');
  }
  async function tick(){
    if(!allowed()){
      if(game||savedMove){game=null;gameEpoch++;previous=null;parsed=null;clearSaved();}
      if(regular)clearRegular();
      previewTrial=null;previewAdvice=null;boardResumeStatus=null;deferredIssue=null;
      if(lastKey||pending||suggestion||drawing)reset();
      if(woke){woke=false;nativeReady=false;historyMaxPlies=0;backendSelector='';practiceControls=false;health++;}
      warmController?.abort();
      if(sheetOpen())dismiss();
      host.hidden=true;
      return;
    }
    if(!host.isConnected && document.documentElement)document.documentElement.append(host);
    host.hidden=false;
    if(document.hidden){if(lastKey||pending||suggestion||drawing)reset();return;}
    let snap;
    try{snap=snapshot()}catch{}
    if(!snap){
      // An absent or animating board is not a new game. Hide its arrows but don't
      // discard the queue, restart inference, or paint an unverified response.
      if(drawing){drawing='';overlay.clear();}
      styleStatus.hidden=true;
      if(!boardResumeStatus)boardResumeStatus={key:lastKey,state:output.dataset.state,
        title:moveLabel.textContent,detail:subtitle.textContent};
      show('busy','Syncing board','Waiting for position');
      return;
    }
    const {state,mine,key}=snap;
    const resume=boardResumeStatus;boardResumeStatus=null;
    ourTurn=mine;
    const side=state.side==='w'?'White':'Black';
    if(!mine&&snap.side!=='auto')maybeAutomaticPreview(snap);
    if(lastKey===key){
      if(styleStatus.textContent)styleStatus.hidden=false;
      if(heldReply?.key===key&&heldReply.board===snap.board)heldReply.finish();
      if(deferredIssue?.key===key&&deferredIssue.board===snap.board){
        const {reason}=deferredIssue;deferredIssue=null;
        show('error',reason,premoveReady?'Tap to retry · red saved':'Tap to retry');
      }else if(!mine&&snap.side!=='auto')showBotTurn(side);
      else if(resume?.key===key)show(resume.state,resume.title,resume.detail);
      paint(snap);return;
    }
    if(lastKey||pending||suggestion)reset();
    if(!mine && snap.side!=='auto'){
      lastKey=key;paint(snap);showBotTurn(side);
      return;
    }
    if(snap.side==='auto'){if(lastKey)reset();show('idle','Set color','Settings');return;}
    const moves=genMoves(state);
    if(!moves.length){clearRegular();reset();lastKey=key;show('idle','Game over',side);return;}
    const saved=savedMove&&moves.find(m=>uci(m)===savedMove);
    const review=regular?.stage==='review'?regular:null;
    const planned=review&&moves.find(m=>uci(m)===review.uci);
    if(review&&!planned)clearRegular();
    if(saved){
      premoveReady=true;game.armed={uci:savedMove,move:saved};
      show('ready',formatMove(savedMove),'Saved premove · play it manually');
      if(!credential){lastKey=key;paint(snap);return;}
    }
    paint(snap);
    if(!credential){show('idle',savedMove?formatMove(savedMove):'Connect',savedMove?'Premove blocked · still saved':'Existing move key');return;}
    if(!woke){if(!saved)show('busy','Starting…','Warming the existing API');warm();return;}
    if(busyWarm){if(!saved)show('busy','Starting…','Waiting for server');return;}
    if(!nativeReady){if(!saved)show('error','API not ready','Tap to reconnect');return;}
    registerGame(snap.practice);
    const admission=snap.practice.decision;
    if(!admission){if(!saved)show('busy','Starting…','Checking practice limits');return;}
    if(admission.code){
      lastKey=key;
      show('error',admission.code,admission.code==='Session cap'?'30 games in 6 hours':'2 games in 24 hours');
      return;
    }
    // Only the actual verified own-turn board is sent. No opponent prediction.
    reset();lastKey=key;premoveReady=!!saved;paint(snap);
    const job=pending=new AbortController(),personality=settings.personality,p=profiles[personality];
    const requestMode=settings.mode,requestBackend=backendSelector,started=performance.now();
    const current=()=>{
      if(!allowed()||document.hidden||job.signal.aborted||pending!==job)return false;
      let reading;try{reading=snapshot()}catch{}
      if(!reading)return null;
      return reading?.key===key&&reading.board===snap.board;
    };
    const waitForBoard=()=>new Promise(resolve=>{
      let timeout;
      const finish=()=>{
        if(heldReply?.finish===finish)heldReply=null;
        clearTimeout(timeout);job.signal.removeEventListener('abort',finish);resolve();
      };
      heldReply={key,board:snap.board,finish};
      job.signal.addEventListener('abort',finish,{once:true});
      if(job.signal.aborted)finish();else timeout=setTimeout(finish,1800);
    });
    const defer=reason=>{if(lastKey===key&&!job.signal.aborted)deferredIssue={key,board:snap.board,reason};};
    if(!saved)show('busy',planned?formatMove(review.uci):'Thinking…',
      planned?(review.automatic?'Checking preview':'Checking regular premove'):savedMove?'Premove blocked · still saved':side);
    connection.textContent='Requesting move…';
    try{
      const body=moveBody(snap,personality,requestBackend);
      const d=await json(SERVER+'/move',{
        method:'POST', cache:'no-store',
        body:JSON.stringify(body)
      },requestMode==='bullet'?4200:11000,job.signal);
      // The reply may arrive mid-animation. Keep it until the exact FEN is observed
      // again instead of painting stale advice or making a second request.
      let ready=current();
      if(ready===null){await waitForBoard();ready=current();}
      if(ready===null){defer('Board interrupted');return;}
      if(!ready)return;
      if(d.backend_selector!==requestBackend){nativeReady=false;throw Error('Backend changed');}
      const isDsc=requestBackend===dscBackend;
      const modelOk=isDsc?
        ['profiles-v2','book'].includes(d.selector)&&d.src==='chessds'&&d.model==='dsc-23m'&&d.time_control===body.time_control:
        ['legacy','book','profiles-v2'].includes(d.selector)&&['maia','book'].includes(d.src)&&d.model===p.model;
      if(!modelOk||d.personality!==personality||d.style_version!=='tuned-v1'||d.uses_stockfish!==false||
         d.search_calls!==0||d.mode!==(requestMode==='bullet'?'raw':'signature'))throw Error('Profile mismatch');
      if(body.history&&d.history_plies!==body.history.moves.length)throw Error('History mismatch');
      const move=moves.find(m=>uci(m)===d.uci);
      if(!move)throw Error('Illegal move');
      const candidates=isDsc&&Array.isArray(d.candidates)&&d.candidates.length<=6&&
        d.candidates.every(u=>validUci(u)&&moves.some(m=>uci(m)===u))?d.candidates:[];
      if(candidates.length)previewAdvice={epoch:gameEpoch,board:snap.board,state,side:snap.side,
        personality,mode:requestMode,target:settings.target,candidates};
      const different=saved&&d.uci.slice(0,4)===savedMove.slice(0,4)?
        candidates.find(u=>u.slice(0,4)!==savedMove.slice(0,4)):null;
      suggestion=different?moves.find(m=>uci(m)===different):move;
      let accepted=false;
      if(planned&&regular===review){
        // Never confirm the preview from mere legality or from any earlier FEN.
        const recommended=isDsc?candidates.includes(review.uci):!review.automatic&&d.uci===review.uci;
        if(recommended){review.stage='confirmed';review.move=planned;accepted=true;}
        else clearRegular();
      }
      const ms=Math.round(performance.now()-started);
      const {effective_target,game_mode}=d,engine=isDsc?'DSC':'Maia';
      connection.textContent=Number.isFinite(effective_target)?engine+' · target '+effective_target+' · '+ms+' ms':
        engine+' · '+ms+' ms'+(body.strength_mode?'':' · preset not applied');
      showStyleStatus(d,isDsc,candidates,p.name);
      output.title=p.name+' · '+d.uci+' · '+ms+' ms total';
      const detail=text=>game_mode==='reduced'?'reduced game · '+text:text;
      if(saved)show('ready',formatMove(savedMove),detail(accepted?'Red ready · regular checked':'Saved premove · play it manually'));
      else if(accepted)show('ready',formatMove(review.uci),detail(review.automatic?'Preview · confirmed':'Regular premove · confirmed'));
      else show('ready',formatMove(d.uci),detail(savedMove?'Premove blocked · still saved':choices.mode[requestMode]+' · '+ms+' ms'));
      paint(snap);countGame(state.id);
    }catch(err){
      const reason=({'401':'Check key','403':'Unavailable','422':'Check board','429':'Server busy','503':'Warming up',
        'Backend changed':'API changed · reconnect',
        'Profile mismatch':'API profile mismatch','History mismatch':'API history mismatch',
        'Illegal move':'Illegal move','timeout':'Timed out'})[err.message]||(err.name==='AbortError'?'Timed out':'Offline');
      let ready=current();
      const interrupted=ready===null;
      if(interrupted){await waitForBoard();ready=current();}
      if(ready===null){defer(reason);return;}
      if(!ready)return;
      connection.textContent=reason;
      // A transport error neither disproves the move nor makes it a confirmed suggestion.
      // Keep the dashed preview on this position until manual retry or the board changes.
      if(saved&&!interrupted)show('ready',formatMove(savedMove),'Saved premove · play it manually');
      else show('error',reason,saved?'Tap to retry · red saved':'Tap to retry');
    }finally{
      if(pending===job)pending=null;
    }
  }

  window.addEventListener('storage',e=>{if(e.key?.startsWith('hk_')&&(hasOwn(settings,e.key.slice(3))||e.key.startsWith('hk_profile_'))){
    restore();restoreProfile();highlight();
    if(e.key==='hk_autoPreview'){
      if(settings.autoPreview==='off'&&regular?.automatic)clearRegular();
      previewTrial=null;tick();return;
    }
    if(regular?.automatic)clearRegular();previewTrial=null;previewAdvice=null;reset();tick();
  }});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){forgetHistory();clearRegular();previewTrial=null;previewAdvice=null;reset();}else tick()});
  setInterval(()=>{if(sheetOpen())updateSession()},1000);
  function loop(){tick();setTimeout(loop,settings.mode==='bullet'?(ourTurn?70:170):(ourTurn?120:260))}
  show('idle','Hiraku','Computer practice');
  syncKey();
  loop();
})();
