/* File-only sampler: repeatable rounds from server/game.py, no network or storage.
 * The normal LAN build never loads this adapter. All names & scores last only in memory. */
(function () {
  'use strict';
  const data=JSON.parse(document.getElementById('hm-sample').textContent);
  const sets=data.sets, decks=data.decks, pid='pocket', empty={solo:[],multi:[]};
  let deliver=null, set=sets[0].id, name='ゲスト',phase='top',stage='',gid=0,slot=-1,deck=[],answers=[],score=0,correct=0,rtSum=0;
  let timer=0,shown=0,mark=null,nextDeck={};
  const emit = m => deliver(m);
  const later = (fn, ms) => {clearTimeout(timer);timer=setTimeout(fn,ms);};
  const stop = () => {clearTimeout(timer);stage='';};
  const standings=()=>[{pid,name,score,correct,rtSum}];
  function room(){emit({t:'room',host:pid,solo:true,code:'TEST',setId:set,phase,players:[{pid,name,score,connected:true}]});}
  function lobby() {stop();phase='lobby';room();emit({t:'lb',setId:set,...empty});}
  function advance(){
    if (++slot===deck.length){
      stop();phase='final';stage='final';room();const title=sets.find(s=>s.id===set).title;
      emit({t:'final',standings:standings(),mode:'solo',records:{},setId:set,setTitle:title,lb:empty,stage:'podium'});
      emit({t:'review',gid:String(gid),setTitle:title,cards:deck.map((q,i)=>({...q,...answers[i]}))});return;
    }
    const q=deck[slot];mark=null;stage='intro';
    emit({t:'intro',qi:slot,total:deck.length,bonus:q.bonus});
    later(()=>{
      stage='question';shown=performance.now();
      emit({t:'q',qi:slot,total:deck.length,limit:10000,bonus:q.bonus,prompt:q.prompt,choiceGroup:q.choiceGroup,choiceKind:q.choiceKind,options:q.options,elapsed:0});
      later(reveal,10000);
    },q.bonus?1450:750);
  }
  function reveal(){
    if(stage!=='question')return;
    const q=deck[slot], a=mark || {opt:null,rt:null,correct:false,pts:0};stage='reveal';
    if(a.correct){score+=a.pts;correct++;rtSum+=a.rt;}
    answers.push({pick:a.opt,rt:a.rt,late:false,pts:a.pts});
    emit({t:'reveal',qi:slot,total:deck.length,bonus:q.bonus,correct:q.correct,labels:q.labels,promptLabel:q.promptLabel,
      results:[{pid,name,rank:a.correct?1:null,...a}],standings:standings(),last:slot===deck.length-1,auto:9000});
    later(advance,9000);
  }
  function handle(m){
    switch(m.t){
      case 'create':name=m.name||'ゲスト';lobby();break;
      case 'set':if(phase==='lobby' && decks[m.setId]){set=m.setId;lobby();}break;
      case 'start':if(phase!=='lobby')break;
        {const rounds=decks[set];const i=nextDeck[set]===undefined?Math.floor(Math.random()*rounds.length):nextDeck[set];deck=rounds[i];nextDeck[set]=(i+1)%rounds.length;}
        gid++;slot=-1;answers=[];score=correct=rtSum=0;phase='playing';stage='loading';room();
        emit({t:'load',gid:String(gid),images:[...new Set(deck.flatMap(q=>[q.prompt.img,...q.options.map(o=>o.img)].filter(Boolean)))],total:deck.length,setTitle:sets.find(s=>s.id===set).title,multi:false});break;
      case 'ready':if(stage==='loading' && m.gid===String(gid))advance();break;
      case 'answer':if(stage!=='question'||m.qi!==slot||mark || !deck[slot].options.some(o=>o.id===m.opt))break;
        {const rt=Math.max(0,Math.min(10000,Math.round(m.rt)));const ok=deck[slot].correct.includes(m.opt) && performance.now()-shown<=10150;
        mark={opt:m.opt,rt,correct:ok,pts:ok?(50+Math.round(50*(1-rt/10000)**2))*(deck[slot].bonus?2:1):0};
        emit({t:'verdict',qi:slot,opt:m.opt,correct:ok});emit({t:'answered',qi:slot,pid,correct:ok});reveal();}break;
      case 'next':if(stage==='final')lobby();else if(stage==='reveal'){stop();advance();}break;
      case 'lobby':lobby();break;
      case 'leave':stop();phase='top';emit({t:'left'});break;
    }
  }
  window.HMPocket={
    open(fn){deliver=fn;emit({t:'welcome',pid,token:'',room:null,sets,lan:[]});},
    send(m){if(m.t!=='ping')queueMicrotask(()=>handle(m));return true;},
    image(key){return data.images[key] || '';}
  };
})();
