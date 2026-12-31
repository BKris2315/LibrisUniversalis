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
function appearance() {
  document.documentElement.classList.toggle("dark", !!state.dark);
  $("#theme").textContent = state.dark ? "Light" : "Dark";
  document.documentElement.style.setProperty("--size", state.size + "px");
  persist();
}
$("#theme").onclick = () => { state.dark = !state.dark; appearance(); };
$("#larger").onclick = () => { state.size = Math.min(34,state.size+2); appearance(); };
$("#smaller").onclick = () => { state.size = Math.max(15,state.size-2); appearance(); };
appearance();

function lookup(word, side) {
  const lang = book.langs[side], target = book.langs[1-side] || book.lookup;
  const pair = lang.split("-")[0]+"-"+target;
  const key = word.toLocaleLowerCase();
  let values = shelf.words[pair]?.[key];
  let label = pair.toUpperCase();
  if (!Array.isArray(values)) {
    const reverse = shelf.words[pair.split("-").reverse().join("-")];
    if (reverse) {
      values = [];
      for (const [head, meanings] of Object.entries(reverse)) {
        if (meanings.some(value => value.toLowerCase()===key)) values.push(head);
        if (values.length===6) break;
      }
      if (values.length) label += " · Reverse matches";
      else values = null;
    }
  }
  const meaning = Array.isArray(values) ? values.join(" · ") :
    (shelf.words[pair] ? "No local entry" : "No dictionary installed for this direction. Open Library → Word tools to install one.");
  $("h2").textContent = word;
  $("#info").textContent = label+"\n"+meaning;
  const synonyms = shelf.words["synonyms-"+lang.split("-")[0]]?.[key];
  if (Array.isArray(synonyms)) $("#info").textContent += "\n\nSynonyms\n"+synonyms.join(" · ");
  const id = pair + "/" + key;
  $("#save").hidden = false;
  $("#save").textContent = state.words[id] ? "Remove word" : "Save word";
  $("#save").onclick = () => {
    if (state.words[id]) delete state.words[id];
    else state.words[id] = word+"  ·  "+$("#info").textContent;
    persist();
    dialog.close();
  };
  dialog.showModal();
}
$("#saved").onclick = () => {
  $("h2").textContent = "Saved words";
  $("#save").hidden = true;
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
  $(".active")?.classList.remove("active");
  row = page.children[i];
  row.classList.add("active");
  position.row = i;
  persist();
  if (follow) row.scrollIntoView({block:"center"});
}
function stop() {
  audio.pause();
  if (speaking) {
    speaking = null;
    synth.cancel();
  }
  $("#speak").textContent = "Read aloud";
}
function speak() {
  if (speaking) return stop();
  const side = +$("#voice").value.split(":")[1];
  const phrase = new SpeechSynthesisUtterance(chapter.rows[position.row][side]);
  phrase.lang = book.langs[side];
  phrase.voice = selectedVoice;
  speaking = phrase;
  $("#speak").textContent = "Stop";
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
  synth.speak(phrase);
}
$("#speak").onclick = speak;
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
  const tts = choice.startsWith("tts:");
  audio.hidden = tts || !choice;
  $("#speak").hidden = !tts;
  $("#status").textContent = "";
  if (tts) {
    const lang = book.langs[+choice.split(":")[1]].split("-")[0];
    selectedVoice = synth.getVoices().find(v => v.localService && v.lang.split("-")[0]===lang);
    $("#speak").disabled = !selectedVoice;
    if (!selectedVoice) $("#status").textContent = "No local voice for "+lang.toUpperCase();
  } else if (choice==="sync") seek(false);
  else if (choice) {
    audio.src = chapter.audio[choice];
    audio.currentTime = position.time[choice] || 0;
  } else $("#status").textContent = "No narration available";
}
$("#voice").onchange = media;
synth?.addEventListener("voiceschanged", () => {
  if ($("#voice")?.value.startsWith("tts:") && !speaking) media();
});
function render() {
  page.replaceChildren();
  $("main").classList.toggle("columns", $("#mode").value==="columns");
  chapter.rows.forEach((texts,i) => {
    const group = document.createElement("section");
    if (texts[2]) group.className = "new";
    book.langs.forEach((lang,side) => {
      if (!["both","columns"].includes($("#mode").value) && $("#mode").value !== String(side)) return;
      const p = document.createElement("p");
      p.dir = "auto";
      p.lang = lang;
      for (const token of texts[side].split(/([\p{L}\p{M}]+(?:['’][\p{L}\p{M}]+)*)/u)) {
        if (!/\p{L}/u.test(token)) { p.append(token); continue; }
        const span = document.createElement("span");
        span.className = "word";
        span.textContent = token;
        span.onclick = () => { stop(); lookup(token,side); };
        p.append(span);
      }
      group.append(p);
    });
    group.onclick = () => { const play = !audio.paused; mark(i); seek(play); };
    page.append(group);
  });
  mark(position.row,position.row>0);
}
function openChapter(i, restore=false) {
  const previous = $("#voice").value;
  stop();
  if (!restore) Object.assign(position,{chapter:i,row:0,time:{}});
  chapter = book.chapters[i];
  $("#chapters").selectedIndex = i;
  $("#prevEnd").disabled = $("#previous").disabled = !i;
  $("#nextEnd").disabled = $("#next").disabled = i===book.chapters.length-1;
  $("#label").textContent = "CHAPTER "+(i+1)+" / "+book.chapters.length+"   ·   "+book.langs.join(" + ").toUpperCase();
  $("#title").textContent = chapter.title;
  $("#note").textContent = book.note || "Tap a word for its meaning.";
  const voice = $("#voice");
  voice.replaceChildren();
  if (chapter.rows[0][3]) voice.add(new Option("Synced audio","sync"));
  for (const lang in chapter.audio) voice.add(new Option(lang.toUpperCase()+" · Chapter audio",lang));
  if (synth) book.langs.forEach((lang,index) => voice.add(new Option(lang.toUpperCase()+" · Local voice","tts:"+index)));
  if ([...voice.options].some(o=>o.value===previous)) voice.value=previous;
  scrollTo(0,0);
  render();
  media();
}
function openBook() {
  const key = $("#books").value;
  book = shelf.books[key];
  $("#files").hidden=true;
  $("main").hidden=$("footer").hidden=$("#home").hidden=$("#books").hidden=false;
  state.last=key;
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
