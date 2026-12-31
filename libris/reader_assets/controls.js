"use strict";

// The visible columns and the single spoken language are independent.
if (window.ResizeObserver) new ResizeObserver(()=>{
  document.documentElement.style.setProperty("--player",$("footer").offsetHeight+"px");
}).observe($("footer"));
const language=$("#language"), source=$("#voice"), slider=$("#progress");
function languageName(code) {
  try {return new Intl.DisplayNames(["en"],{type:"language"}).of(code);}
  catch {return code.toUpperCase();}
}
function narrationOptions() {
  const available=book.langs;
  if (!available.includes(position.spoken)) {
    const recorded=available.find(l=>chapter.audio[l]);
    const live=endpoint && (available.find(l=>baseLang(l)==="en") || available.find(liveVoices));
    position.spoken=chapter.rows[0][3] ? available[0] : recorded || live || available[0];
  }
  language.replaceChildren(...available.map(l=>new Option(languageName(l),l)));
  language.value=position.spoken;
  $("#listen").hidden=available.length===1;
  const side=available.indexOf(position.spoken);
  source.replaceChildren();
  if (side===0 && chapter.rows[0][3]) source.add(new Option("Synced audio","sync"));
  if (chapter.audio[position.spoken]) source.add(new Option("Recording",position.spoken));
  if (endpoint && liveVoices(position.spoken)) source.add(new Option("Kokoro live","live:"+side));
  if (synth) source.add(new Option("Device voice","tts:"+side));
  if ([...source.options].some(o=>o.value===position.engine)) source.value=position.engine;
  source.hidden=!source.options.length;
  persist();
}
language.onchange=()=>{
  stop();
  position.spoken=language.value;
  position.engine=null;
  narrationOptions();
  media();
};

function bookPercent(b,pos) {
  let total=0,done=0;
  b.chapters.forEach((c,i)=>{
    total+=c.rows.length;
    if(i<pos.chapter)done+=c.rows.length;
    if(i===pos.chapter)done+=Math.min(c.rows.length,pos.row+1);
  });
  return Math.floor(1000*done/Math.max(1,total))/10;
}
let sliding=false;
slider.addEventListener("pointerdown",()=>sliding=true);
for(const event of ["pointerup","pointercancel","blur"])slider.addEventListener(event,()=>sliding=false);
function progressAt(i,preview=false) {
  if(sliding && !preview)return;
  const count=chapter.rows.length;
  slider.max=Math.max(1,count-1);
  slider.disabled=count===1;
  slider.value=count===1 ? 1 : i;
  slider.style.setProperty("--filled",100*slider.value/slider.max+"%");
  slider.setAttribute("aria-valuetext","Passage "+(i+1)+" of "+count);
  $("#chapterProgress").textContent="Ch. "+(position.chapter+1)+" · "+(i+1)+" / "+count;
  $("#bookProgress").textContent=bookPercent(book,{chapter:position.chapter,row:i})+"% of book";
  $("#before").disabled=i===0;
  $("#after").disabled=i===count-1;
}
function playing() {
  return !audio.paused || (speaking && !synth.paused) ||
    (liveJob && (liveJob.waiting || !liveJob.player.paused));
}
function jump(i,play,follow=true) {
  i=Math.max(0,Math.min(i,chapter.rows.length-1));
  stop();
  mark(i,follow);
  if (!source.value) return;
  if (source.value==="sync") return seek(play);
  if (source.value.includes(":")) {
    if (play && !$("#speak").disabled) $("#speak").click();
    return;
  }
  const cue=timeline?.find(t=>t[1]===i);
  function seekRecording() {
    if (!cue && !Number.isFinite(audio.duration)) return;
    audio.currentTime=cue ? cue[0] : audio.duration*i/chapter.rows.length;
    position.time[source.value]=audio.currentTime;
    persist();
    $("#status").textContent=cue ? "Word timing" : "Estimated position · no timing for this passage";
    if(play) audio.play().catch(()=>$("#status").textContent="Press play to continue");
  }
  if(audio.readyState) seekRecording();
  else audio.onloadedmetadata=()=>{audio.onloadedmetadata=null;seekRecording();};
}
slider.oninput=()=>progressAt(+slider.value,true);
slider.onchange=()=>{sliding=false;jump(+slider.value,!!playing());};
function step(direction) {
  let i=position.row+direction;
  while (i>0 && i<chapter.rows.length && !chapter.rows[i][2]) i+=direction;
  if(i>=0 && i<chapter.rows.length)jump(i,!!playing());
}
$("#before").onclick=()=>step(-1);
$("#after").onclick=()=>step(1);

// Only manual reading should move the bookmark. Ignore automatic scrolling
// while speech, a text selection or the seek control owns the position.
let scrollTimer;
function manualScroll() {
  clearTimeout(scrollTimer);
  scrollTimer=setTimeout(()=>{
    if($("#workspace").hidden || sliding || playing() || liveJob || speaking ||
       !getSelection()?.isCollapsed || document.querySelector("dialog[open]"))return;
    const rect=page.getBoundingClientRect();
    const y=$("footer").getBoundingClientRect().top*0.32;
    const section=document.elementFromPoint(rect.left+rect.width/2,y)?.closest("section[data-row]");
    if(section && +section.dataset.row!==position.row)jump(+section.dataset.row,false,false);
  },200);
}
addEventListener("wheel",e=>{if(e.target.closest("main"))manualScroll();},{passive:true});
addEventListener("touchend",e=>{if(e.target.closest("main"))manualScroll();},{passive:true});
addEventListener("keyup",e=>{if(["PageUp","PageDown","Home","End","ArrowUp","ArrowDown"].includes(e.key) && !e.altKey)manualScroll();});

// A word tap opens the dictionary. A drag selection starts at its first row.
function readSelection() {
  const selection=getSelection();
  if (!selection?.rangeCount || selection.isCollapsed || !selection.toString().trim()) return;
  const start=selection.getRangeAt(0).startContainer;
  const group=(start.nodeType===1 ? start : start.parentElement)?.closest("section[data-row]");
  if (!group || !page.contains(group)) return;
  let i=Number(group.dataset.row);
  while(i>0 && !chapter.rows[i][2])i--;
  jump(i,true,false);
}
page.addEventListener("pointerup",readSelection);
page.addEventListener("keyup",event=>{if(event.key==="Shift")readSelection();});
function togglePlayback() {
  if(!audio.hidden) {
    if(audio.paused)audio.play().catch(()=>$("#status").textContent="Playback unavailable");
    else audio.pause();
  } else if(!$("#speak").hidden)$("#speak").click();
}
window.readerCommand=name=>{
  if (document.querySelector("dialog[open]") || document.activeElement.matches("input:not([type=range]),textarea,[contenteditable=true]")) return;
  if (name==="settings") return $("#theme").click();
  if (name==="library") return $("#home").click();
  if (name==="open") return $("#add").click();
  if ($("#workspace").hidden) return;
  if (name==="play") togglePlayback();
  else if (Object.hasOwn(spec.actions,name)) document.getElementById(name)?.click();
};

// The portable HTML and Android reader keep their own per-device preferences.
const prefs=$("#preferences");
const actions=Object.entries(spec.actions).filter(([id])=>id!=="translator");
const defaults=Object.fromEntries(actions.map(([id,[,key]])=>[id,key]));
function binding(event) {
  const key=event.key;
  if(["Shift","Control","Alt","Meta","Dead","Unidentified"].includes(key))return "";
  return [event.ctrlKey&&"Ctrl",event.altKey&&"Alt",event.shiftKey&&"Shift",event.metaKey&&"Meta",
    key===" "?"Space":key.length===1?key.toUpperCase():key.replace(/^Arrow/,"")].filter(Boolean).join("+");
}
function editBindings(values) {
  $("#bindings").replaceChildren();
  for(const [id,[label]] of actions) {
    const line=document.createElement("label");
    line.textContent=label;
    const field=document.createElement("input");
    field.readOnly=true;
    field.dataset.action=id;
    field.value=values[id]??defaults[id];
    field.placeholder="Unassigned";
    field.onkeydown=e=>{
      if(["Tab","Escape"].includes(e.key))return;
      e.preventDefault();
      if(["Backspace","Delete"].includes(e.key))field.value="";
      else if(binding(e))field.value=binding(e);
    };
    line.append(field);
    $("#bindings").append(line);
  }
  $("#keyWarning").textContent="";
}
$("#theme").onclick=()=>{
  $("#palette").replaceChildren(...Object.entries(spec.themes).map(([k,v])=>new Option(v,k)));
  $("#palette").value=palette;
  editBindings(state.keys||defaults);
  prefs.showModal();
};
$("#discard").onclick=()=>prefs.close();
$("#defaults").onclick=()=>editBindings(defaults);
$("#apply").onclick=()=>{
  const keys={};
  for (const field of prefs.querySelectorAll("input")) {
    if (field.value && Object.values(keys).includes(field.value)) {
      $("#keyWarning").textContent="Shortcut already used · "+field.value;
      return;
    }
    keys[field.dataset.action]=field.value;
  }
  state.keys=keys;
  palette=state.theme=$("#palette").value;
  appearance();
  prefs.close();
};
if(!desktop)document.addEventListener("keydown",event=>{
  if(document.querySelector("dialog[open]") || event.target.matches("input:not([type=range]),textarea,[contenteditable=true]"))return;
  const key=binding(event);
  const action=key && actions.find(([id])=>(state.keys?.[id]??defaults[id])===key);
  if(!action)return;
  event.preventDefault();
  if(!event.repeat)readerCommand(action[0]);
});
