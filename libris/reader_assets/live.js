"use strict";
// Desktop launchers provide an ephemeral loopback endpoint. No service is
// contacted for standalone shelves or for ordinary audio playback.
const sessionMatch = location.hash.match(/&live=(\d+)\.([\w-]+)$/);
let endpoint=null, liveJob=null;
if (sessionMatch && location.protocol==="file:") {
  endpoint={url:"http://127.0.0.1:"+sessionMatch[1]+"/speak",key:sessionMatch[2]};
  history.replaceState(null,"",location.href.split("&live=")[0]);
}
const presets={af_heart:"Heart · US",af_bella:"Bella · US",af_sarah:"Sarah · US",
  am_michael:"Michael · US",am_adam:"Adam · US",bf_emma:"Emma · UK",bm_george:"George · UK"};
function liveControls() {
  const live=$("#voice").value.startsWith("live:");
  $("#preset").hidden=!live;
  if(live) {
    $("#speak").disabled=false;
    $("#status").textContent="Kokoro · loads on first play";
    $("#speak").textContent="▶ Play";
  }
}
function passages(side,start) {
  const blocks=[];
  let current={text:"",map:[]};
  function flush() {
    if(current.map.length) blocks.push(current);
    current={text:"",map:[]};
  }
  for(let i=start;i<chapter.rows.length;i++) {
    const line=chapter.rows[i][side];
    const matches=[...line.matchAll(/[\p{L}\p{M}\p{N}]+(?:['’][\p{L}\p{M}\p{N}]+)*/gu)];
    for(let n=0;n<matches.length;n++) {
      const part=line.slice(n===0?0:matches[n].index,matches[n+1]?.index);
      const limit=blocks.length?360:155;
      if(current.text.length+part.length>limit) flush();
      current.text+=part.slice(0,490);
      current.map.push([i,n]);
    }
    current.text+=" ";
    if(current.text.length>(blocks.length?210:65)) flush();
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
async function requestPassage(job,block) {
  try {
    const response=await fetch(endpoint.url,{method:"POST",signal:job.controller.signal,
      headers:{"Content-Type":"application/json","X-Libris-Key":endpoint.key},
      body:JSON.stringify({voice:job.voice,text:block.text.trim()})});
    const result=await response.json();
    if(!response.ok) throw Error(result.error||"Unable to load voice");
    return result;
  } catch(error) {return {error:error.message};}
}
async function playBlock(job,index,promise) {
  if(liveJob!==job)return;
  $("#status").textContent="Preparing speech…";
  const result=await promise;
  if(liveJob!==job)return;
  if(result.error) {
    stopLive();
    $("#status").textContent=result.error==="Failed to fetch"?"Reopen the desktop reader to reconnect Kokoro.":result.error;
    return;
  }
  const player=job.player;
  const block=job.blocks[index];
  const next=job.blocks[index+1];
  const buffered=next && requestPassage(job,next);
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
    if(next)playBlock(job,index+1,buffered);
    else stopLive();
  };
  player.src="data:audio/wav;base64,"+result.audio;
  player.playbackRate=Number($("#rate").value);
  try {
    await player.play();
    if(liveJob!==job)return;
    $("#status").textContent="Kokoro · "+(index+1)+" / "+job.blocks.length;
    $("#speak").textContent="Ⅱ Pause";
    follow();
  } catch {
    if(liveJob===job){stopLive();$("#status").textContent="Playback unavailable. Press Play to retry.";}
  }
}
function toggleLive() {
  if(liveJob) {
    const player=liveJob.player;
    if(!player.src){stopLive();return;}
    if(player.paused) {player.play();$("#speak").textContent="Ⅱ Pause";}
    else {player.pause();$("#speak").textContent="▶ Resume";}
    return;
  }
  const side=Number($("#voice").value.split(":")[1]);
  const blocks=passages(side,position.row);
  if(!blocks.length)return;
  liveJob={side,voice:$("#preset").value,blocks,player:new Audio(),controller:new AbortController()};
  $("#speak").textContent="Cancel";
  playBlock(liveJob,0,requestPassage(liveJob,blocks[0]));
}
for(const [id,name] of Object.entries(presets)) $("#preset").add(new Option(name,id));
$("#preset").value=state.preset||"af_heart";
$("#preset").onchange=()=>{
  stop();liveControls();
  state.preset=$("#preset").value;persist();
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
