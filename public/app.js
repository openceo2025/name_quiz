/* HAYAOSHI MATCH — クライアント
 * サーバーが審判。ここでは表示と「問題が画面に出てから押すまで」の反応時間の計測だけを行う。
 * 反応時間は performance.now() 基準（rAF で表示フレームを捉え、押下は event.timeStamp）。
 */
(function () {
  'use strict';

  var $ = function (id) { return document.getElementById(id); };
  var LIMIT_DEFAULT = 10000;
  var offline = window.HMPocket || null;
  var pocketMemory = {};
  var resultMarks = [];
  var review = window.HMReview;
  function ribbon(n, current) {
    var el = $('round-ribbon');
    el.innerHTML = '';
    for (var i = 0; i < n; i++) {
      var slot = document.createElement('i');
      slot.className = resultMarks[i] || (i === current ? 'now' : '');
      slot.title = '第' + (i + 1) + '問';
      el.appendChild(slot);
    }
    el.setAttribute('aria-label', '全' + n + '問・第' + Math.max(1,current+1) + '問');
  }
  function receipt(text, state) {
    $('receipt').className = 'receipt ' + (state || '');
    $('receipt').textContent = text;
  }

  // ------------------------------------------------------------ 状態
  var S = {
    pid: null, token: null,
    sets: [], lan: [],
    room: null,            // サーバーの room state
    lb: null,              // { setId, solo: [], multi: [] }
    lbMode: 'solo',
    final: null,
  };
  var G = null;            // 進行中ゲームのクライアント状態
  var imgCache = new Map();
  var screen = 'scr-top';

  function store(k, v) {
    if (offline) return v === undefined ? pocketMemory[k] : (pocketMemory[k] = v);
    try {
      if (v === undefined) return localStorage.getItem(k);
      localStorage.setItem(k, v);
    } catch (e) { return null; }
  }
  function sess(k, v) {
    if (offline) return v === undefined ? pocketMemory[k] : (pocketMemory[k] = v);
    try {
      if (v === undefined) return sessionStorage.getItem(k);
      if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v);
    } catch (e) { return null; }
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function show(id) {
    if (screen === id) return;
    ['scr-top', 'scr-lobby', 'scr-game', 'scr-final'].forEach(function (s) {
      $(s).classList.toggle('hidden', s !== id);
    });
    screen = id;
  }
  function setStandings(open) {
    var b=$('toggle-standings');
    document.querySelector('.side').classList.toggle('expanded',open);
    b.setAttribute('aria-expanded',String(open));b.textContent=open?'成績を閉じる ▴':'みんなの成績 ▾';
  }
  $('toggle-standings').onclick=function(){setStandings(this.getAttribute('aria-expanded')!=='true');};
  var toastTO = null;
  function toast(msg) {
    var t = $('toast');
    t.textContent = msg;
    t.classList.remove('hidden');
    clearTimeout(toastTO);
    toastTO = setTimeout(function () { t.classList.add('hidden'); }, 2600);
  }
  function sec(ms) { return (ms / 1000).toFixed(2) + '秒'; }

  // ------------------------------------------------------------ 効果音（WebAudio 合成、ファイル不要）
  var AC = null;
  var muted = store('hm_muted') === '1';
  function audio() {
    if (!AC) {
      var C = window.AudioContext || window.webkitAudioContext;
      if (!C) return null;
      AC = new C();
    }
    if (AC.state === 'suspended') AC.resume();
    return AC;
  }
  function tone(freq, dur, type, vol, when, slide) {
    if (muted) return;
    var ac = audio(); if (!ac) return;
    var t0 = ac.currentTime + (when || 0);
    var o = ac.createOscillator(), g = ac.createGain();
    o.type = type || 'sine';
    o.frequency.setValueAtTime(freq, t0);
    if (slide) o.frequency.exponentialRampToValueAtTime(slide, t0 + dur);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(vol || 0.15, t0 + 0.01);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    o.connect(g); g.connect(ac.destination);
    o.start(t0); o.stop(t0 + dur + 0.02);
  }
  var sfx = {
    tick: function () { tone(1000, 0.05, 'square', 0.04); },
    intro: function () { tone(520, 0.09, 'triangle', 0.12); tone(780, 0.14, 'triangle', 0.12, 0.09); },
    go: function () { tone(1320, 0.08, 'sine', 0.1); },
    ok: function () { tone(880, 0.09, 'triangle', 0.18); tone(1320, 0.22, 'triangle', 0.18, 0.08); },
    ng: function () { tone(220, 0.28, 'sawtooth', 0.1, 0, 140); },
    other: function () { tone(1700, 0.04, 'sine', 0.035); },
    bonus: function () {
      [523, 659, 784, 1047, 1319, 1568].forEach(function (f, i) { tone(f, 0.16, 'square', 0.07, i * 0.07); });
      tone(1047, 0.6, 'triangle', 0.14, 0.45); tone(1568, 0.6, 'triangle', 0.1, 0.45);
    },
    reveal: function () { tone(660, 0.1, 'sine', 0.08); },
    drum: function () { tone(140, 0.18, 'triangle', 0.25, 0, 60); tone(880, 0.12, 'square', 0.05, 0.02); },
    fanfare: function () {
      [523, 523, 523, 698].forEach(function (f, i) { tone(f, i === 3 ? 0.6 : 0.12, 'square', 0.07, i * 0.14); });
    },
  };
  function updateMute() { $('btn-mute').setAttribute('aria-pressed', String(!muted)); $('btn-mute').setAttribute('aria-label', muted?'効果音をオン':'効果音をオフ'); $('btn-mute').textContent=muted?'♪×':'♪'; }

  // ------------------------------------------------------------ 通信
  var ws = null, retry = 0, connTO = null;
  function connect() {
    if (offline) { offline.open(function (m) { if (handlers[m.t]) handlers[m.t](m); }); return; }
    ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
    ws.onopen = function () {
      retry = 0;
      clearTimeout(connTO);
      $('conn').classList.add('hidden');
      send({ t: 'hello', pid: sess('hm_pid'), token: sess('hm_token') });
    };
    ws.onmessage = function (e) {
      var m;
      try { m = JSON.parse(e.data); } catch (err) { return; }
      var h = handlers[m.t];
      if (h) h(m);
    };
    ws.onclose = function () {
      clearTimeout(connTO);
      connTO = setTimeout(function () { $('conn').classList.remove('hidden'); }, 600);
      setTimeout(connect, Math.min(3000, 250 * (++retry)));
    };
  }
  function send(m) {
    if (offline) return offline.send(m);
    if (ws && ws.readyState === 1) { ws.send(JSON.stringify(m)); return true; }
    return false;
  }
  setInterval(function () { send({ t: 'ping', c: performance.now() }); }, 2000);

  var handlers = {
    pong: function (m) {
      var ms = performance.now() - m.c;
      var el = $('rtt');
      el.textContent = '通信 ' + ms.toFixed(0) + 'ms';
      el.classList.toggle('slow', ms > 60);
    },
    welcome: function (m) {
      S.pid = m.pid; S.token = m.token;
      sess('hm_pid', m.pid); sess('hm_token', m.token);
      S.sets = m.sets; S.lan = m.lan || [];
      if (!m.room) { review.clear(); S.room = null; G = null; show('scr-top'); }
    },
    sets: function (m) { S.sets = m.sets; if (screen === 'scr-lobby') renderLobby(); },
    error: function (m) { toast(m.msg); },
    review: function (m) { review.receive(m); },
    left: function () { review.clear(); S.room = null; G = null; setUrlRoom(null); show('scr-top'); },
    room: onRoom,
    lb: function (m) { S.lb = m; renderLb(); },
    load: onLoad,
    loadProgress: function (m) {
      if (G && G.loaded && G.qi < 0) overlayLoad('ほかの人を待っています…', '準備完了 ' + m.ready + ' / ' + m.total + ' 人');
    },
    intro: onIntro,
    q: onQ,
    verdict: onVerdict,
    answered: onAnswered,
    reveal: onReveal,
    final: onFinal,
    finalStage: onFinalStage,
  };

  // ------------------------------------------------------------ トップ
  function myName() { return $('in-name').value.trim(); }
  function needName() {
    if (myName()) { store('hm_name', myName()); return true; }
    $('in-name').focus();
    toast('ニックネームを入れてください');
    return false;
  }
  $('in-name').value = store('hm_name') || '';
  var urlRoom = new URLSearchParams(location.search).get('room');
  if (urlRoom) $('in-code').value = urlRoom.toUpperCase();
  $('btn-create').onclick = function () { if (needName()) send({ t: 'create', name: myName() }); };
  $('btn-solo').onclick = function () { if (needName()) send({ t: 'create', name: myName(), solo: true }); };
  function doJoin() {
    var code = $('in-code').value.trim().toUpperCase();
    if (code.length !== 4) { toast('4文字のルームコードを入れてください'); $('in-code').focus(); return; }
    if (needName()) send({ t: 'join', code: code, name: myName() });
  }
  $('btn-join').onclick = doJoin;
  $('in-code').addEventListener('keydown', function (e) { if (e.key === 'Enter') doJoin(); });
  $('in-name').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { if ($('in-code').value.trim()) doJoin(); else $('btn-create').click(); }
  });
  if (urlRoom) setTimeout(function () { (myName() ? $('btn-join') : $('in-name')).focus(); }, 50);

  function setUrlRoom(code) {
    if (offline) return;
    var u = new URL(location.href);
    if (code) u.searchParams.set('room', code); else u.searchParams.delete('room');
    history.replaceState(null, '', u.pathname + u.search);
  }

  // ------------------------------------------------------------ ロビー
  function isHost() { return S.room && S.room.host === S.pid; }
  function joinUrl() {
    var h = location.hostname;
    var local = h === 'localhost' || h === '127.0.0.1' || h === '[::1]';
    var base = local && S.lan[0] ? S.lan[0] : location.origin + '/';
    return base + '?room=' + S.room.code;
  }
  function onRoom(m) {
    S.room = m;
    var host = m.host === S.pid;
    document.body.classList.toggle('host', host);
    document.body.classList.toggle('guest', !host);
    document.body.classList.toggle('solo', m.solo);
    setUrlRoom(m.solo ? null : m.code);
    if (m.phase === 'lobby') {
      G = null;
      clearFinalTimers();
      show('scr-lobby');
      renderLobby();
    } else if (m.phase === 'playing') {
      if (screen !== 'scr-game') { show('scr-game'); overlayLoad('ゲームを準備中…', ''); }
      renderSide();
    }
  }
  function renderLobby() {
    var r = S.room; if (!r) return;
    $('lobby-code').textContent = r.code;
    $('lobby-code-box').classList.toggle('hidden', r.solo);
    $('lobby-url-box').classList.toggle('hidden', r.solo);
    $('lobby-solo-title').classList.toggle('hidden', !r.solo);
    if (!r.solo) $('lobby-url').textContent = joinUrl();
    $('lobby-count').innerHTML = r.solo ? '' : '<small>' + r.players.length + ' / 20</small>';
    $('lobby-players').innerHTML = r.players.map(function (p) {
      return '<li class="' + (p.pid === S.pid ? 'me ' : '') + (p.connected ? '' : 'off') + '">' +
        (p.pid === r.host ? '<span class="crown">★</span>' : '') + esc(p.name) +
        '<span class="tag">' + (p.pid === r.host && !r.solo ? 'ホスト' : '') + (p.connected ? '' : ' 接続待ち') + '</span></li>';
    }).join('');
    var host = isHost();
    $('lobby-sets').innerHTML = S.sets.map(function (s) {
      var on = s.id === r.setId;
      if (!host && !on) return '';
      return '<button class="set-item' + (on ? ' on' : '') + (s.playable ? '' : ' bad') + '" data-set="' + esc(s.id) + '">' +
        '<b>' + esc(s.title) + '</b>' +
        (s.description ? '<span class="meta">' + esc(s.description) + '</span>' : '') +
        '<span class="meta">アイテム ' + s.itemCount + '個 ／ 文字: ' + esc(s.textGroups.join('・') || 'なし') +
        ' ／ 画像: ' + esc(s.imageGroups.join('・') || 'なし') + '</span>' +
        (s.playable ? '' : '<span class="err">' + esc(s.errors.join(' / ')) + '</span>') + '</button>';
    }).join('') || '<p class="wait">sets フォルダに問題セットがありません</p>';
    var cur = S.sets.filter(function (s) { return s.id === r.setId; })[0];
    $('btn-start').disabled = !cur || !cur.playable;
    renderLb();
  }
  $('lobby-sets').addEventListener('click', function (e) {
    var b = e.target.closest('.set-item');
    if (b && isHost() && b.dataset.set !== S.room.setId) send({ t: 'set', setId: b.dataset.set });
  });
  $('btn-start').onclick = function () { audio(); send({ t: 'start' }); };
  $('btn-leave').onclick = function () { send({ t: 'leave' }); };
  $('btn-rescan').onclick = function () { send({ t: 'rescan' }); toast('素材を読み直しています…'); };
  $('btn-copy').onclick = function () {
    var url = joinUrl();
    var done = function () { toast('参加URLをコピーしました'); };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(url).then(done, fallback);
    else fallback();
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = url; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); done(); } catch (e) { toast(url); }
      ta.remove();
    }
  };
  $('lb-tabs').addEventListener('click', function (e) {
    var b = e.target.closest('.tab'); if (!b) return;
    S.lbMode = b.dataset.mode;
    renderLb();
  });
  function lbHtml(list, highlight) {
    if (!list || !list.length) return '<li class="empty">まだ記録がありません</li>';
    return list.map(function (e, i) {
      return '<li class="' + (highlight && highlight[e.id] ? 'new' : '') + '"><span class="r">' + (i + 1) + '</span>' +
        '<span class="n">' + esc(e.name) + '<small>' + e.correct + '問正解 ・ ' + esc(e.at) + '</small></span>' +
        '<span class="s">' + e.score + '</span></li>';
    }).join('');
  }
  function renderLb() {
    if (!S.room) return;
    var mode = S.room.solo ? 'solo' : S.lbMode;
    Array.prototype.forEach.call($('lb-tabs').children, function (b) {
      b.classList.toggle('on', b.dataset.mode === mode);
    });
    $('lb-tabs').classList.toggle('hidden', !!S.room.solo);
    var set = S.sets.filter(function (s) { return s.id === S.room.setId; })[0];
    $('lb-set-title').textContent = set ? set.title : '';
    var ok = S.lb && S.lb.setId === S.room.setId;
    $('lb-list').innerHTML = ok ? lbHtml(S.lb[mode]) : '';
  }

  // ------------------------------------------------------------ 読み込み
  function overlay(html, cls) {
    $('ov-inner').className = 'ov-inner ' + (cls || '');
    $('ov-inner').innerHTML = html;
    $('overlay').classList.remove('hidden');
  }
  function hideOverlay() { $('overlay').classList.add('hidden'); }
  function overlayLoad(main, sub) {
    overlay('<div class="ov-load">' + esc(main) + '<div class="sub">' + esc(sub || '') + '</div></div>');
  }

  function getImg(url) {
    var img = imgCache.get(url);
    if (!img) {
      img = new Image();
      img.decoding = 'async';
      img.draggable = false;
      img.src = offline ? offline.image(url) : url;
      imgCache.set(url, img);
    }
    return img;
  }

  function onLoad(m) {
    show('scr-game');
    if (G && G.gid === m.gid) {             // 再接続: 読み込み済みなら準備完了だけ伝え直す
      if (G.loaded) send({ t: 'ready', gid: m.gid });
      return;
    }
    review.clear(); resultMarks = []; ribbon(m.total, 0);
    G = { gid: m.gid, total: m.total, multi: m.multi, loaded: false, q: null, qi: -1,
          shownAt: null, locked: true, mine: null, answered: {}, timerRAF: 0, lastTick: 0, results: null };
    $('hud-qt').textContent = m.total;
    $('hud-qn').textContent = '-';
    $('hud-bonus').classList.add('hidden');
    $('side-foot').classList.add('hidden');
    $('hud-score').textContent = '0';
    setHudRank(0, 0);
    clearStage();
    renderSide();
    var total = m.images.length, done = 0;
    overlayLoad('画像を読み込み中…', '0 / ' + total);
    var gid = m.gid;
    Promise.all(m.images.map(function (u) {
      return getImg(u).decode().catch(function () {}).then(function () {
        done++;
        if (G && G.gid === gid && !G.loaded && G.qi < 0) overlayLoad('画像を読み込み中…', done + ' / ' + total);
      });
    })).then(function () {
      if (!G || G.gid !== gid) return;
      G.loaded = true;
      if (G.qi < 0) overlayLoad('ほかの人を待っています…', '');
      send({ t: 'ready', gid: gid });
    });
  }

  // ------------------------------------------------------------ 出題
  function clearStage() {
    $('prompt-chip').textContent = '';
    $('prompt-body').className = 'prompt-body';
    $('prompt-body').innerHTML = '';
    $('prompt-label').classList.add('hidden');
    $('ask').innerHTML = '';
    $('choices').innerHTML = '';
    stopTimer();
    $('timer-bar').style.transform = 'scaleX(1)';
    $('timer-bar').classList.remove('low');
    $('timer-num').textContent = (LIMIT_DEFAULT / 1000).toFixed(1);
  }

  function onIntro(m) {
    if (!G) return;
    show('scr-game');
    clearStage();
    setStandings(false);
    $('side-foot').classList.add('hidden');
    $('side-title').textContent = 'プレイヤー';
    G.answered = {};
    G.results = null;
    renderSide();
    G.qi = m.qi; G.q = null; G.locked = true;
    $('hud-qn').textContent = m.qi + 1;
    $('hud-bonus').classList.toggle('hidden', !m.bonus);
    var last = m.qi === m.total - 1;
    if (m.bonus) {
      overlay('<div class="b1">BONUS!</div><div class="b2">得点 <em>2倍</em>！</div>' +
              '<div class="b3">第' + (m.qi + 1) + '問' + (last ? '（最終問題）' : '') + '</div>', 'ov-bonus');
      var burst = document.createElement('div');
      burst.className = 'burst';
      $('scr-game').appendChild(burst);
      setTimeout(function () { burst.remove(); }, 3000);
      sfx.bonus();
    } else {
      overlay('<div class="ov-qn">' + (last ? '最終問題' : '第' + (m.qi + 1) + '問') +
              '<small>' + (m.qi + 1) + ' / ' + m.total + '</small></div>');
      sfx.intro();
    }
  }

  function onQ(m) {
    if (!G) return;
    show('scr-game');
    hideOverlay();
    $('side-foot').classList.add('hidden');
    $('side-title').textContent = 'プレイヤー';
    G.q = m; G.qi = m.qi; G.limit = m.limit || LIMIT_DEFAULT;
    G.mine = null; G.locked = false; G.shownAt = null; G.results = null;
    G.answered = {};
    (m.answered || []).forEach(function (a) { G.answered[a.pid] = a.correct; });
    $('hud-qn').textContent = m.qi + 1;
    $('hud-bonus').classList.toggle('hidden', !m.bonus);

    ribbon(m.total, m.qi);
    receipt('早押し受付中 · ひとつ選ぼう');
    // 提示
    var pb = $('prompt-body');
    $('prompt-chip').textContent = m.prompt.group;
    $('prompt-label').classList.add('hidden');
    if (m.prompt.kind === 'text') {
      pb.className = 'prompt-body text';
      pb.textContent = m.prompt.text;
      $('ask').innerHTML = '<b>' + esc(m.choiceGroup) + '</b> から選んでください';
    } else {
      pb.className = 'prompt-body img';
      pb.innerHTML = '';
      pb.appendChild(getImg(m.prompt.img));
      $('ask').innerHTML = 'この画像の <b>' + esc(m.choiceGroup) + '</b> は？';
    }
    // 選択肢
    var ch = $('choices');
    ch.className = 'choices';
    ch.innerHTML = '';
    m.options.forEach(function (o, i) {
      var b = document.createElement('button');
      b.className = 'choice ' + (o.img ? 'img' : 'txt' + (o.text.length > 7 ? ' long' : ''));
      b.dataset.opt = o.id;
      b.innerHTML = '<kbd class="key">' + (i + 1) + '</kbd>';
      if (o.img) b.appendChild(getImg(o.img));
      else b.appendChild(document.createTextNode(o.text));
      b.setAttribute('aria-label', (i + 1) + '番 ' + (o.text || '画像の選択肢'));
      ch.appendChild(b);
    });
    renderSide();

    if (m.yours) {
      G.mine = m.yours.opt;
      lockChoices();
      markChoice(m.yours.opt, m.yours.correct ? 'good' : 'bad');
      receipt(m.yours.correct ? '正解 · 締め切りを待っています' : '回答済み · 締め切りを待っています');
    }
    // 表示フレームを捉えてから計測開始
    // 通常は次の描画フレームで開始。タブが裏にあって rAF が止まっていても 100ms で開始する
    var begun = false;
    function begin() {
      if (begun || !G || G.q !== m || G.results) return;
      begun = true;
      G.shownAt = performance.now() - (m.elapsed || 0);
      if (!m.elapsed) sfx.go();
      startTimer();
    }
    requestAnimationFrame(begin);
    setTimeout(begin, 100);
  }

  function choiceEl(opt) { return $('choices').querySelector('.choice[data-opt="' + opt + '"]'); }
  function lockChoices() { G.locked = true; $('choices').classList.add('locked'); }
  function markChoice(opt, cls) { var el = choiceEl(opt); if (el) el.classList.add(cls); }

  function pick(opt, ts) {
    if (!G || G.locked || G.shownAt == null || !G.q) return;
    if (!(ts > 0) || ts > performance.now() + 5) ts = performance.now();
    var rt = Math.max(0, ts - G.shownAt);
    if (rt > G.limit) return;
    if (!send({ t: 'answer', qi: G.qi, opt: opt, rt: Math.round(rt * 10) / 10 })) { receipt('接続を待っています。復帰後にもう一度押してください。', 'miss'); return; }
    G.mine = opt;
    lockChoices();
    markChoice(opt, 'picked');
    receipt('回答を送信中…');
  }
  // Mouse keeps the native buzzer's press timing; touch/pen confirms on
  // release on the original button, timed at first contact, never on a scroll.
  var pointer = null;
  var pressedStyle = function(b, yes) { if (b) b.classList.toggle('pressed',yes); };
  function dropContact() { if (pointer) pressedStyle(pointer.b,false); pointer=null; }
  $('choices').addEventListener('pointerdown', function (e) {
    if (e.button !== 0 || !e.isPrimary) return;
    var b = e.target.closest('.choice'); if (!b) return;
    audio();
    if (e.pointerType === 'mouse') { pick(b.dataset.opt, e.timeStamp); return; }
    dropContact(); pressedStyle(b,true);
    pointer = { id:e.pointerId, q:G && G.q, b:b, t:e.timeStamp, x:e.clientX, y:e.clientY };
  });
  $('choices').addEventListener('pointermove', function (e) {
    if (pointer && e.pointerId === pointer.id &&
        Math.hypot(e.clientX-pointer.x, e.clientY-pointer.y) > 16) dropContact();
  });
  $('choices').addEventListener('pointercancel', dropContact);
  $('choices').addEventListener('pointerup', function (e) {
    var p = pointer; if (!p || p.id !== e.pointerId) return;
    dropContact();
    var hit = document.elementFromPoint(e.clientX,e.clientY);
    if (hit && p.b.contains(hit) && G && G.q === p.q) pick(p.b.dataset.opt,p.t);
  });
  $('choices').addEventListener('click', function (e) {
    var b = e.target.closest('.choice');
    if (b && e.detail === 0) { audio(); pick(b.dataset.opt, performance.now()); }
  });
  document.addEventListener('keydown', function (e) {
    if (e.repeat || e.isComposing || $('replay').open || e.target.tagName === 'INPUT') return;
    if (e.key === 'Enter' && e.target.closest('button:not(.choice)') && e.target.offsetParent) return;
    if (screen === 'scr-game' && G && G.q && /^[1-4]$/.test(e.key)) {
      var o = G.q.options[+e.key - 1];
      if (o) { audio(); pick(o.id, e.timeStamp); }
    } else if (e.key === 'Enter' && screen === 'scr-game' && isHost() && !$('side-foot').classList.contains('hidden')) {
      send({ t: 'next' });
    } else if (e.key === 'Enter' && screen === 'scr-final' && isHost() && !$('btn-final-next').classList.contains('hidden')) {
      send({ t: 'next' });
    }
  });

  function judge(text, cls) {
    var el = document.createElement('div');
    el.className = 'judge ' + cls;
    el.textContent = text;
    document.body.appendChild(el);
    setTimeout(function () { el.remove(); }, 700);
  }

  function onVerdict(m) {
    if (!G || m.qi !== G.qi) return;
    G.mine = m.opt;
    lockChoices();
    var el = choiceEl(m.opt);
    if (el) el.classList.remove('picked');
    if (m.correct) { markChoice(m.opt, 'good'); judge('正解！', 'ok'); sfx.ok(); }
    else { markChoice(m.opt, 'bad'); judge(m.late ? '時間切れ' : 'お手つき', 'ng'); sfx.ng(); }
    receipt((m.correct ? '正解' : m.late ? '時間切れ' : 'お手つき') + ' · 全員の回答を待っています', m.correct ? 'hit' : 'miss');
    G.answered[S.pid] = m.correct;
    renderSide();
  }
  function onAnswered(m) {
    if (!G || m.qi !== G.qi) return;
    G.answered[m.pid] = m.correct;
    if (m.pid !== S.pid) sfx.other();
    renderSide();
  }

  // ------------------------------------------------------------ タイマー
  function startTimer() {
    stopTimer();
    G.lastTick = 4;
    var bar = $('timer-bar'), num = $('timer-num');
    function frame() {
      if (!G || G.shownAt == null) return;
      var left = Math.max(0, G.limit - (performance.now() - G.shownAt));
      bar.style.transform = 'scaleX(' + (left / G.limit) + ')';
      bar.classList.toggle('low', left < 3000);
      num.textContent = (left / 1000).toFixed(1);
      var s = Math.ceil(left / 1000);
      if (s < G.lastTick && s >= 1 && s <= 3) { G.lastTick = s; sfx.tick(); }
      if (left <= 0) {
        if (!G.locked) { lockChoices(); judge('時間切れ', 'ng'); }
        G.timerRAF = 0;
        return;
      }
      G.timerRAF = requestAnimationFrame(frame);
    }
    G.timerRAF = requestAnimationFrame(frame);
  }
  function stopTimer() {
    if (G && G.timerRAF) { cancelAnimationFrame(G.timerRAF); G.timerRAF = 0; }
  }

  // ------------------------------------------------------------ 結果（各問）
  function onReveal(m) {
    if (!G) return;
    stopTimer();
    lockChoices();
    G.results = m;
    var sc = {};
    m.standings.forEach(function (s) { sc[s.pid] = s.score; });
    if (S.room) S.room.players.forEach(function (p) { if (p.pid in sc) p.score = sc[p.pid]; });
    sfx.reveal();
    var q = G.q;
    var mine = m.results.find(function (r) { return r.pid === S.pid; });
    if (mine) {
      G.mine = mine.opt;
      resultMarks[m.qi] = mine.correct ? 'hit' : mine.opt ? 'miss' : 'pass';
      ribbon(m.total,m.qi);
      var answerNames = m.correct.map(function (id) {
        var o = q && q.options.find(function (o) { return o.id === id; });
        return (m.labels && m.labels[id]) || (o && o.text) || '';
      }).filter(Boolean).join(' / ');
      receipt(mine.correct ? '✓ 正解　+' + mine.pts + '点 · ' + sec(mine.rt) :
        (mine.late ? '時間切れ' : mine.opt ? 'お手つき' : '無回答') + '　正解：' + answerNames, mine.correct ? 'hit' : 'miss');
    }
    var byOpt = {};
    m.results.forEach(function (r) { if (r.opt) (byOpt[r.opt] = byOpt[r.opt] || []).push(r); });
    Array.prototype.forEach.call($('choices').children, function (b) {
      var id = b.dataset.opt;
      var ok = m.correct.indexOf(id) >= 0;
      b.classList.remove('picked');
      b.classList.add(ok ? 'good' : 'dim');
      if (!ok && id === G.mine) { b.classList.remove('dim'); b.classList.add('bad'); }
      if (ok) b.insertAdjacentHTML('beforeend', '<span class="mark ok">正解</span>');
      if (m.labels && m.labels[id]) b.insertAdjacentHTML('beforeend', '<span class="lbl">' + esc(m.labels[id]) + '</span>');
      var who = (byOpt[id] || []).map(function (r) {
        return '<span class="' + (r.correct ? 'ok' : 'ng') + '">' + esc(r.name) + ' ' + (r.rt / 1000).toFixed(2) + '</span>';
      }).join('');
      if (who) b.insertAdjacentHTML('beforeend', '<div class="who">' + who + '</div>');
    });
    if (m.promptLabel && q && q.prompt.kind === 'image') {
      $('prompt-label').textContent = '＝ ' + m.promptLabel;
      $('prompt-label').classList.remove('hidden');
    }
    $('side-title').innerHTML = '第' + (m.qi + 1) + '問の結果' + (m.bonus ? ' <span class="gold">×2</span>' : '');
    renderSide();
    var me = m.standings.filter(function (s) { return s.pid === S.pid; })[0];
    if (me) $('hud-score').textContent = me.score;
    if (me) setHudRank(rankIn(m.standings, S.pid), m.standings.length);
    // 次へ
    $('btn-next').innerHTML = (m.last ? '結果発表へ' : '次の問題へ') + ' <kbd>Enter</kbd>';
    $('side-foot').classList.remove('hidden');
    var bar = $('rv-auto');
    bar.style.transition = 'none';
    bar.style.transform = 'scaleX(1)';
    void bar.offsetWidth;
    bar.style.transition = 'transform ' + m.auto + 'ms linear';
    bar.style.transform = 'scaleX(0)';
  }

  // 順位はサーバーと同じ並び（得点 → 正解数 → 正解時間の合計）。3つとも同じ人どうしは同じ順位にする
  // （全員0点のときに誰かだけ「5位」と出ないように）
  function rankIn(standings, pid) {
    var me = standings.filter(function (s) { return s.pid === pid; })[0];
    if (!me) return 0;
    return 1 + standings.filter(function (s) {
      return s.score > me.score || (s.score === me.score && (s.correct > me.correct ||
        (s.correct === me.correct && s.rtSum < me.rtSum)));
    }).length;
  }

  // 右上の暫定順位（各問の結果が出るたびに更新）
  function setHudRank(rank, n) {
    var b = $('hud-rank');
    var prev = G ? G.rank : 0;
    b.textContent = rank > 0 ? rank + '位' : '-';
    $('hud-rank-n').textContent = rank > 0 ? '/' + n + '人' : '';
    b.classList.remove('up');
    if (G && prev && rank > 0 && rank < prev) { void b.offsetWidth; b.classList.add('up'); }
    if (G) G.rank = rank;
  }

  // サイドのプレイヤー一覧（出題中は回答状況、結果中はこの問題の成績と合計）
  function renderSide() {
    var r = S.room; if (!r) return;
    var conn = {};
    r.players.forEach(function (p) { conn[p.pid] = p.connected; });
    var html;
    if (G && G.results) {
      var res = {};
      G.results.results.forEach(function (x) { res[x.pid] = x; });
      html = G.results.standings.map(function (s, i) {
        var x = res[s.pid] || {};
        var d = x.correct ? '<span class="ok">' + (x.rank && G.multi ? x.rank + '着 ' : '') + '正解 ' + sec(x.rt) + '</span>' :
          x.opt ? '<span class="ng">' + (x.late ? '時間切れ' : 'お手つき') + '</span>' : '<span>無回答</span>';
        return '<li class="' + (s.pid === S.pid ? 'me ' : '') + (conn[s.pid] === false ? 'off ' : '') +
          (x.correct ? 'ans-ok' : x.opt ? 'ans-ng' : '') + '"><span class="r">' + (i + 1) + '</span>' +
          '<span class="n">' + esc(s.name) + '</span><span class="s">' + s.score + '</span>' +
          '<span class="d">' + d + '<span class="pt">' + (x.pts ? '+' + x.pts : '+0') + '</span></span></li>';
      }).join('');
    } else {
      var ps = r.players.slice().sort(function (a, b) { return b.score - a.score; });
      html = ps.map(function (p, i) {
        var a = G ? G.answered[p.pid] : undefined;
        var d = a === true ? '<span class="ok">正解！</span>' : a === false ? '<span class="ng">×</span>' : '<span>…</span>';
        return '<li class="' + (p.pid === S.pid ? 'me ' : '') + (p.connected ? '' : 'off ') +
          (a === true ? 'ans-ok' : a === false ? 'ans-ng' : '') + '"><span class="r">' + (i + 1) + '</span>' +
          '<span class="n">' + esc(p.name) + '</span><span class="s">' + p.score + '</span>' +
          '<span class="d">' + (G && G.q && !G.results ? d : '') + '</span></li>';
      }).join('');
      var me = r.players.filter(function (p) { return p.pid === S.pid; })[0];
      if (me && !(G && G.results)) $('hud-score').textContent = me.score;
      if (me && G && !G.rank && ps.some(function (p) { return p.score > 0; })) {   // 再接続直後
        setHudRank(1 + ps.filter(function (p) { return p.score > me.score; }).length, ps.length);
      }
    }
    $('side-players').innerHTML = html;
  }

  $('btn-next').onclick = function () { send({ t: 'next' }); };
  $('btn-abort').onclick = function () {
    if (confirm('ゲームを中断してロビーに戻りますか？')) send({ t: 'lobby' });
  };
  $('btn-mute').onclick = function () { muted = !muted; store('hm_muted', muted ? '1' : '0'); updateMute(); };
  updateMute();

  // ------------------------------------------------------------ 最終結果
  // 1) 今回の順位: 3位→2位→1位 が上から降ってくる（下位の人は全員には出さない。自分の順位は自分にだけ控えめに）
  // 2) ハイスコアランキング: 今回の誰かがランクインしたときだけ（ホストの「次へ」で進む）
  // 3) ロビーへ
  var finalTimers = [];
  function later(fn, ms) { finalTimers.push(setTimeout(fn, ms)); }
  function clearFinalTimers() { finalTimers.forEach(clearTimeout); finalTimers = []; }

  function onFinal(m) {
    S.final = m;
    stopTimer();
    hideOverlay();
    clearFinalTimers();
    show('scr-final');
    S.lb = { setId: m.setId, solo: m.lb.solo, multi: m.lb.multi };
    S.lbMode = m.mode;
    G = null;
    var label = m.setTitle + (m.mode === 'solo' ? ' ／ ソロ' : ' ／ 対戦');
    $('final-set').textContent = label;
    $('rank-set').textContent = label;
    if (m.stage === 'ranking') showRanking(m.instant);
    else showPodium(m.instant);
  }

  function finalFoot(visible) {
    var m = S.final;
    var btn = $('btn-final-next');
    var toRanking = m.stage !== 'ranking' && Object.keys(m.records).length > 0;
    btn.innerHTML = (toRanking ? 'ハイスコアランキングへ' : 'ロビーへ') + ' <kbd>Enter</kbd>';
    btn.classList.toggle('hidden', !visible);
    $('final-wait').classList.toggle('hidden', !visible);
  }

  function plateHtml(s, rank, cls) {
    return '<div class="plate m' + rank + (cls || '') + '"><div class="p-rank">' + rank +
      '<small>' + (rank === 1 ? 'CHAMPION' : 'PLACE') + '</small></div>' +
      '<div class="p-name">' + esc(s.name) + (s.pid === S.pid ? '<span class="you">あなた</span>' : '') + '</div>' +
      '<div class="p-score"><b>' + s.score + '</b><small>' + s.correct + '問正解</small></div></div>';
  }

  function showPodium(instant) {
    var m = S.final;
    $('final-podium').classList.remove('hidden');
    $('final-ranking').classList.add('hidden');
    finalFoot(false);
    var stack = $('stack');
    stack.innerHTML = '';
    var mr = $('my-rank');
    mr.className = 'my-rank';
    mr.innerHTML = '';
    var st = m.standings;
    var steps = [];
    if (st.length === 1) {
      steps.push({ delay: 700, run: function (cls) {
        var s = st[0];
        stack.innerHTML = '<div class="plate solo' + cls + '"><div class="p-name">' + esc(s.name) + '</div>' +
          '<div class="p-score"><b>' + s.score + '</b><small>' + s.correct + ' / 10 問正解</small></div></div>';
        if (!cls) { burst(1); sfx.fanfare(); }
      } });
    } else {
      var top = st.slice(0, 3);
      for (var i = top.length - 1; i >= 0; i--) {
        (function (s, rank) {
          steps.push({ delay: rank === 1 ? 2300 : (rank === top.length ? 800 : 1500), run: function (cls) {
            stack.insertAdjacentHTML('afterbegin', plateHtml(s, rankIn(st, s.pid), cls));
            if (!cls) {
              burst(rank);
              if (rank === 1) sfx.fanfare(); else sfx.drum();
            }
          } });
        })(top[i], i + 1);
      }
    }
    function done() {
      var me = st.filter(function (s) { return s.pid === S.pid; })[0];
      if (st.length > 1 && me) {
        mr.innerHTML = 'あなたの順位<b>' + rankIn(st, S.pid) + '位</b>／ ' + st.length + '人中 ・ ' + me.score + '点（' + me.correct + '問正解）';
        mr.classList.add('show');
      }
      finalFoot(true);
    }
    if (instant) {
      steps.forEach(function (step) { step.run(' instant'); });
      done();
      return;
    }
    var t = 0;
    steps.forEach(function (step) { t += step.delay; later(function () { step.run(''); }, t); });
    later(done, t + 900);
  }

  function showRanking(instant) {
    var m = S.final;
    $('final-podium').classList.add('hidden');
    $('final-ranking').classList.remove('hidden');
    finalFoot(false);
    var ids = {};
    Object.keys(m.records).forEach(function (k) { ids[m.records[k].id] = true; });
    var list = m.lb[m.mode] || [];
    $('final-lb').innerHTML = list.length ? list.map(function (e, i) {
      var isNew = ids[e.id];
      return '<li class="' + (isNew ? 'new' : '') + '" style="animation-delay:' + (instant ? 0 : 150 + i * 90) + 'ms">' +
        '<span class="r">' + (i + 1) + '</span>' +
        '<span class="n">' + esc(e.name) + (isNew ? '<span class="badge">NEW!</span>' : '') + '<small>' + esc(e.at) + '</small></span>' +
        '<span class="c">' + e.correct + '問正解</span><span class="s">' + e.score + '</span></li>';
    }).join('') : '<li class="empty">まだ記録がありません</li>';
    if (instant) { finalFoot(true); return; }
    later(function () { burst(1); sfx.fanfare(); }, 150 + list.length * 90);
    later(function () { finalFoot(true); }, 600 + list.length * 90);
  }

  function onFinalStage(m) {
    if (!S.final) return;
    S.final.stage = m.stage;
    clearFinalTimers();
    if (m.stage === 'ranking') showRanking(false);
  }

  $('btn-final-next').onclick = function () { send({ t: 'next' }); };

  // クラッカー（World Tap と同じ紙吹雪）
  var fxParts = [], fxRAF = 0;
  function burst(rank) {
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    var cv = $('fx');
    cv.width = cv.clientWidth; cv.height = cv.clientHeight;
    var n = rank === 1 ? 170 : rank === 2 ? 90 : 55;
    var colors = rank === 1 ? ['#ffd54a', '#fff2b8', '#ffb648', '#ff5c8a', '#4fd8ff', '#fff'] :
      rank === 2 ? ['#d7e2f5', '#ffffff', '#9fb4dd'] : ['#e39a5c', '#ffcb9a', '#b8703a'];
    var origins = rank === 1 ? [[0.1, 1.0], [0.9, 1.0], [0.5, 0.95]] : [[0.18, 1.0], [0.82, 1.0]];
    for (var i = 0; i < n; i++) {
      var o = origins[i % origins.length];
      var ang = -Math.PI / 2 + (Math.random() - 0.5) * (rank === 1 ? 1.5 : 1.1);
      var sp = (rank === 1 ? 11 : 8) + Math.random() * (rank === 1 ? 12 : 8);
      fxParts.push({
        x: o[0] * cv.width, y: o[1] * cv.height,
        vx: Math.cos(ang) * sp, vy: Math.sin(ang) * sp,
        g: 0.22 + Math.random() * 0.12,
        w: 5 + Math.random() * (rank === 1 ? 8 : 5), h: 3 + Math.random() * 6,
        rot: Math.random() * Math.PI, vr: (Math.random() - 0.5) * 0.3,
        c: colors[(Math.random() * colors.length) | 0], life: 0, max: 110 + Math.random() * 70,
      });
    }
    if (!fxRAF) fxRAF = requestAnimationFrame(fxStep);
  }
  function fxStep() {
    var cv = $('fx'), ctx = cv.getContext('2d');
    ctx.clearRect(0, 0, cv.width, cv.height);
    for (var i = fxParts.length - 1; i >= 0; i--) {
      var p = fxParts[i];
      p.life++;
      p.vy += p.g; p.vx *= 0.995;
      p.x += p.vx; p.y += p.vy; p.rot += p.vr;
      if (p.life > p.max || p.y > cv.height + 40) { fxParts.splice(i, 1); continue; }
      ctx.save();
      ctx.globalAlpha = Math.max(0, 1 - p.life / p.max);
      ctx.translate(p.x, p.y); ctx.rotate(p.rot);
      ctx.fillStyle = p.c;
      ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
      ctx.restore();
    }
    fxRAF = fxParts.length ? requestAnimationFrame(fxStep) : 0;
    if (!fxRAF) ctx.clearRect(0, 0, cv.width, cv.height);
  }

  document.addEventListener('pointerdown', function () { audio(); }, { once: true });
  if (offline) {
    document.body.classList.add('pocket');
    $('in-name').value = 'ゲスト';
    document.querySelector('.tagline').textContent = 'オフライン試遊版 · どうぶつとくだものの早押し';
    $('btn-solo').textContent = 'ひとりでスタート';
    $('lobby-solo-title').innerHTML = 'ポケットマッチ<small>記録はLANランキングに送りません</small>';
  }
  connect();
})();
