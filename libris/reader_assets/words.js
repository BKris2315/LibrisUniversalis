"use strict";
// Finds words in the installed lists, whatever their form. The rules below only
// suggest base forms. A suggestion counts if a dictionary has it as a headword.
const IRREGULAR = {
  en: `be am is are was were been being|have has had having|do does did done doing|go goes went gone going|
    say said|make made|take took taken|come came|see saw seen|know knew known|get got gotten|
    give gave given|find found|think thought|tell told|become became|leave left|feel felt|
    bring brought|begin began begun|keep kept|hold held|write wrote written|stand stood|hear heard|
    let|mean meant|meet met|run ran|pay paid|sit sat|speak spoke spoken|lie lay lain lying|lay laid|
    lead led|read|grow grew grown|lose lost|fall fell fallen|send sent|build built|understand understood|
    draw drew drawn|break broke broken|spend spent|cut|rise rose risen|drive drove driven|buy bought|
    wear wore worn|choose chose chosen|seek sought|throw threw thrown|catch caught|deal dealt|win won|
    fight fought|teach taught|eat ate eaten|sing sang sung|strike struck stricken|hang hung|shake shook shaken|
    ride rode ridden|feed fed|shoot shot|drink drank drunk|hit|arise arose arisen|fly flew flown|
    spin spun|sleep slept|blow blew blown|hide hid hidden|sell sold|swear swore sworn|bind bound|
    tear tore torn|bend bent|steal stole stolen|creep crept|sweep swept|weep wept|leap leapt|
    lean leant|kneel knelt|dream dreamt|burn burnt|learn learnt|spill spilt|smell smelt|spell spelt|
    spoil spoilt|cling clung|fling flung|sling slung|sting stung|swing swung|wring wrung|string strung|
    stick stuck|dig dug|slide slid|bite bit bitten|light lit|shine shone|freeze froze frozen|
    weave wove woven|swim swam swum|ring rang rung|sink sank sunk|spring sprang sprung|shrink shrank shrunk|
    stink stank stunk|forget forgot forgotten|forgive forgave forgiven|forbid forbade forbidden|
    bear bore borne born|beat beaten|wake woke woken|awake awoke awoken|tread trod trodden|flee fled|
    bleed bled|breed bred|speed sped|lend lent|grind ground|wind wound|stride strode stridden|
    slay slew slain|spit spat|shear shorn|sew sewn|show shown|saw sawn|swell swollen|mow mown|
    withdraw withdrew withdrawn|overcome overcame|undo undid undone|mistake mistook mistaken|
    can could can't cannot|will would won't|shall should shan't|may might|child children|man men|woman women|foot feet|tooth teeth|
    goose geese|mouse mice|louse lice|ox oxen|person people|die dice|good better best|bad worse worst|
    far farther farthest further furthest|little less least|much more most|many|
    I me my mine myself|you your yours yourself yourselves|he him his himself|she her hers herself|
    it its itself|we us our ours ourselves|they them their theirs themselves|who whom whose|
    this these|that those|a an`,
  hu: `megy mész megyek mennek ment mentek mentem menni menj menjen menjünk menne megyünk|
    jön jött jöttem jöttek jönni jöjj jöjjön gyere gyertek jönne|
    van vagyok vagy vagyunk vagytok vannak volt voltam voltak voltunk legyen legyek legyél legyenek|
    lesz lett lettem lettek leszek leszel lesznek lenni lenne lennének|
    eszik ettem evett ettek enni egyék egyen eszem|iszik ittam ivott ittak inni igyon iszom|
    tesz tett tettem tettek tenni tegyen tegye tedd teszi tette|
    vesz vett vettem vettek venni vegyen vegye vedd veszi vette|
    visz vitt vittem vittek vinni vigyen vigye vidd viszi vitte|
    hisz hitt hittem hittek hinni higgy higgye hidd hiszi hitte|
    alszik aludt aludtam aludtak aludni|fekszik feküdt feküdtek feküdni|
    nyugszik nyugodott nyugodtak nyugodni|ló lovat lovak lova lovon lovának lovát lovas lovuk|
    kő követ kövek köve kövön|fű füvet füvek füve füvön|hó havat hava havon|
    tó tavat tavak tava tavon|szó szavak szavát szava szavai szavakat|hő heve hevet|
    én engem nekem velem hozzám tőlem rólam rám bennem|te téged neked veled hozzád tőled rólad rád|
    ő őt neki vele hozzá tőle róla rá benne|mi minket bennünket nekünk velünk|
    ti titeket nektek veletek|ők őket nekik velük hozzájuk tőlük róluk rájuk|
    az azt annak azzal azok azokat arra abban abból|apa apja apám apád apjuk apánk apjának|anya anyja anyám anyád anyjuk anyánk anyjának|ez ezt ennek ezzel ezek ezeket erre ebben ebből`,
  es: `ser soy eres es somos son era eras eran fui fue fueron sido sea sean será|
    ir voy vas va vamos van iba iban ido vaya|estar estoy está están estaba estaban estuvo|
    haber he has ha hemos han había habían hubo haya|tener tengo tiene tienen tenía tuvo tuvieron|
    hacer hago hace hacen hizo hicieron hecho|decir digo dice dicen dijo dijeron dicho diciendo|
    poder puedo puede pueden podía pudo pudieron|querer quiero quiere quieren quiso|
    venir vengo viene vienen vino vinieron|poner pongo pone puso pusieron puesto|
    saber sé sabe supo|ver veo vio vieron visto|dar doy dio dieron|salir salgo|traer trajo|
    volver vuelve vuelto|abrir abierto|escribir escrito|morir muerto murió|dormir duerme durmió`,
  fr: `être suis es est sommes êtes sont était étaient été fut furent sera soit|
    avoir ai as a avons avez ont avait avaient eu eut aura ait|aller vais va vont ira aille|
    faire fais fait font faisait fit fera|dire dis dit disent|voir vois voit vu vit|
    venir viens vient venu vint|prendre prend pris prit|mettre met mis mit|
    pouvoir peux peut peuvent pu put|vouloir veux veut veulent voulu|savoir sais sait su sut|
    devoir dois doit dû|œil yeux|tenir tient tenu tint`,
  it: `essere sono sei è siamo siete era erano stato stata fu furono sarà sia|
    avere ho hai ha abbiamo avete hanno aveva avevano ebbe avuto|andare vado vai va vanno andato|
    fare faccio fa fanno fece fatto|dire dico dice dicono disse detto|vedere vide visto|
    venire vengo viene vengono venne venuto|potere posso può possono|volere voglio vuole vogliono|
    dovere devo deve devono|prendere prese preso|mettere mise messo|uomo uomini`,
  pt: `ser sou és é somos são era eram foi foram sido seja|ir vou vai vamos vão ia iam ido|
    estar estou está estão estava estavam esteve|ter tenho tem têm tinha tinham teve tido|
    haver há havia houve|fazer faço faz fazem fez fizeram feito|dizer digo diz dizem disse dito|
    poder posso pode podem pôde|querer quero quer quis|vir venho vem vêm veio vindo|ver vejo vê viu visto|
    pôr põe pôs posto|dar dou dá deu|saber sei soube|trazer trouxe`,
  de: `sein bin bist ist sind seid war waren warst gewesen wäre|haben hat hast hatte hatten gehabt hätte|
    werden wird wirst wurde wurden geworden würde|gehen ging gingen gegangen|kommen kam kamen gekommen|
    sehen sieht sah sahen gesehen|geben gibt gab gaben gegeben|nehmen nimmt nahm nahmen genommen|
    sprechen spricht sprach gesprochen|stehen stand standen gestanden|finden fand fanden gefunden|
    lassen lässt ließ ließen|liegen lag lagen gelegen|sitzen saß saßen gesessen|
    halten hält hielt hielten|fallen fällt fiel fielen|laufen läuft lief liefen|tragen trägt trug|
    wissen weiß wusste gewusst|denken dachte gedacht|bringen brachte gebracht|rufen rief|
    schlagen schlägt schlug|ziehen zog zogen gezogen|können kann konnte|müssen muss musste|
    wollen will wollte|sollen soll|dürfen darf durfte|mögen mag mochte|essen isst aß|werfen warf geworfen`,
};
const irregular = {};
for (const [lang,text] of Object.entries(IRREGULAR)) {
  irregular[lang] = new Map();
  for (const line of text.split("|")) {
    const [base,...forms] = line.trim().toLowerCase().split(/\s+/);
    for (const form of forms) irregular[lang].set(form,[...(irregular[lang].get(form) || []),base]);
  }
}
// Endings with what may replace them. "=" stands for a doubled consonant
// that becomes single, as in stopped.
const ENDINGS = {
  en: `'s:|s':s:|ies:y:ie|ves:f:fe|es::e|s:|ied:y:ie|ed::e:=|ying:ie:y|ing::e:=|iest:y|est::e:=|
    ier:y|er::e:=|ily:y|bly:ble|ally:al:ic|ly::le|iness:y|ness:|n't:|'ll:|'re:|'ve:|'d:|'m:|in':ing`,
  es: `ces:z|es::e|s:|as:o:a|os:o|a:o|mente::o|ísimo:o|ito:o|ita:a:o|
    ándose:ar|ándo:ar|ando:ar|iéndose:er:ir|iendo:er:ir|yendo:er:ir|ado:ar|ada:ar|ados:ar|adas:ar|
    ido:er:ir|ida:er:ir|idos:er:ir|idas:er:ir|o:ar:er:ir|as:ar|a:ar:er:ir|amos:ar|an:ar:er:ir|es:er:ir|
    e:er:ir:ar|emos:er:ar|imos:ir:er|en:er:ir:ar|é:ar|aste:ar|ó:ar|aron:ar|í:er:ir|iste:er:ir|ió:er:ir|
    ieron:er:ir|aba:ar|abas:ar|ábamos:ar|aban:ar|ía:er:ir:|ías:er:ir|íamos:er:ir|ían:er:ir|
    ará:ar|arán:ar|erá:er|erán:er|irá:ir|irán:ir|aría:ar|ería:er|iría:ir|ara:ar|aran:ar|iera:er:ir|ieran:er:ir|
    lo:|la:|los:|las:|le:|les:|se:|me:|te:|nos:`,
  fr: `aux:al:au|x:|es::e|s:|e:|ment::e|ée:er|ées:er|és:er|é:er|ant:er:ir:re|e:er|es:er|ent:er:re:ir|
    ons:er:ir:re|ez:er:ir:re|ais:er:ir:re|ait:er:ir:re|aient:er:ir:re|ai:er|a:er|èrent:er|âmes:er|
    it:ir:re|is:ir:re|irent:ir:re|issait:ir|issaient:ir|issant:ir|i:ir|ie:ir|u:re:oir:ir|ue:re:oir|us:re:oir|
    era:er|eront:er|erait:er|ira:ir|irait:ir|euse:eux:eur|ive:if|elle:el|enne:en`,
  it: `chi:co|ghi:go|che:ca|ghe:ga|i:o:e:a|e:a:o|a:o|mente::o:e|ando:are|endo:ere:ire|
    ato:are|ata:are|ati:are|ate:are|uto:ere|uta:ere|uti:ere|ito:ire|ita:ire|iti:ire|
    o:are:ere:ire|a:are|e:ere:ire|iamo:are:ere:ire|ano:are|ono:ere:ire|ava:are|avano:are|eva:ere|evano:ere|
    iva:ire|ivano:ire|ò:are|arono:are|é:ere|erono:ere|ì:ire|irono:ire|erà:are:ere|eranno:are:ere|irà:ire|
    erebbe:are:ere|si:|lo:|la:|li:|le:|gli:|ne:|ci:|mi:|ti:`,
  pt: `ões:ão|ães:ão|ãos:ão|ais:al|éis:el|óis:ol|ns:m|es::e|s:|a:o|as:o:a|os:o|mente::o|
    ando:ar|endo:er|indo:ir|ado:ar|ada:ar|ados:ar|adas:ar|ido:er:ir|ida:er:ir|idos:er:ir|
    o:ar:er:ir|a:ar:er:ir|e:er:ir:ar|am:ar:er:ir|em:er:ir:ar|amos:ar|emos:er|imos:ir|ou:ar|ei:ar|aram:ar|
    eu:er|iu:ir|eram:er|iram:ir|ava:ar|avam:ar|ia:er:ir|iam:er:ir|ará:ar|erá:er|irá:ir|aria:ar|eria:er|iria:ir`,
  de: `en::e|ern::er|er::e|es::e|em:|e:|n:|s:|est:en|st:en|et:en|t:en|te:en|ten:en|test:en|tet:en|
    ete:en|eten:en|end:en|ende:en|enden:en|er:|erer:|ste:|sten:|innen:in`,
  hu: `ban:|ben:|ba:|be:|ból:|ből:|ról:|ről:|ra:|re:|tól:|től:|nak:|nek:|nál:|nél:|hoz:|hez:|höz:|
    on:|en:|ön:|n:|val:|vel:|al:=|el:=|vá:|vé:|á:=|é:=|ig:|ért:|ként:|kor:|képpen:|szor:|szer:|ször:|
    at:|et:|ot:|öt:|t:|ak:|ek:|ok:|ök:|k:|am:|em:|om:|öm:|m:|ad:|ed:|od:|öd:|d:|ja:|je:|a:|e:|
    unk:|ünk:|nk:|juk:|jük:|uk:|ük:|atok:|etek:|otok:|ötök:|tok:|tek:|tök:|aik:|eik:|jaik:|jeik:|ik:|
    ai:|ei:|jai:|jei:|i:|é:|éi:|s:|os:|as:|es:|ös:|bb:|abb:|ebb:|obb:|an:|ul:|ül:|lag:|leg:|
    sz:|asz:|esz:|ol:|ell:|öl:|nek:|anak:|enek:|ja:|i:|ják:|ik:|játok:|itek:|lak:|lek:|
    ott:|ett:|ött:|tt:|ta:|te:|tam:|tem:|tak:|tek:|ták:|ték:|tál:|tél:|tuk:|tük:|tátok:|tétek:|
    otta:|ette:|ötte:|ottam:|ettem:|ottak:|ettek:|öttek:|ották:|ették:|ottuk:|ettük:|
    na:|ne:|ná:|né:|nám:|ném:|nák:|nék:|nánk:|nénk:|nának:|nének:|ana:|ene:|aná:|ené:|anának:|enének:|
    ni:|ani:|eni:|nia:|nie:|niuk:|niük:|va:|ve:|ván:|vén:|ó:|ő:|andó:|endő:|ás:|és:|ása:|ése:|
    j:|jon:|jen:|jön:|jak:|jek:|jenek:|janak:|junk:|jünk:|jatok:|jetek:|jál:|jél:|jam:|jem:|
    hat:|het:|gat:|get:|ít:|ság:|ség:`,
};
const endings = Object.fromEntries(Object.entries(ENDINGS).map(([lang,text])=>[
  lang,text.split("|").map(x=>x.trim().split(":")).sort((a,b)=>b[0].length-a[0].length),
]));
const HUNGARIAN_PREFIX = /^(meg|el|ki|be|fel|föl|le|át|rá|vissza|össze|hozzá|oda|ide|haza|végig|körül|szét|bele)(?=.{3})/;
const LONG = {a:"á",e:"é",i:"í",o:"ó",ö:"ő",u:"ú",ü:"ű"};

// Spellings that a Hungarian stem has without its ending.
function hungarianStems(stem) {
  const result=[stem];
  if (/á$/.test(stem)) result.push(stem.slice(0,-1)+"a");
  if (/é$/.test(stem)) result.push(stem.slice(0,-1)+"e");
  result.push(stem+"ik");
  const vowel=stem.match(/^(.*)([aeiuü])([^aáeéiíoóöőuúüű]{1,2})$/);
  if (vowel) result.push(vowel[1]+LONG[vowel[2]]+vowel[3]);
  const dropped=stem.match(/^(.*[^aáeéiíoóöőuúüű])([^aáeéiíoóöőuúüű])$/);
  if (dropped) for (const v of "oeö") result.push(dropped[1]+v+dropped[2]);
  return result;
}
function single(stem) {
  // Hungarian doubles only the first letter of sz, gy and the like.
  const digraph=stem.match(/^(.*)(s)(sz)$|^(.*)(g|n|t|l)(\5y)$|^(.*)(z)(zs)$|^(.*)(c)(cs)$/);
  if (digraph) return digraph.filter((x,i)=>x!==undefined && i%3!==2).slice(1).join("");
  return /([^aeiou])\1$/.test(stem) ? stem.slice(0,-1) : null;
}
function shorter(word,lang) {
  const result=[];
  for (const [ending,...replacements] of endings[lang] || []) {
    if (!word.endsWith(ending) || word.length-ending.length<2) continue;
    const stem=word.slice(0,-ending.length);
    for (const replacement of replacements.length ? replacements : [""]) {
      const base=replacement==="=" ? single(stem) : stem+replacement;
      if (base && (lang==="hu" || base.length>2 || ending.includes("'"))) result.push(...lang==="hu" ? hungarianStems(base) : [base]);
    }
  }
  if (lang==="hu" && /^leg.{3}/.test(word)) result.push(word.slice(3));
  if (lang==="de") {
    for (const base of [...result,word]) {
      if (/^ge.{3}/.test(base)) result.push(base.slice(2));
      if (/[äöü]/.test(base)) result.push(base.replace(/ä/g,"a").replace(/ö/g,"o").replace(/ü/g,"u"));
    }
  }
  return result;
}
function plainWord(word) {
  return word.normalize("NFC").replace(/\u00ad/g,"").replace(/[’‘`]/g,"'").toLocaleLowerCase();
}
// Return the headwords for a word, most likely first. "known" tests a headword.
function headwords(word,lang,known) {
  word=plainWord(word);
  const found=[];
  const add=x=>{ if (known(x) && !found.includes(x)) found.push(x); };
  add(word);
  (irregular[lang]?.get(word) || []).forEach(add);
  if (found.length) return found.slice(0,3);
  const search=start=>{
    // Hungarian stacks endings. Elsewhere one or two steps are enough.
    let level=[start];
    const seen=new Set(level);
    for (let depth=0;depth<(lang==="hu" ? 4 : 2) && !found.length;depth++) {
      const next=[];
      for (const form of level) for (const base of shorter(form,lang)) {
        if (seen.has(base)) continue;
        seen.add(base);
        next.push(base);
        add(base);
        (irregular[lang]?.get(base) || []).forEach(add);
      }
      level=next.slice(0,400);
    }
  };
  search(word);
  if (!found.length && lang==="hu") {
    const rest=word.replace(HUNGARIAN_PREFIX,"");
    if (rest!==word) {
      add(rest);
      (irregular.hu.get(rest) || []).forEach(add);
      if (!found.length) search(rest);
    }
  }
  return found.slice(0,2);
}

const reverseLists = new Map();
// Index a word list by its translations, for the opposite direction.
function reversed(list) {
  if (!list) return null;
  if (!reverseLists.has(list)) {
    const index=new Map();
    for (const [head,meanings] of Object.entries(list)) for (const meaning of meanings) {
      const key=plainWord(meaning).replace(/^to /,"").replace(/ \(.*\)$/,"");
      const heads=index.get(key);
      if (!heads) index.set(key,[head]);
      else if (heads.length<12 && !heads.includes(head)) heads.push(head);
    }
    reverseLists.set(list,index);
  }
  return reverseLists.get(list);
}
// Return [headword, translations] pairs, or null without a word list.
function translations(word,lang,target,lists) {
  const direct=lists[lang+"-"+target], back=reversed(lists[target+"-"+lang]);
  if (!direct && !back) return null;
  const own=x=>direct && Object.hasOwn(direct,x) && Array.isArray(direct[x]) ? direct[x] : [];
  const guess=x=>own(x)[0]?.startsWith("≈ ");
  // A guess for "pasos" must not hide the stated translations of "paso".
  const exact=plainWord(word);
  let heads=headwords(word,lang,x=>own(x).length ? !guess(x) : back?.has(x));
  if (guess(exact)) heads.push(exact);
  if (!heads.length) heads=headwords(word,lang,guess);
  return heads.map(head=>[head,own(head).length ? own(head) : back.get(head)]);
}
function synonyms(word,lang,lists) {
  const list=lists["synonyms-"+lang];
  if (!list) return [];
  return headwords(word,lang,x=>Object.hasOwn(list,x) && Array.isArray(list[x])).slice(0,1)
    .map(head=>[head,list[head]]);
}
