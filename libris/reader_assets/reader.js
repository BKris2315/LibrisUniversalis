"use strict";
const $ = selector => document.querySelector(selector);
const shelf = JSON.parse($("#data").textContent);
const audio = $("audio"), page = $("article"), dialog = $("dialog");
const synth = window.speechSynthesis;
let state = {};
try { state = JSON.parse(localStorage.libris || "{}"); } catch {}
state.words ??= {};
state.positions ??= {};
state.size ??= 21;
let book, position, chapter, row, speaking, selectedVoice;
function persist() {
  try { localStorage.libris = JSON.stringify(state); }
  catch { $("#status").textContent = "Storage unavailable"; }
}
const spec=JSON.parse($("#defaultsData").textContent);
const desktop=new URLSearchParams(location.hash.slice(1)).get("desktop");
let palette=desktop || state.theme || (state.dark ? "dark" : "light");
function appearance() {
  const root=document.documentElement;
  root.dataset.theme=palette;
  root.classList.toggle("dark", ["dark","midnight"].includes(palette));
  root.classList.toggle("desktop",!!desktop);
  $("#theme").hidden=!!desktop;
  root.style.setProperty("--size", state.size + "px");
  persist();
}
window.desktopTheme=theme=>{palette=theme;appearance();};
$("#larger").onclick = () => { state.size = Math.min(34,state.size+2); appearance(); };
$("#smaller").onclick = () => { state.size = Math.max(15,state.size-2); appearance(); };
appearance();

const languageNames=new Intl.DisplayNames(["en"],{type:"language"});
function languageName(code) {
  try { return languageNames.of(code); } catch { return code.toUpperCase(); }
}
// The last choice counts, whether made here or in the desktop library.
function chosenMeaning() {
  return state.meaning?.change===(shelf.meaningChange || 0) ?
    state.meaning.language : shelf.meaning || "";
}
function lookup(word, side) {
  const lang=book.langs[side].split("-")[0];
  const installed=[...new Set(Object.keys(shelf.words).filter(k=>!k.startsWith("synonyms-"))
    .map(k=>k.split("-")).filter(k=>k.includes(lang)).map(([a,b])=>a===lang ? b : a))];
  let usual=(book.langs[1-side] || book.lookup || "").split("-")[0];
  if (!usual || usual===lang) usual=installed[0] || "";
  const chosen=chosenMeaning();
  const target=chosen && chosen!==lang ? chosen : usual;
  const choices=[...new Set([target,...installed,usual])].filter(x=>x && x!==usual)
    .sort((a,b)=>languageName(a).localeCompare(languageName(b)));
  $("#meaning").replaceChildren(...usual ? [new Option(languageName(usual)+" (automatic)","")] : [],
    ...choices.map(x=>new Option(languageName(x),x)));
  $("#meaning").value=target===usual ? "" : target;
  $("#meaning").onchange=()=>{
    state.meaning={change:shelf.meaningChange || 0,language:$("#meaning").value};
    persist();
    lookup(word,side);
  };
  $("#meaningLabel").hidden=!target;
  const found=translations(word,lang,target,shelf.words);
  const lines=(found || []).map(([head,values])=>
    (head===plainWord(word) ? "" : head+": ")+values.join(" · ").replaceAll(" · ≈ "," · "));
  if (found?.some(([,values])=>values[0].startsWith("≈ ")))
    lines.push("≈ Found through another language, so it may be wrong.");
  if (!found) lines.push("No "+languageName(lang)+" → "+(target ? languageName(target) : "other language")+
    " dictionary installed. Add one in Library → Word meanings.");
  else if (!found.length) lines.push("Not in the dictionary.");
  for (const [head,values] of synonyms(word,lang,shelf.words))
    lines.push("\nSynonyms"+(head===plainWord(word) ? "" : " of "+head)+"\n"+values.join(" · "));
  $("h2").textContent = word;
  $("#info").textContent = lines.join("\n");
  const id = lang+"-"+target+"/"+plainWord(word);
  $("#save").hidden = false;
  $("#save").textContent = state.words[id] ? "Remove word" : "Save word";
  $("#save").onclick = () => {
    if (state.words[id]) delete state.words[id];
    else state.words[id] = word+"  ·  "+$("#info").textContent;
    persist();
    dialog.close();
  };
  if (!dialog.open) dialog.showModal();
}
// The page behind an open dialog belongs to the dialog element.
function outside(event) {
  const box=dialog.getBoundingClientRect();
  return event.target===dialog && (event.clientX<box.left || event.clientX>box.right ||
    event.clientY<box.top || event.clientY>box.bottom);
}
// Selecting text may end outside the box, so the press must start there too.
let pressedOutside=false;
dialog.onpointerdown = event => { pressedOutside=outside(event); };
dialog.onclick = event => { if (pressedOutside && outside(event)) dialog.close(); };
$("#saved").onclick = () => {
  $("h2").textContent = "Saved words";
  $("#save").hidden = true;
  $("#meaningLabel").hidden = true;
  const entries = Object.values(state.words);
  $("#info").textContent = entries.length ? "" : "Tap a word while reading to save it.";
  for (const text of entries.reverse()) {
    const entry = document.createElement("div");
    entry.textContent = text;
    $("#info").append(entry);
  }
  dialog.showModal();
};
function mark(i, follow=false) {
  ensureRow(i);
  $(".active")?.classList.remove("active");
  row = page.children[i];
  row.classList.add("active");
  position.row = i;
  progressAt(i);
  persist();
  if (follow) row.scrollIntoView({block:row.offsetHeight>innerHeight/2?"start":"center"});
}
let highlighted, frame, timeline, currentWord=-1;
function clearWord() {
  highlighted?.classList.remove("spoken");
  highlighted=null;
  currentWord=-1;
}
function highlight(i,side,n) {
  ensureRow(i);
  const paragraph=page.children[i]?.querySelector('p[data-side="'+side+'"]');
  if (!paragraph) {
    // The spoken language may be hidden in a single-column reading mode.
    if (position.row!==i) mark(i,true);
    return;
  }
  makeWords(paragraph);
  const target=paragraph.children[n];
  if (!target || target===highlighted) return;
  highlighted?.classList.remove("spoken");
  highlighted=target;
  target.classList.add("spoken");
  if (position.row!==i) mark(i);
  const rect=target.getBoundingClientRect();
  if (rect.top<10 || rect.bottom>$("footer").getBoundingClientRect().top-10)
    target.scrollIntoView({block:"center"});
}
function wordAt(text,offset) {
  let index=-1;
  for (const match of text.matchAll(/[\p{L}\p{M}\p{N}]+(?:['’][\p{L}\p{M}\p{N}]+)*/gu)) {
    if (match.index>offset) break;
    index++;
  }
  return index;
}
function trackWord() {
  cancelAnimationFrame(frame);
  if (!timeline?.length || audio.paused) return;
  const time=audio.currentTime;
  let lo=0,hi=timeline.length;
  while (lo<hi) {
    const m=(lo+hi)>>1;
    if (timeline[m][0]<=time) lo=m+1;
    else hi=m;
  }
  const cue=timeline[lo-1];
  if (cue && time<cue[3]) {
    if (lo!==currentWord) {
      highlight(cue[1],book.langs.indexOf($("#voice").value),cue[2]);
      currentWord=lo;
    }
  } else if (highlighted) clearWord();
  frame=requestAnimationFrame(trackWord);
}
audio.addEventListener("error",()=>{
  if (!audio.hidden && audio.error) $("#status").textContent="Recording unavailable · check file or select another voice";
});
audio.addEventListener("playing",trackWord);
audio.addEventListener("pause",()=>cancelAnimationFrame(frame));
audio.addEventListener("ended",clearWord);
audio.addEventListener("seeking",clearWord);

function stop() {
  stopLive();
  clearWord();
  audio.pause();
  audio.onloadedmetadata=null;
  if (speaking) {
    speaking = null;
    synth.cancel();
    if(synth.paused)synth.resume();
  }
  $("#speak").textContent = $("#voice").value.startsWith("live:") ? "▶ Play" : "Read aloud";
}
function speak() {
  if (speaking) {
    if(synth.paused){synth.resume();$("#speak").textContent="Ⅱ Pause";}
    else {synth.pause();$("#speak").textContent="▶ Resume";}
    return;
  }
  if(!selectedVoice)return;
  const side = +$("#voice").value.split(":")[1];
  // Paired editions have rows with text in only one language.
  const next = chapter.rows.findIndex((r,i)=>i>=position.row && r[side].trim());
  if (next<0) return stop();
  if (next!==position.row) mark(next,true);
  const phrase = new SpeechSynthesisUtterance(chapter.rows[position.row][side]);
  phrase.lang = book.langs[side];
  phrase.rate=Number($("#rate").value);
  phrase.voice = selectedVoice;
  speaking = phrase;
  $("#speak").textContent = "Ⅱ Pause";
  phrase.onend = () => {
    if (speaking !== phrase) return;
    speaking = null;
    if (position.row+1 === chapter.rows.length) return stop();
    mark(position.row+1,true);
    speak();
  };
  phrase.onerror = () => {
    if (speaking !== phrase) return;
    stop();
    $("#status").textContent = "Voice unavailable";
  };
  phrase.onboundary = event => {
    if (speaking!==phrase || event.name==="sentence") return;
    highlight(position.row,side,wordAt(phrase.text,event.charIndex));
  };
  synth.speak(phrase);
}
$("#speak").onclick = ()=>$("#voice").value.startsWith("live:") ? toggleLive() : speak();
function seek(play) {
  const clip = chapter.rows[position.row][3];
  if (!clip || $("#voice").value !== "sync") return;
  if (audio.getAttribute("src") !== clip[0]) audio.src = clip[0];
  audio.currentTime = clip[1];
  if (play) audio.play().catch(() => $("#status").textContent = "Press play to continue");
}
audio.ontimeupdate = () => {
  if (!chapter || audio.paused) return;
  if ($("#voice").value !== "sync") {
    position.time[$("#voice").value] = audio.currentTime;
    if(!timeline?.length && Number.isFinite(audio.duration) && audio.duration>0) {
      const i=Math.min(chapter.rows.length-1,Math.floor(chapter.rows.length*audio.currentTime/audio.duration));
      if(i!==position.row)mark(i,true);
    }
    persist();
    return;
  }
  const i = chapter.rows.findIndex(r => r[3][0] === audio.getAttribute("src") &&
    audio.currentTime >= r[3][1] && audio.currentTime < r[3][2]);
  if (i>=0 && i!==position.row) mark(i,true);
  const clip = chapter.rows[position.row][3];
  if (audio.currentTime >= clip[2]) {
    const next = chapter.rows[position.row+1]?.[3];
    if (!next) audio.pause();
    else if (next[0] !== clip[0]) { mark(position.row+1,true); seek(true); }
  }
};
audio.onended = () => {
  if ($("#voice").value==="sync" && chapter.rows[position.row+1]) {
    mark(position.row+1,true);
    seek(true);
  }
};
function media() {
  stop();
  audio.removeAttribute("src");
  audio.load();
  const choice = $("#voice").value;
  timeline=chapter.timings?.[choice];
  $("#speak").disabled=false;
  const live=choice.startsWith("live:");
  const tts = choice.startsWith("tts:");
  audio.hidden = live || tts || !choice;
  $("#speak").hidden = !tts && !live;
  $("#status").textContent = "";
  liveControls();
  if(live)return;
  if (tts) {
    const lang = book.langs[+choice.split(":")[1]].split("-")[0];
    selectedVoice = synth.getVoices().find(v => v.localService && v.lang.split("-")[0]===lang);
    $("#speak").disabled = !selectedVoice;
    if (!selectedVoice) $("#status").textContent = "No local voice for "+lang.toUpperCase();
  } else if (choice==="sync") seek(false);
  else if (choice) {
    $("#status").textContent=timeline?.length ? (chapter.timingSource?.[choice]==="Whisper"?"Whisper · matched words":"Word timing") : "Chapter audio · no word timing";
    audio.src = chapter.audio[choice];
    audio.currentTime = position.time[choice] || 0;
  } else $("#status").textContent = "No narration available";
  audio.playbackRate=Number($("#rate").value);
}
$("#voice").onchange = ()=>{
  position.engine=$("#voice").value;
  persist();
  media();
};
synth?.addEventListener("voiceschanged", () => {
  if ($("#voice")?.value.startsWith("tts:") && !speaking) media();
});
// Keep offscreen paragraphs as text. Long PDF chapters can contain thousands
// of words, but only visible paragraphs need separate targets for lookup.
const nearby = typeof IntersectionObserver==="undefined" ? null :
  new IntersectionObserver(entries=>{
    for (const entry of entries) if(entry.isIntersecting) makeWords(entry.target);
  },{rootMargin:"800px 0px"});
function makeWords(p) {
  if (p.childElementCount) return;
  nearby?.unobserve(p);
  const fragment=document.createDocumentFragment();
  for (const token of p.textContent.split(/([\p{L}\p{M}\p{N}]+(?:['’][\p{L}\p{M}\p{N}]+)*)/u)) {
    if (!/[\p{L}\p{M}\p{N}]/u.test(token)) { fragment.append(token); continue; }
    const span=document.createElement("span");
    span.className="word";
    span.textContent=token;
    fragment.append(span);
  }
  p.replaceChildren(fragment);
}
// Render long, unchaptered books a screenful at a time. Seeking can jump
// ahead of scrolling, so mark() and highlight() also request the target row.
const more = nearby && new IntersectionObserver(entries=>{
  if (entries.some(e=>e.isIntersecting && e.target===page.lastElementChild))
    ensureRow(page.childElementCount);
},{rootMargin:"1600px 0px"});
function ensureRow(index) {
  if (index<page.childElementCount) return;
  more?.disconnect();
  const end=more ? Math.min(chapter.rows.length,index+128) : chapter.rows.length;
  const fragment=document.createDocumentFragment();
  for(let i=page.childElementCount;i<end;i++) {
    const texts=chapter.rows[i];
    const group = document.createElement("section");
    if (texts[2]) group.className = "new";
    book.langs.forEach((lang,side) => {
      if (!["both","columns"].includes($("#mode").value) && $("#mode").value !== String(side)) return;
      const p = document.createElement("p");
      p.dir = "auto";
      p.lang = lang;
      p.dataset.side=side;
      p.textContent=texts[side];
      if (!texts[side] && $("#mode").value!=="columns") p.hidden=true;
      p.onclick=event=>{
        if (!getSelection()?.isCollapsed || !event.target.classList.contains("word")) return;
        event.stopPropagation();
        stop();
        mark(i);
        lookup(event.target.textContent,side);
      };
      if (nearby) nearby.observe(p);
      else makeWords(p);
      group.append(p);
    });
    group.dataset.row=i;
    group.onclick = event => {
      if(!getSelection()?.isCollapsed || event.detail>1) return;
      jump(i,true,false);
    };
    fragment.append(group);
  }
  page.append(fragment);
  if (end<chapter.rows.length) more.observe(page.lastElementChild);
}
function render() {
  nearby?.disconnect();
  more?.disconnect();
  clearWord();
  page.replaceChildren();
  $("main").classList.toggle("columns", $("#mode").value==="columns");
  mark(position.row,position.row>0);
}
function openChapter(i, restore=false) {
  stop();
  if (!restore) Object.assign(position,{chapter:i,row:0,time:{}});
  chapter = book.chapters[i];
  $("#chapters").selectedIndex = i;
  $("#prevEnd").disabled = $("#previous").disabled = !i;
  $("#nextEnd").disabled = $("#next").disabled = i===book.chapters.length-1;
  $("#label").textContent = "CHAPTER "+(i+1)+" / "+book.chapters.length+"   ·   "+book.langs.join(" + ").toUpperCase();
  $("#title").textContent = chapter.title;
  $("#note").textContent = book.note || "Tap a word for its meaning.";
  narrationOptions();
  contents();
  scrollTo(0,0);
  render();
  media();
}
function openBook() {
  const key = $("#books").value;
  book = shelf.books[key];
  $("#files").hidden=true;
  $("#workspace").hidden=false;
  $("main").hidden=$("footer").hidden=$("#home").hidden=$("#books").hidden=false;
  state.last=key;
  $("#bookTitle").textContent=book.title;
  position = state.positions[key] ??= {chapter:0,row:0,time:{}};
  position.opened = Date.now();
  if (!book.chapters[position.chapter]) position.chapter=0;
  if (!book.chapters[position.chapter].rows[position.row]) position.row=0;
  const modes = $("#mode");
  modes.replaceChildren();
  if (book.langs.length>1) {
    modes.add(new Option("Stacked","both"));
    modes.add(new Option("Side by side","columns"));
  }
  book.langs.forEach((l,i) => modes.add(new Option(l.toUpperCase()+" only",i)));
  $("#chapters").replaceChildren(...book.chapters.map((c,i) => new Option((i+1)+" · "+c.title,i)));
  if ([...modes.options].some(o=>o.value===position.mode)) modes.value=position.mode;
  openChapter(position.chapter,true);
}
$("#mode").onchange = () => {position.mode=$("#mode").value; render();};
$("#prevEnd").onclick = $("#previous").onclick = () => openChapter(position.chapter-1);
$("#nextEnd").onclick = $("#next").onclick = () => openChapter(position.chapter+1);
$("#chapters").onchange = () => openChapter($("#chapters").selectedIndex);
$("#books").onchange = openBook;
