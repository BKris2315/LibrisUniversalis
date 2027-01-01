"use strict";
// Desktop launchers provide an ephemeral loopback endpoint. No service is
// contacted for standalone shelves or for ordinary audio playback.
const sessionMatch = location.hash.match(/&live=(\d+)\.([\w-]+)(?:\.([\w-]+))?$/);
let endpoint=null, liveJob=null;
// Engines beside Kokoro that the worker found: label, download, langs, voices, and
// whether they speak several passages at once.
let engines=[];
if (sessionMatch && location.protocol==="file:") {
  endpoint={url:"http://127.0.0.1:"+sessionMatch[1]+"/speak",key:sessionMatch[2]};
  if(sessionMatch[3]) {
    const bytes=atob(sessionMatch[3].replace(/-/g,"+").replace(/_/g,"/"));
    engines=JSON.parse(new TextDecoder().decode(Uint8Array.from(bytes,c=>c.charCodeAt(0))));
  }
  history.replaceState(null,"",location.href.split("&live=")[0]);
}
// Passages kept ready beyond the current one, about three minutes of speech.
// The worker also stores every passage on disk, so replaying costs nothing.
const AHEAD=10;
const voices=JSON.parse($("#voicesData").textContent);
const baseLang=code=>code.split("-")[0];
// The engines that speak a language, each with its voices by ID, or null.
function liveVoices(code) {
  const lang=baseLang(code);
  const groups=[];
  if(Object.hasOwn(voices,lang))groups.push({label:"Kokoro",download:"",voices:voices[lang]});
  for(const engine of engines) {
    if(engine.langs && !engine.langs.includes(lang))continue;
    // Native speakers first, then voices made for any language.
    const rank=voice=>voice.lang===lang ? 0 : voice.lang ? 2 : 1;
    const sorted=Object.entries(engine.voices).sort((a,b)=>rank(a[1])-rank(b[1]));
    groups.push({label:engine.label,download:engine.download,several:engine.several,
      voices:Object.fromEntries(sorted.map(([id,voice])=>[id,voice.label]))});
  }
  return groups.length ? groups : null;
}
const engineOf=(groups,id)=>groups.find(group=>Object.hasOwn(group.voices,id));
state.presets??=state.preset ? {en:state.preset} : {};
// A paused reader sends nothing else. Without this the worker would expire.
if(endpoint) setInterval(()=>{
  fetch(endpoint.url.replace(/speak$/,"ping"),{method:"POST",
    headers:{"X-Libris-Key":endpoint.key}}).catch(()=>{});
},300000);
function liveControls() {
  const live=$("#voice").value.startsWith("live:");
  const preset=$("#preset");
  preset.hidden=!live;
  if(!live)return;
  const lang=baseLang(book.langs[+$("#voice").value.split(":")[1]]);
  const groups=liveVoices(lang);
  preset.replaceChildren(...groups.map(group=>{
    const list=document.createElement("optgroup");
    list.label=group.label+(group.download ? " · "+group.download+" download" : "");
    list.append(...Object.entries(group.voices).map(([id,name])=>new Option(name,id)));
    return list;
  }));
  if(engineOf(groups,state.presets[lang]))preset.value=state.presets[lang];
  $("#speak").disabled=false;
  const engine=engineOf(groups,preset.value);
  $("#status").textContent=engine.label+(engine.download
    ? " · downloads "+engine.download+" on first play" : " · loads on first play");
  $("#speak").textContent="▶ Play";
}
// Chinese, Japanese and Korean characters each take longer to say.
const pace=code=>["ja","zh","ko"].includes(baseLang(code)) ? 0.35 : 1;
// Words that end in a period without ending the sentence, such as Dr. or 3.
const SHORT=/^(?:\p{L}|\d+|dr|prof|ifj|özv|id|pl|kb|ún|vö|ill|sz|mr|mrs|ms|st|jr|sr|sra|mme|vol)$/iu;
// Find where a passage may end after a word: 2 is the end of a sentence, 1 is a
// comma or the like. Quotes that open the next sentence stay with it.
function ending(word,part,next) {
  const end=part.match(/^([^.!?…。！？।]*)([.!?…。！？।]+)["'”’“»«)\]]*/u);
  if(end && !/^\p{Ll}/u.test(next) && !(end[2]==="." && SHORT.test(word)))
    return {at:end[0].length,rank:2};
  // Not in numbers and times, such as 3,5 and 10:30.
  const clause=part.match(/^.*?(?:[,;:–]["'”’“»«)\]]*(?=\s)|[—，、；：]["'”’“»«)\]]*)/su);
  return clause && {at:clause[0].length,rank:1};
}
// Split rows into passages for the worker. The first is short so speech starts
// quickly, and the next ones grow gradually so each is ready before the last one
// ends. A model reads every passage on its own, so a cut inside a sentence is
// heard as a break. Only very long sentences are cut, after a comma if possible.
// An engine that speaks several at once takes longer for each, so they grow in
// more steps for it.
function passages(side,start,rows=chapter.rows,several=false) {
  const blocks=[];
  const base=pace(book.langs[side]);
  const size=full=>base*full*Math.min(1,(blocks.length+2)/(several ? 10 : 6));
  let text="", map=[], cuts=[];
  function flush(cut={at:text.length,count:map.length}) {
    if(map.length) blocks.push({text:text.slice(0,cut.at),map:map.slice(0,cut.count)});
    text=text.slice(cut.at);
    map=map.slice(cut.count);
    cuts=cuts.filter(c=>c.count>cut.count)
      .map(c=>({...c,at:c.at-cut.at,count:c.count-cut.count}));
  }
  const last=(rank,from=0)=>cuts.findLast(c=>c.rank>=rank && c.at>=from);
  for(let i=start;i<rows.length;i++) {
    const line=rows[i][side];
    const matches=[...line.matchAll(/[\p{L}\p{M}\p{N}]+(?:['’][\p{L}\p{M}\p{N}]+)*/gu)];
    for(let n=0;n<matches.length;n++) {
      const from=n===0?0:matches[n].index;
      const part=line.slice(from,matches[n+1]?.index).slice(0,490);
      // The worker takes 500 characters at most.
      while(map.length && text.length+part.length>450) flush(last(2)||last(1));
      const lead=matches[n].index-from;
      const cut=ending(matches[n][0],part.slice(lead),matches[n+1]?.[0]||"");
      map.push([i,n]);
      if(cut) cuts.push({at:text.length+lead+cut.at,count:map.length,rank:cut.rank});
      text+=part;
      const limit=size(360);
      if(text.length>limit) {
        const end=last(2,limit/3) || (text.length>Math.max(limit,300*base) && last(1,limit/3));
        if(end) flush(end);
      }
    }
    text+=" ";
    if(text.length>size(210)) flush();
    else if(map.length) cuts.push({at:text.length,count:map.length,rank:2});
  }
  flush();
  return blocks;
}
function stopLive() {
  if(!liveJob) return;
  const job=liveJob;
  liveJob=null;
  job.controller.abort();
  job.player.pause();
  job.player.removeAttribute("src");
  cancelAnimationFrame(job.frame);
  $("#speak").textContent="▶ Play";
  $("#status").textContent="";
}
// What the worker needs to know about a passage that it should speak now.
function order(job,i) {
  const rate=Number($("#rate").value);
  // With little speech ahead, about 20 seconds, speed matters more than quality. If
  // passages are spoken together, many end at once and wait for each other's checks.
  const little=job.several ? 900 : 300;
  const ahead=job.queue.slice(job.index,i).reduce((sum,block)=>sum+block.text.length,0);
  const [text,...next]=job.queue.slice(i,job.index+AHEAD+1).map(block=>block.text.trim());
  // Some engines speak the next passages at the same time. Playback waits for
  // passage i if it is the current one, and should not have to stop again.
  return {voice:job.voice,lang:job.lang,text,next,rate,
    quick:ahead<little*pace(job.lang)*rate,silent:i===job.index};
}
async function requestPassage(job,i) {
  let failure;
  for(let attempt=0;attempt<2;attempt++) {
    try {
      const response=await fetch(endpoint.url,{method:"POST",signal:job.controller.signal,
        headers:{"Content-Type":"application/json","X-Libris-Key":endpoint.key},
        body:JSON.stringify(order(job,i))});
      const result=await response.json();
      if(result.wait) {
        // The model is downloading or busy, which is no failed attempt.
        if(liveJob===job && job.waiting)$("#status").textContent=result.wait;
        await new Promise(done=>setTimeout(done,500));
        attempt--;
        continue;
      }
      if(!response.ok) throw Error(result.error||"Unable to load voice");
      return result;
    } catch(error) {
      failure=error.message;
      if(job.controller.signal.aborted)break;
      await new Promise(done=>setTimeout(done,400));
    }
  }
  return {error:failure};
}
// The next chapter with something to read aloud, if any.
function nextChapter(side,several) {
  for(let index=position.chapter+1;index<book.chapters.length;index++) {
    const blocks=passages(side,0,book.chapters[index].rows,several);
    if(blocks.length)return {index,blocks};
  }
  return null;
}
// Request passages one after another until enough of them are waiting. Parallel
// requests would only delay a seek.
async function fill(job) {
  if(job.filling)return;
  job.filling=true;
  while(liveJob===job) {
    let i=job.index;
    while(job.ready[i])i++;
    if(i>=job.queue.length || i>job.index+AHEAD)break;
    job.ready[i]=requestPassage(job,i);
    const result=await job.ready[i];
    if(result.error) {
      // Try again on arrival. An error ahead must not interrupt this passage.
      if(i!==job.index)delete job.ready[i];
      break;
    }
  }
  job.filling=false;
}
async function playBlock(job,index) {
  if(liveJob!==job)return;
  delete job.ready[index-1];
  job.index=index;
  job.waiting=true;
  const prepared=!!job.ready[index];
  fill(job);
  $("#status").textContent="Preparing speech…";
  let result=await job.ready[index];
  if(result.error && prepared && liveJob===job) {
    // It failed while this was still ahead, so it deserves a fresh attempt.
    result=await requestPassage(job,index);
    if(!result.error)fill(job);
  }
  if(liveJob!==job)return;
  job.waiting=false;
  if(result.error) {
    stopLive();
    $("#status").textContent=result.error==="Failed to fetch"?"Reopen the desktop reader to reconnect the voice.":result.error;
    return;
  }
  const player=job.player;
  const block=job.blocks[index];
  let cursor=-1;
  function follow() {
    if(liveJob!==job)return;
    const time=player.currentTime;
    while(result.words[cursor+1]?.[0]<=time)cursor++;
    const cue=result.words[cursor];
    const loc=cue && block.map[cue[2]];
    if(loc && time<cue[3])highlight(loc[0],job.side,loc[1]);
    else if(highlighted)clearWord();
    job.frame=requestAnimationFrame(follow);
  }
  player.onended=()=>{
    cancelAnimationFrame(job.frame);
    clearWord();
    if(index+1<job.blocks.length)playBlock(job,index+1);
    else if(job.next) {
      // Its opening passages are already in the worker's cache.
      position.engine="live:"+job.side;
      openChapter(job.next.index);
      toggleLive();
    } else stopLive();
  };
  player.src="data:audio/wav;base64,"+result.audio;
  player.playbackRate=Number($("#rate").value);
  try {
    await player.play();
    if(liveJob!==job)return;
    $("#status").textContent=job.engine+" · "+(index+1)+" / "+job.blocks.length;
    $("#speak").textContent="Ⅱ Pause";
    follow();
  } catch {
    if(liveJob===job){stopLive();$("#status").textContent="Playback unavailable. Press Play to retry.";}
  }
}
function toggleLive() {
  if(liveJob) {
    const player=liveJob.player;
    if(liveJob.waiting){stopLive();return;}
    if(player.paused) {player.play();$("#speak").textContent="Ⅱ Pause";}
    else {player.pause();$("#speak").textContent="▶ Resume";}
    return;
  }
  const side=Number($("#voice").value.split(":")[1]);
  const lang=baseLang(book.langs[side]);
  const voice=$("#preset").value;
  const engine=engineOf(liveVoices(lang),voice);
  const blocks=passages(side,position.row,chapter.rows,engine.several);
  if(!blocks.length)return;
  const next=nextChapter(side,engine.several);
  liveJob={side,lang,voice,engine:engine.label,several:engine.several,blocks,next,index:0,ready:[],filling:false,waiting:true,
    queue:blocks.concat(next ? next.blocks.slice(0,AHEAD) : []),
    player:new Audio(),controller:new AbortController()};
  $("#speak").textContent="Cancel";
  playBlock(liveJob,0);
}
$("#preset").onchange=()=>{
  state.presets[baseLang(position.spoken)]=$("#preset").value;
  stop();liveControls();persist();
};
$("#rate").value=state.rate||"1";
$("#rate").onchange=()=>{
  state.rate=$("#rate").value;
  audio.playbackRate=Number(state.rate);
  if(liveJob)liveJob.player.playbackRate=Number(state.rate);
  persist();
};
function contents() {
  const list=$("#toc");
  list.replaceChildren();
  book.chapters.forEach((c,i)=>{
    const choice=document.createElement("button");
    const num=document.createElement("span");
    num.className="num";
    num.textContent=String(i+1).padStart(2,"0");
    choice.append(num,document.createTextNode(c.title));
    choice.onclick=()=>openChapter(i);
    if(i===position.chapter)choice.setAttribute("aria-current","page");
    list.append(choice);
  });
  const selected=list.children[position.chapter];
  list.scrollTop=Math.max(0,selected.offsetTop-list.offsetTop-list.clientHeight/3);
}
$("#focus").onclick=()=>{
  document.body.classList.toggle("focus");
  $("#focus").textContent=document.body.classList.contains("focus")?"Show contents":"Focus";
};
