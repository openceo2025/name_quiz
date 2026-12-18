/* A player's private post-match notebook. No storage, writes or network actions. */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const dialog = $('replay'), heading = $('review-heading'), body = $('review-body');
  let match = null, phase = '', queue = [], cursor = 0, again = [], settled = false;
  let opener = null;
  const items = (s, root=document) => Array.from(root.querySelectorAll(s));
  function node(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function button(label, fn, cls) {
    const b=node('button', 'btn '+(cls || ''), label); b.type='button'; b.onclick=fn; return b;
  }
  const solved = c => !!c.pick && !c.late && c.correct.includes(c.pick);
  const answer = (c, id) => c.labels[id] || (c.options.find(o=>o.id===id)||{}).text || '画像';
  const missed = () => match.cards.map((c,i)=>solved(c) ? -1 : i).filter(i=>i>=0);
  const voice = () => {const v=node('div','review-voice'); v.setAttribute('role','status'); return v;};
  function clear() {
    close(); match=null;
    items('.review-open').forEach(b=>b.classList.add('hidden'));
  }
  function receive(m) {
    if (!Array.isArray(m.cards) || !m.cards.length) return;
    match=m;
    items('.review-open').forEach(b=>b.classList.remove('hidden'));
  }
  function close() { if (dialog.open) dialog.close(); }
  function show(from) {
    if (!match) return;
    opener=from; dialog.showModal(); summary(); heading.focus();
  }
  function title(t) { heading.textContent=t; body.replaceChildren(); dialog.scrollTop=0; }
  function summary() {
    phase='summary'; const misses=missed();
    title('自分のスコアシート');
    body.append(node('p','review-sub',match.setTitle+' / '+match.cards.length+'問'));
    const good=match.cards.filter(solved), best=good.length?Math.min(...good.map(c=>c.rt)):null;
    const stats=node('div','review-stats');
    for (const [label,value] of [['正解',good.length+' / '+match.cards.length],['最速の正解',best==null?'―':(best/1000).toFixed(2)+'秒']]) {
      const st=node('div'); st.append(node('small','',label),node('b','',value));stats.append(st);
    }
    body.append(stats);
    const list=node('ol','score-sheet');
    match.cards.forEach((c,i)=>{
      const li=node('li',solved(c)?'hit':c.pick?'miss':'pass');
      li.append(node('b','sheet-no',String(i+1).padStart(2,'0')),node('span','sheet-status',solved(c)?'○ 正解':c.late?'時間切れ':c.pick?'× お手つき':'－ 無回答'));
      const pair=node('span','sheet-pair');pair.append(node('small','',c.prompt.group+' → '+c.choiceGroup),
        node('span','',c.prompt.text || c.promptLabel || '画像'));li.append(pair,node('b','sheet-pts','+'+c.pts));list.append(li);
    });
    body.append(button(misses.length?'ミスした'+misses.length+'問に再挑戦':'全問でもう一度練習',()=>start(misses.length?misses:match.cards.map((_,i)=>i)),'primary retry-start'),
      node('p','review-note','自分だけの練習。制限時間はなく、本番の得点や順位は変わりません。'),list);
  }
  function start(indices) { queue=indices.slice();cursor=0;again=[];question(); }
  function question() {
    phase='quiz'; settled=false;
    const index=queue[cursor],c=match.cards[index];
    title('リトライ '+(cursor+1)+' / '+queue.length);
    body.append(node('div','review-sub','元の第'+(index+1)+'問　'+c.prompt.group+' → '+c.choiceGroup));
    const prompt=node('div','retry-prompt');
    if (c.prompt.img) { const im=node('img');im.src=window.HMPocket ? window.HMPocket.image(c.prompt.img) : c.prompt.img;im.alt='出題画像';prompt.append(im); }
    else prompt.append(node('strong','',c.prompt.text));
    body.append(prompt,node('p','review-ask',c.choiceGroup+'から、合うものをひとつ選ぼう。'));
    const choices=node('div','retry-grid'),out=voice();body.append(choices,out);
    c.options.forEach((o,i)=>{
      const b=button('',()=>pick(o.id),'retry-opt');
      b.append(node('small','',String(i+1)));b.dataset.opt=o.id;
      if (o.img) { const img=node('img');img.src=window.HMPocket ? window.HMPocket.image(o.img) : o.img;img.alt='選択肢'+(i+1);b.append(img); }
      else b.append(node('strong','',o.text));
      choices.append(b);
    });
    heading.focus();
    function pick(id) {
      if (settled) return;
      settled=true; const ok=c.correct.includes(id);
      if (!ok) again.push(index);
      items('.retry-opt',choices).forEach(b=>{
        const yes=c.correct.includes(b.dataset.opt);b.disabled=true;
        b.classList.toggle('yes',yes);b.classList.toggle('no',!yes && b.dataset.opt===id);
        if (yes) b.append(node('span','retry-mark','✓ 正解'));
      });
      out.textContent=(ok?'正解！ ':'もう一度覚えよう。正解：')+c.correct.map(k=>answer(c,k)).join(' / ');
      const next=button(cursor+1===queue.length?'練習結果へ':'次の復習へ',()=>{ if (++cursor<queue.length) question(); else finish(); },'primary retry-next');
      body.append(next);next.focus({preventScroll:true});
    }
  }
  function finish() {
    phase='done';title(again.length?'もうひと息！':'リトライ完了！');
    body.append(node('p','review-sub','今回の練習：'+(queue.length-again.length)+' / '+queue.length+'問 正解。本番の記録はそのまま。'));
    if (again.length) body.append(button('残り'+again.length+'問をもう一度',()=>start(again),'primary'));
    body.append(button('スコアシートに戻る',()=>{summary();heading.focus();},'ghost'));
    heading.focus();
  }
  items('.review-open').forEach(b=>b.onclick=()=>show(b));
  $('review-close').onclick=close;
  dialog.addEventListener('close',()=>{body.replaceChildren();phase='';if (opener && opener.offsetParent) opener.focus();});
  dialog.addEventListener('keydown',e=>{
    if (e.repeat || e.altKey || e.ctrlKey || e.metaKey || phase!=='quiz' || settled || !/^[1-4]$/.test(e.key)) return;
    const choice=items('.retry-opt',body)[Number(e.key)-1];if (choice) {e.preventDefault();choice.click();}
  });
  window.HMReview={receive,clear,close};
})();
