"use strict";
// Keep imported files separate from the desktop translator's embedded shelf.
const original = new Set(Object.keys(shelf.books));
const imports = new Map();
const decoder = new TextDecoder();
let db;
function database() {
  return new Promise((resolve,reject) => {
    const req = indexedDB.open("libris-files-v1",2);
    req.onupgradeneeded = event => {
      if (event.oldVersion===0) req.result.createObjectStore("files");
      req.result.createObjectStore("words");
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
function storeFile(id,value,table="files") {
  return new Promise((resolve,reject) => {
    const tx = db.transaction(table,"readwrite");
    const store = tx.objectStore(table);
    if (value) store.put(value,id);
    else store.delete(id);
    tx.oncomplete = resolve;
    tx.onabort = () => reject(tx.error);
  });
}
function restoreFiles() {
  return new Promise((resolve,reject) => {
    const tx=db.transaction(["words","files"]);
    const dict=tx.objectStore("words").openCursor();
    dict.onsuccess = () => {
      const cursor=dict.result;
      if (!cursor) return;
      if (!shelf.words[cursor.key]) shelf.words[cursor.key]=cursor.value;
      cursor.continue();
    };
    tx.oncomplete=resolve;
    tx.onabort=()=>reject(tx.error);
    const req = tx.objectStore("files").openCursor();
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) return;
      register(cursor.key,cursor.value);
      cursor.continue();
    };
    req.onerror = () => reject(req.error);
  });
}
function register(id,record) {
  const b = record.book;
  const urls = new Map();
  function local(name) {
    if (!urls.has(name)) urls.set(name,URL.createObjectURL(record.audio[name]));
    return urls.get(name);
  }
  for (const c of b.chapters) {
    for (const lang of Object.keys(c.audio)) c.audio[lang] = local(c.audio[lang]);
    for (const r of c.rows) if (r[3]) r[3][0] = local(r[3][0]);
  }
  imports.set(id,{urls,name:record.name,added:record.added,words:record.words});
  shelf.books[id]=b;
  for (const [k,v] of Object.entries(record.words || {})) {
    if (!shelf.words[k]) shelf.words[k]=v;
  }
}
function refreshMenu() {
  $("#books").replaceChildren(...Object.entries(shelf.books).map(([id,b]) =>
    new Option(b.langs.join(" + ").toUpperCase()+" · "+b.title,id)));
}
function textNode(tag,text) {
  const el=document.createElement(tag);
  el.textContent=text;
  return el;
}
function drawFiles() {
  const list=$("#list"), search=$("#search").value.trim().toLowerCase();
  const filter=$("#filter").value, sort=$("#sort").value;
  list.replaceChildren();
  const files=Object.entries(shelf.books).map(([id,b])=>{
    const pos=state.positions[id], record=imports.get(id);
    const audio=b.chapters.some(c=>Object.keys(c.audio).length || c.rows[0][3]);
    const percent=pos ? Math.min(100,Math.floor(100*(pos.chapter+(pos.row+1)/b.chapters[pos.chapter].rows.length)/b.chapters.length)) : 0;
    return {id,b,audio,percent,title:b.title,author:b.author||"",name:record?.name||"",
      recent:pos?.opened||0,added:record?.added||0};
  }).filter(f=>[f.title,f.name,f.author].join(" ").toLowerCase().includes(search)
    && (filter==="all" || (filter==="paired"? f.b.langs.length>1 : f[filter])));
  files.sort((x,y)=>typeof x[sort]==="string" ? x[sort].localeCompare(y[sort]) : y[sort]-x[sort]);
  for (const f of files) {
    const line=document.createElement("div");
    line.className="fileRow";
    const title=textNode("button",f.title);
    const description=[f.author,f.name || "Desktop shelf",f.audio?"Audio":""].filter(Boolean).join(" · ");
    title.append(textNode("small",description));
    title.onclick=()=>{
      $("#books").value=f.id;
      location.hash="read";
      openBook();
    };
    const progress=textNode("span",f.recent ? f.percent+"%" : "Unread");
    const meter=document.createElement("progress");
    meter.max=100;
    meter.value=f.percent;
    progress.append(meter);
    line.append(title,textNode("span",f.b.langs.join(" / ").toUpperCase()),
      textNode("span",f.b.chapters.length),progress);
    if (!original.has(f.id)) {
      const remove=textNode("button","×");
      remove.setAttribute("aria-label","Remove "+f.title);
      remove.onclick=async()=>{
        if (!confirm("Remove “"+f.title+"” from this device’s shelf? The original file stays on disk.")) return;
        await storeFile(f.id,null);
        for (const url of imports.get(f.id).urls.values()) URL.revokeObjectURL(url);
        imports.delete(f.id);
        delete state.positions[f.id];
        delete shelf.books[f.id];
        persist();
        refreshMenu();
        drawFiles();
      };
      line.append(remove);
    } else line.append(document.createElement("span"));
    list.append(line);
  }
  $("#summary").textContent=files.length+" of "+Object.keys(shelf.books).length+" files";
  if (!files.length) list.append(textNode("p",Object.keys(shelf.books).length?
    "No matches. Try a different search or filter.":"Choose Add files to start your library."));
}
function showFiles() {
  stop();
  $("#workspace").hidden=true;
  $("#files").hidden=false;
  $("main").hidden=$("footer").hidden=$("#home").hidden=$("#books").hidden=true;
  refreshMenu();
  drawFiles();
  scrollTo(0,0);
}
$("#leave").onclick=$("#home").onclick=()=>{location.hash="library";showFiles();};
addEventListener("hashchange",()=>{
  if (location.hash!=="#read") showFiles();
  else if ($("#files").hidden===false && shelf.books[state.last]) {
    $("#books").value=state.last;
    openBook();
  }
});
$("#search").oninput=$("#filter").onchange=$("#sort").onchange=drawFiles;
$("#add").onclick=()=>$("#import").click();

// Read only named files in a standard ZIP. No extraction to the filesystem.
async function zipEntries(blob) {
  const view=async(start,end)=>new DataView(await blob.slice(start,end).arrayBuffer());
  const tail=await view(Math.max(0,blob.size-65557),blob.size);
  let i=tail.byteLength-22;
  while (i>=0 && tail.getUint32(i,true)!==0x06054b50) i--;
  if (i<0) throw Error("Invalid ZIP or EPUB");
  const count=tail.getUint16(i+10,true), size=tail.getUint32(i+12,true), offset=tail.getUint32(i+16,true);
  if (count>12000 || size>8e6 || offset+size>blob.size) throw Error("Archive too large");
  const dir=await view(offset,offset+size);
  const items=new Map();
  let total=0;
  for (let j=0,p=0;j<count;j++) {
    if (dir.getUint32(p,true)!==0x02014b50) throw Error("Invalid ZIP directory");
    const length=dir.getUint16(p+28,true);
    const name=decoder.decode(new Uint8Array(dir.buffer,p+46,length));
    const method=dir.getUint16(p+10,true), bytes=dir.getUint32(p+20,true), start=dir.getUint32(p+42,true);
    const unpacked=dir.getUint32(p+24,true);
    items.set(name,async(type="")=>{
      const local=await view(start,start+30);
      const begin=start+30+local.getUint16(26,true)+local.getUint16(28,true);
      if (begin+bytes>blob.size || local.getUint32(0,true)!==0x04034b50) throw Error("Truncated file");
      const data=blob.slice(begin,begin+bytes,type);
      if (type && !method) return data;
      if ((total+=unpacked)>80e6 || method!==0 && method!==8) throw Error("Unsupported archive size or compression");
      if (!method) return data.text();
      const stream=data.stream().pipeThrough(new DecompressionStream("deflate-raw"));
      const input=stream.getReader(), chunks=[];
      let read=0;
      while (true) {
        const {done,value}=await input.read();
        if (done) break;
        if ((read+=value.length)>unpacked) throw Error("Invalid compressed size");
        chunks.push(value);
      }
      return new Blob(chunks).text();
    });
    p+=46+length+dir.getUint16(p+30,true)+dir.getUint16(p+32,true);
  }
  return items;
}
function xml(text) {
  const doc=new DOMParser().parseFromString(text,"application/xml");
  if (doc.querySelector("parsererror")) throw Error("Invalid EPUB XML");
  return doc;
}
function plain(text) {return text.replace(/\s+/g," ").trim();}
function addChapter(b,title,rows) {
  if (rows.length) b.chapters.push({title,rows,audio:{}});
}
async function epub(b,entries) {
  const container=xml(await entries.get("META-INF/container.xml")());
  const opf=container.querySelector("rootfile").getAttribute("full-path");
  const doc=xml(await entries.get(opf)());
  b.title=doc.querySelector("metadata title")?.textContent || b.title;
  b.author=doc.querySelector("metadata creator")?.textContent || "";
  b.langs[0]=doc.querySelector("metadata language")?.textContent.trim().split("-")[0] || b.langs[0];
  const files=new Map([...doc.querySelectorAll("manifest item")].map(el=>[el.id,el.getAttribute("href")]));
  for (const ref of doc.querySelectorAll("spine itemref")) {
    if (ref.getAttribute("linear")==="no") continue;
    const href=files.get(ref.getAttribute("idref"));
    const path=decodeURIComponent(new URL(href,"https://epub.invalid/"+opf).pathname.slice(1));
    if (!entries.has(path)) continue;
    const body=xml(await entries.get(path)());
    const title=body.querySelector("h1,h2,h3,title")?.textContent;
    const rows=[...body.querySelectorAll("p,li,pre,h1,h2,h3,h4,h5,h6")]
      .filter(el=>!el.querySelector("p,li")).map(el=>plain(el.textContent)).filter(Boolean);
    if (rows.length>1 && rows[0]===plain(title||"")) rows.shift();
    addChapter(b,plain(title||"") || "Section "+(b.chapters.length+1),rows.map(t=>[t,"",true]));
  }
}
function bilingualFile(b,text) {
  // Template content stays inert and only text nodes are copied into the book.
  const template=document.createElement("template");
  template.innerHTML=text;
  const doc=template.content;
  b.title=doc.querySelector("title")?.textContent || b.title;
  let title=b.title, rows=[];
  for (const el of doc.querySelectorAll("h1,h2,h3,h4,h5,h6,.paragraph")) {
    if (!el.matches(".paragraph")) {
      addChapter(b,title,rows);
      rows=[];
      title=plain(el.textContent);
      continue;
    }
    el.querySelectorAll(".pair").forEach((pair,i)=>{
      const [a,c]=pair.querySelectorAll("span[lang]");
      b.langs=[a.lang,c.lang];
      rows.push([a.textContent,c.textContent,i===0]);
    });
  }
  addChapter(b,title,rows);
}
function validate(b) {
  if (!b || typeof b.title!=="string" || !Array.isArray(b.langs) || !b.langs.length || b.langs.length>2 ||
      !b.langs.every(lang=>typeof lang==="string") || !Array.isArray(b.chapters) || !b.chapters.length)
    throw Error("No readable chapters");
  for (const c of b.chapters) {
    if (typeof c.title!=="string" || !Array.isArray(c.rows) || !c.rows.length ||
        !c.rows.every(r=>Array.isArray(r) && typeof r[0]==="string" && typeof r[1]==="string"))
      throw Error("Invalid chapter data");
  }
}
async function addFile(file) {
  const ext=file.name.split(".").pop().toLowerCase();
  const b={title:file.name.replace(/\.[^.]*$/,""),langs:[$("#source").value||"en"],
    lookup:$("#target").value||"es",chapters:[]};
  let books=[b], words={}, entries;
  if (ext==="zip" || ext==="epub") entries=await zipEntries(file);
  if (ext==="zip" || ext==="json") {
    const payload=JSON.parse(entries?await entries.get("library.json")():await file.text());
    books=Object.values(payload.books);
    words=payload.words||{};
  } else if (ext==="epub") await epub(b,entries);
  else if (ext==="html" || ext==="htm") bilingualFile(b,await file.text());
  else if (ext==="txt") {
    const lines=(await file.text()).trim().split(/\r?\n\s*\r?\n/).map(plain).filter(Boolean)
      .flatMap(t=>t.match(/.{1,3500}(?:\s|$)|.{1,3500}/gu)||[]);
    for(let i=0;i<lines.length;i+=100)
      addChapter(b,i?"Part "+(1+i/100):b.title,lines.slice(i,i+100).map(t=>[t,"",true]));
  } else throw Error("Choose EPUB, TXT, Libris HTML, ZIP or JSON");
  if (!books.length) throw Error("No books in this export");
  books.forEach(validate);
  for (const [direction,values] of Object.entries(words)) {
    if (!/^(synonyms|[a-z]{2,3})-[a-z]{2,3}$/i.test(direction) || shelf.words[direction]) continue;
    if (!values || !Object.values(values).every(v=>Array.isArray(v) && v.every(x=>typeof x==="string"))) continue;
    await storeFile(direction,values,"words");
    shelf.words[direction]=values;
  }
  for (const item of books) {
    const audioFiles={};
    async function include(name) {
      if (!entries || !/^audio\/\d+\.(mp3|wav|m4a|mp4|ogg|opus|aac|flac)$/.test(name) || !entries.has(name)) return false;
      const ext=name.split(".").pop();
      audioFiles[name]??=await entries.get(name)("audio/"+({mp3:"mpeg",m4a:"mp4"}[ext]||ext));
      return true;
    }
    for (const c of item.chapters) {
      const tracks={};
      for (const [lang,name] of Object.entries(c.audio||{})) if(await include(name)) tracks[lang]=name;
      c.audio=tracks;
      for(const row of c.rows) if(row[3] && !(await include(row[3][0]))) row.length=3;
    }
    const id="file-"+crypto.randomUUID();
    const record={book:item,audio:audioFiles,name:file.name,added:Date.now()};
    await storeFile(id,record);
    register(id,record);
  }
}
$("#import").onchange=async e=>{
  const errors=[];
  $("#add").disabled=true;
  for (const file of e.target.files) {
    $("#notice").textContent="Adding "+file.name+"…";
    try {await addFile(file);}
    catch(err){errors.push(file.name+" · "+err.message);}
  }
  e.target.value="";
  $("#notice").textContent=errors.join("\n");
  $("#search").value="";
  $("#filter").value="all";
  $("#add").disabled=false;
  showFiles();
};
async function startReader() {
  $("#add").disabled=true;
  try {
    db=await database();
    await restoreFiles();
    $("#add").disabled=false;
  } catch(err) {$("#notice").textContent="Local storage unavailable · "+err.message;}
  refreshMenu();
  const selected=new URLSearchParams(location.hash.slice(1)).get("book");
  if (selected && original.has(selected)) {
    $("#books").value=selected;
    openBook();
  } else if (location.hash==="#read" && shelf.books[state.last]) {
    $("#books").value=state.last;
    openBook();
  } else if (shelf.current && location.hash!=="#library") {
    $("#books").value=shelf.current;
    openBook();
  } else showFiles();
}
startReader();
