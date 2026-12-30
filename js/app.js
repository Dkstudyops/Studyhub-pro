const CFG = window.APP_CONFIG || {};

// --- MODULAR SHARD & MANIFEST ENGINE (v6.2) ---
let MANIFEST = window.DATA_MANIFEST || null;
const LOADED_SHARDS = new Set();
const FULL_Q_MAP = new Map();
let META_ITEMS = [];
let isStartingQuiz = false;

let appLang = localStorage.getItem('sh5_lang') || 'both';
let userName = localStorage.getItem('sh5_user') || 'Aspirant';
let savedIds = JSON.parse(localStorage.getItem('sh5_saved') || '[]');
let stats = JSON.parse(localStorage.getItem('sh5_stats') || '{"attempted":0,"correct":0}');
let subStats = JSON.parse(localStorage.getItem('sh5_sub_stats') || '{}');
let testHistory = JSON.parse(localStorage.getItem('sh5_history') || '[]');
let activeTarget = JSON.parse(localStorage.getItem('sh5_target') || '{"exam":"BPSC","sub":"Combined, ASO, AEDO & Commission Exams","icon":"🏛️"}');

let taxLevel = 1, selBoard = null, selExam = null, selStage = null;
let selectedTopicSubject = null;
let currentFilter = { modeType: 'all', title: 'Daily Mixed Booster' };
let quizMode = 'practice', cfgCount = 'all', cfgPos = 1, cfgNeg = 0.33;
let activePos = 1, activeNeg = 0.33, lastShareText = '';
let calcPos = 2, calcNeg = 0.5;
let activeQs = [], curIdx = 0, answers = [], visited = [], markedReview = [];
let totalTimeSec = 0, timerSec = 0, timerId = null, lastResultData = [], currentSolFilter = 'all';
let selectedReportIssue = 'Wrong Answer Key';

const OPT_TAGS = ['A', 'B', 'C', 'D', 'E'];
const getOptTag = (i) => OPT_TAGS[i] || String.fromCharCode(65 + i);
const escJs = (s) => String(s || '').replace(/\\/g, '\\\\').replace(/'/g, "\\'");

const getTxt = (v) => !v ? '' : (typeof v === 'string' ? v : (v[appLang] || v.en || v.hi || ''));
const getPlainTxt = (v) => cleanOptionDisplayText(getTxt(v).replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>/g, '').trim());
const getOpts = (v) => !v ? [] : (Array.isArray(v) ? v : (v[appLang] || v.en || v.hi || []));

// --- HIDE SPOILER TAGS ([BPSC Starred (*) — Flawed Options]) FROM QUESTIONS & OPTIONS ---
function cleanOptionDisplayText(raw) {
  if (!raw) return '';
  let s = String(raw);
  s = s.replace(/\s*\[[^\]]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित|\(\*\))[^\]]*\]/gi, '');
  s = s.replace(/\s*\([^\)]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित)[^\)]*\)/gi, '');
  s = s.replace(/\s*\(\*\)\s*/g, ' ');
  s = s.replace(/\s*[—–\-:]\s*(?:BPSC\s*Starred|Starred|Flawed\s*Options?|त्रुटिपूर्ण\s*विकल्प).*$/gi, '');
  return s.replace(/\s+/g, ' ').trim();
}

function stripDuplicateOptionsFromStem(raw, optList) {
  if (!raw || !Array.isArray(optList) || optList.length < 2) return raw;
  const s = String(raw);
  const opt0 = cleanOptionDisplayText(optList[0]).toLowerCase().slice(0, 20).trim();
  const opt1 = cleanOptionDisplayText(optList[1]).toLowerCase().slice(0, 20).trim();
  if (!opt0 || !opt1) return s;

  const m = s.match(/(?:^|\n|<br\s*\/?>|\s)\(?[aAकअ]\)[\.\)]?\s+/);
  if (!m) return s;
  const startIdx = m.index;
  const tail = s.slice(startIdx);
  const tailLow = cleanOptionDisplayText(tail.replace(/<[^>]+>/g, ' ')).toLowerCase();
  if (tailLow.includes(opt0) && tailLow.includes(opt1) && /\(?[bBखब]\)[\.\)]?\s+/.test(tail)) {
    return s.slice(0, startIdx).trim();
  }
  return s;
}

function loadScriptTag(src) {
  return new Promise((resolve, reject) => {
    const sc = document.createElement('script');
    sc.src = src;
    sc.async = true;
    sc.onload = () => resolve();
    sc.onerror = () => reject(new Error(`Failed to load ${src}`));
    document.head.appendChild(sc);
  });
}

async function bootDataIndex() {
  META_ITEMS = [];
  MANIFEST = window.DATA_MANIFEST || null;

  if (!MANIFEST) {
    try {
      await loadScriptTag(`data/manifest.js?t=${Date.now()}`);
      MANIFEST = window.DATA_MANIFEST || null;
    } catch (_) {
      MANIFEST = null;
    }
  }

  if (MANIFEST && Array.isArray(MANIFEST.rows) && MANIFEST.tables) {
    const t = MANIFEST.tables;
    MANIFEST.rows.forEach(r => {
      const examName = (t.exams[r[4]] || '').trim();
      const stageVal = (t.stages[r[5]] || '').trim();
      const yearVal = (t.years[r[6]] || '').trim();
      const shiftVal = (t.shifts[r[7]] || '').trim();
      META_ITEMS.push({
        id: r[0],
        subject: t.subjects[r[1]] || '',
        subSubject: t.subSubjects[r[2]] || '',
        topic: t.topics[r[3]] || 'General',
        source: { exam: examName, stage: stageVal, date: yearVal, shift: shiftVal },
        exams: examName ? [examName] : [],
        stage: stageVal,
        year: yearVal,
        shift: shiftVal,
        difficulty: t.difficulties[r[8]] || 'Moderate',
        shard: t.shards[r[9]] || ''
      });
    });
    return;
  }

  if (!Array.isArray(window.MASTER_QUESTIONS)) {
    try {
      await loadScriptTag(`data/questions.js?t=${Date.now()}`);
    } catch (_) {
      // No data file present yet
    }
  }
  if (Array.isArray(window.MASTER_QUESTIONS)) {
    window.MASTER_QUESTIONS.forEach(q => {
      if (q && q.id) FULL_Q_MAP.set(q.id, q);
      META_ITEMS.push(q);
    });
  }
}

function loadSingleShard(shardFile) {
  if (!shardFile || LOADED_SHARDS.has(shardFile)) return Promise.resolve();
  if (window.STUDYHUB_SHARDS && Array.isArray(window.STUDYHUB_SHARDS[shardFile])) {
    window.STUDYHUB_SHARDS[shardFile].forEach(q => { if (q && q.id) FULL_Q_MAP.set(q.id, q); });
    LOADED_SHARDS.add(shardFile);
    return Promise.resolve();
  }
  const ver = (MANIFEST && MANIFEST.version) ? `?v=${MANIFEST.version}` : '';
  return loadScriptTag(`data/${shardFile}${ver}`).then(() => {
    const arr = (window.STUDYHUB_SHARDS && window.STUDYHUB_SHARDS[shardFile]) || [];
    arr.forEach(q => { if (q && q.id) FULL_Q_MAP.set(q.id, q); });
    LOADED_SHARDS.add(shardFile);
  });
}

async function ensureShardsLoaded(shardList) {
  const unique = Array.from(new Set((shardList || []).filter(Boolean))).filter(s => !LOADED_SHARDS.has(s));
  if (!unique.length) return;
  await Promise.all(unique.map(loadSingleShard));
}

async function loadAllShardsForAdmin() {
  if (!MANIFEST || !Array.isArray(MANIFEST.shards)) return;
  await ensureShardsLoaded(MANIFEST.shards.map(s => s.file));
}

// --- CLEAN QUESTION FORMATTER (FIXES STATEMENT / A-R / MATCH QUESTIONS + DUPLICATE OPTIONS) ---
function formatQuestionText(raw, optList = null) {
  if (!raw) return '';
  let s = String(optList ? stripDuplicateOptionsFromStem(raw, optList) : raw)
    .replace(/\r\n?/g, '\n')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/\s*\[[^\]]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित|\(\*\))[^\]]*\]/gi, '')
    .trim();
  if (!s) return '';

  const hasNum = /(?:^|[\s:।.;\n])1\.\s+/.test(s) && /[\s:।.;\n]2\.\s+/.test(s);
  const hasParen = /(?:^|[\s:।.;\n])\(1\)\s+/.test(s) && /[\s:।.;\n]\(2\)\s+/.test(s);
  const hasRoman = /(?:^|[\s:।.;\n])I\.\s+/.test(s) && /[\s:।.;\n]II\.\s+/.test(s);

  if (hasNum) {
    s = s.replace(/([:।.;?!])\s+([1-6]\.\s+)/g, '$1\n$2');
    s = s.replace(/([^\n\d])\s+([2-6]\.\s+)(?=[A-Za-z\u0900-\u097F"'‘“(])/g, '$1\n$2');
  }
  if (hasParen) {
    s = s.replace(/([^\n])\s+(\([1-6]\)\s+)/g, '$1\n$2');
  }
  if (hasRoman) {
    s = s.replace(/([:।.;?!])\s+((?:I|II|III|IV|V)\.\s+)/g, '$1\n$2');
  }

  s = s.replace(
    /([^\n])\s+((?:Assertion\s*\(A\)|Reason\s*\(R\)|कथन\s*\([Aअ]\)|अभिकथन\s*\([Aअ]\)|कारण\s*\([Rकब]\)|List[\s\-]*I\b|List[\s\-]*II\b|सूची[\s\-]*(?:I|II|1|2)\b)\s*[:\-]?)/gi,
    '$1\n$2'
  );

  if (hasNum || hasParen || hasRoman || s.includes('\n')) {
    s = s.replace(
      /([.।?!:])\s+((?:Which\s+of\s+the\s+(?:above|following|statements)|Select\s+the\s+correct|Choose\s+the\s+correct|Find\s+the\s+correct|Codes?\s*:|इनमें\s+से|उपर्युक्त\s+में\s+से|उपरोक्त\s+में\s+से|निम्नलिखित\s+में\s+से\s+कौन|नीचे\s+दिए\s+गए\s+कूट|कूट\s*:|सही\s+उत्तर\s+चुनिए))/gi,
      '$1\n$2'
    );
  }

  const lines = s.split('\n').map(l => l.trim()).filter(Boolean);
  if (lines.length <= 1) return lines[0] || '';

  const stmtStartRx = /^(?:[1-6]\.|\([1-6]\)|(?:I|II|III|IV|V)\.|Assertion\s*\(A\)|Reason\s*\(R\)|कथन\s*\([Aअ]\)|अभिकथन\s*\([Aअ]\)|कारण\s*\([Rकब]\)|List[\s\-]*I\b|List[\s\-]*II\b|सूची[\s\-]*(?:I|II|1|2)\b)/i;

  return lines.map((ln, idx) => {
    if (stmtStartRx.test(ln)) {
      return `<div class="q-stmt-line">${ln}</div>`;
    }
    const cls = idx > 0 ? 'q-stem-tail' : 'q-stem-head';
    return `<div class="${cls}">${ln}</div>`;
  }).join('');
}

function getDualQuestionHtml(v, optsObj = null) {
  if (!v) return '';
  const enOpts = Array.isArray(optsObj) ? optsObj : (optsObj?.en || null);
  const hiOpts = Array.isArray(optsObj) ? optsObj : (optsObj?.hi || enOpts);

  if (typeof v === 'string') return formatQuestionText(v, enOpts);
  if (appLang === 'both') {
    if (v.en && v.hi) {
      return `<div class="lang-en">${formatQuestionText(v.en, enOpts)}</div><div class="lang-hi">${formatQuestionText(v.hi, hiOpts)}</div>`;
    }
    return formatQuestionText(v.en || v.hi || '', enOpts);
  }
  const activeOpts = appLang === 'hi' ? hiOpts : enOpts;
  return formatQuestionText(v[appLang] || v.en || v.hi || '', activeOpts);
}

function getDualHtml(v) {
  if (!v) return '';
  if (typeof v === 'string') return v;
  if (appLang === 'both') {
    if (v.en && v.hi) return `<div class="lang-en">${v.en}</div><div class="lang-hi">${v.hi}</div>`;
    return v.en || v.hi || '';
  }
  return v[appLang] || v.en || v.hi || '';
}

function ensureSolutionStyles() {
  if (document.getElementById('sh-sol-editorial-styles')) return;
  const style = document.createElement('style');
  style.id = 'sh-sol-editorial-styles';
  style.textContent = `
    .q-stem-head { margin-bottom:6px; line-height:1.58; }
    .q-stmt-line { margin-top:5px; padding-left:10px; border-left:2px solid rgba(148,163,184,0.34); line-height:1.58; }
    .q-stem-tail { margin-top:7px; line-height:1.52; font-weight:600; }
    .sol-bullet-row { display:flex; gap:7px; align-items:flex-start; margin-bottom:6px; line-height:1.62; }
    .sol-bullet-dot { color:var(--muted); font-weight:700; flex-shrink:0; }
    .sol-sub { margin-top:9px; padding:9px 11px; border-radius:7px; background:rgba(148,163,184,0.06); border-left:2px solid rgba(148,163,184,0.38); line-height:1.62; }
    .sol-sub-label { font-size:0.72em; font-weight:700; letter-spacing:0.05em; text-transform:uppercase; margin-bottom:5px; }
    .sol-sub-cap { background:rgba(148,163,184,0.06); border-left-color:rgba(148,163,184,0.52); }
    .sol-lbl-cap { color:#cbd5e1; }
    body.light .sol-lbl-cap { color:#334155; }
    .sol-sub-conf { background:rgba(14,165,233,0.045); border-left-color:rgba(56,189,248,0.45); }
    .sol-lbl-conf { color:#7dd3fc; }
    body.light .sol-lbl-conf { color:#0369a1; }
    .sol-sub-trap { background:rgba(217,119,6,0.04); border:1px solid rgba(148,163,184,0.16); border-left:2px solid rgba(217,119,6,0.52); }
    .sol-lbl-trap { color:#e2b46b; }
    body.light .sol-lbl-trap { color:#92400e; }
    .sol-sub-legacy-trap { background:rgba(217,119,6,0.035); border-left-color:rgba(217,119,6,0.38); }
    .sol-lbl-legacy-trap { color:#d6a354; }
    body.light .sol-lbl-legacy-trap { color:#92400e; }
    .sol-sub-legacy-twist { background:rgba(148,163,184,0.05); border-left-color:rgba(148,163,184,0.40); }
    .sol-lbl-legacy-twist { color:#a8b4d0; }
    body.light .sol-lbl-legacy-twist { color:#475569; }
    .sol-trap-head { display:flex; gap:6px; align-items:flex-start; margin-top:9px; font-size:0.96em; color:var(--text); line-height:1.52; }
    .sol-trap-head:first-of-type { margin-top:2px; }
    .sol-trap-dot, .sol-trap-subdot { color:var(--muted); flex-shrink:0; font-size:0.95em; }
    .sol-trap-tag-row { padding-left:14px; margin-top:2px; }
    .sol-trap-tag { display:inline-block; margin-left:6px; padding:1px 6px; border-radius:4px; background:rgba(148,163,184,0.14); color:var(--muted); font-size:0.78em; font-weight:500; vertical-align:middle; }
    .sol-trap-tag-row .sol-trap-tag { margin-left:0; }
    .sol-trap-item { display:flex; gap:7px; align-items:flex-start; margin-top:4px; padding-left:14px; font-size:0.93em; line-height:1.62; color:var(--text); opacity:0.94; }
    .sol-hi-sep { margin-top:12px; padding-top:12px; border-top:1px solid rgba(148,163,184,0.18); }
  `;
  document.head.appendChild(style);
}

function beautifySolutionText(raw) {
  ensureSolutionStyles();
  if (!raw) return '';
  let s = String(raw).trim();
  if (!s) return '';

  s = s.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
  s = s.replace(/\r\n?/g, '\n').replace(/<br\s*\/?>/gi, '\n');

  s = s.replace(
    /([^\n•>])\s+((?:<b>\s*)?(?:360°?\s*(?:Revision|रिवीज़न|रिवीजन)|Confusion\s*Killer|कन्फ़्यूज़न\s*किलर|कन्फ्यूजन\s*किलर|Examiner(?:'s|’s)?\s*Trap\s*Zone|एग्ज़ामिनर(?:'स| का)?\s*ट्रैप\s*ज़ोन|एग्जामिनर\s*ट्रैप\s*जोन|Exam\s*Trap|परीक्षा\s*ट्रैप|Next\s*Exam\s*Twist|अगला\s*संभावित\s*सवाल|Trap\s+\d+\s*:|ट्रैप\s+\d+\s*:))/gi,
    '$1\n$2'
  );

  const hasRichStructure = s.includes('\n') || s.includes('•');

  if (!hasRichStructure) {
    s = s.replace(
      /\s*(?:;\s*|\|\s*|\s+)(?=(?:Options?\s+\(?[A-E]|विकल्प\s*\(?[A-Eक-ङa-e]|Statement\s+\d|कथन\s+\d|Note:|नोट:|Exception:|अपवाद:|Formula:|सूत्र:|⚡|⚠️|🎯))/gi,
      '\n• '
    );
    if (!s.includes('\n') && s.length > 150) {
      s = s.replace(/([a-z]{3,}|\)|%)\.\s+(?=[A-Z])/g, '$1.\n');
      s = s.replace(/।\s+(?=[^\s])/g, '।\n');
    }
  }

  const lines = s.split('\n').map(l => l.trim()).filter(Boolean);

  const capRegex = /^(?:<(?:b|strong)>\s*)?📌?\s*(?:<(?:b|strong)>\s*)?(?:360°?\s*(?:Revision\s*Capsule|Master\s*Capsule|रिवीज़न\s*कैप्सूल|रिवीजन\s*कैप्सूल))\s*:?\s*(?:<\/(?:b|strong)>)?\s*:?\s*/i;
  const confRegex = /^(?:<(?:b|strong)>\s*)?⚡?\s*(?:<(?:b|strong)>\s*)?(?:Confusion\s*Killer|कन्फ़्यूज़न\s*किलर|कन्फ्यूजन\s*किलर)\s*:?\s*(?:<\/(?:b|strong)>)?\s*:?\s*/i;
  const trapZoneRegex = /^(?:<(?:b|strong)>\s*)?(?:\d+\.\s*)?[⚠🎯🧠🔥]*\s*(?:<(?:b|strong)>\s*)?(?:Examiner(?:'s|’s)?\s*Trap\s*Zone|एग्ज़ामिनर(?:'स| का)?\s*ट्रैप\s*ज़ोन|एग्जामिनर\s*ट्रैप\s*जोन)(?:\s*\([^)]*\))?\s*:?\s*(?:<\/(?:b|strong)>)?\s*:?\s*/i;
  const legacyTrapRegex = /^(?:<(?:b|strong)>\s*)?⚠️?\s*(?:<(?:b|strong)>\s*)?(?:Exam\s*Trap|परीक्षा\s*ट्रैप|एग्जाम\s*ट्रैप)\s*:?\s*(?:<\/(?:b|strong)>)?\s*:?\s*/i;
  const legacyTwistRegex = /^(?:<(?:b|strong)>\s*)?🎯?\s*(?:<(?:b|strong)>\s*)?(?:Next\s*Exam\s*Twist|अगला\s*संभावित\s*सवाल|एग्जाम\s*ट्विस्ट)\s*:?\s*(?:<\/(?:b|strong)>)?\s*:?\s*/i;
  const trapHeadRegex = /^(?:<(?:b|strong)>\s*)?(?:Trap|ट्रैप)\s*\d*\s*:/i;
  const examTagOnlyRegex = /^\[[^\]]*(?:BPSC|SSC|RRB|CDS|NDA|UPSC|PCS|TRE|BSSC|NTPC|ALP|Group\s*D|NCERT|PYQ)[^\]]*\]$/i;
  const trapSubLabelRegex = /^((?:Myth|Common\s*Mistake|Pitfall|Reality|Truth|Correct\s*Rule|भ्रम|सबसे\s*आम\s*गलती|आम\s*गलती|सत्य|सही\s*नियम)\s*:)/i;

  const out = [];
  let activeBox = null;

  const flushBox = () => {
    if (!activeBox) return;
    out.push(
      `<div class="sol-sub ${activeBox.cls}"><div class="sol-sub-label ${activeBox.lblCls}">${activeBox.title}</div>${activeBox.items.join('')}</div>`
    );
    activeBox = null;
  };

  const renderInlineBullet = (txt, forceBullet) => {
    let body = txt;
    if (!/^<(?:b|strong)>/i.test(body)) {
      body = body.replace(
        /^((?:Options?\s+\(?[A-E](?:\s*(?:&|and)\s*\(?[A-E]\)?)?\)?(?:\s*\([^)]+\))?|विकल्प\s*\(?[A-Eक-ङa-e](?:\s*(?:एवं|व|&)\s*\(?[A-Eक-ङa-e]\)?)?\)?(?:\s*\([^)]+\))?|Statement\s+\d+|कथन\s+\d+|Concept|अवधारणा|Mechanism\s*\/\s*Key\s*Facts|प्रक्रिया\s*\/\s*मुख्य\s*तथ्य|Definition|परिभाषा|Revision|रिवीज़न|Formula|सूत्र|Note|नोट|Exception|अपवाद|Memory\s*Hook|मेमोरी\s*हुक|Bonus\s*PYQ|बोनस\s*PYQ|Latest\s*Update|ताज़ा\s*अपडेट)\s*:)/i,
        '<b>$1</b>'
      );
    }
    if (!/<[a-z]/i.test(body)) {
      body = body.replace(/\b(Article\s+\d+[A-Z]?|Schedule\s+\d+|Section\s+\d+|Part\s+[IVX]+|\d+(?:st|nd|rd|th)\s+Amendment)\b/gi, '<b>$1</b>');
      body = body.replace(/(अनुच्छेद\s+\d+[क-घ]?|अनुसूची\s+\d+|\d+वाँ\s+संशोधन)/g, '<b>$1</b>');
    }
    if (forceBullet) {
      return `<div class="sol-bullet-row"><span class="sol-bullet-dot">•</span><span>${body}</span></div>`;
    }
    return `<div style="margin-bottom:4px;line-height:1.62;">${body}</div>`;
  };

  lines.forEach(line => {
    const hadBullet = /^[•\-\*▪▸◦]\s*/.test(line);
    let txt = line.replace(/^[•\-\*▪▸◦]\s*/, '').trim();
    if (!txt) return;

    if (capRegex.test(txt)) {
      flushBox();
      const isHi = /रिवीज़न|रिवीजन/.test(txt);
      const rest = txt.replace(capRegex, '').trim();
      activeBox = {
        cls: 'sol-sub-cap',
        lblCls: 'sol-lbl-cap',
        title: isHi ? '360° रिवीज़न कैप्सूल' : '360° Revision Capsule',
        type: 'standard',
        items: rest ? [renderInlineBullet(rest, hadBullet)] : []
      };
      return;
    }

    if (confRegex.test(txt)) {
      flushBox();
      const isHi = /कन्फ़्यूज़न|कन्फ्यूजन/.test(txt);
      const rest = txt.replace(confRegex, '').trim();
      activeBox = {
        cls: 'sol-sub-conf',
        lblCls: 'sol-lbl-conf',
        title: isHi ? 'कन्फ़्यूज़न किलर' : 'Confusion Killer',
        type: 'standard',
        items: rest ? [renderInlineBullet(rest, hadBullet)] : []
      };
      return;
    }

    if (trapZoneRegex.test(txt)) {
      flushBox();
      const isHi = /[\u0900-\u097F]/.test(txt);
      const rest = txt.replace(trapZoneRegex, '').trim();
      activeBox = {
        cls: 'sol-sub-trap',
        lblCls: 'sol-lbl-trap',
        title: isHi ? 'एग्ज़ामिनर ट्रैप ज़ोन' : "Examiner's Trap Zone",
        type: 'trap',
        items: rest ? [`<div class="sol-trap-item"><span class="sol-trap-subdot">◦</span><div>${rest}</div></div>`] : []
      };
      return;
    }

    if (legacyTrapRegex.test(txt)) {
      flushBox();
      const isHi = /परीक्षा|एग्जाम/.test(txt);
      const rest = txt.replace(legacyTrapRegex, '').trim();
      activeBox = {
        cls: 'sol-sub-legacy-trap',
        lblCls: 'sol-lbl-legacy-trap',
        title: isHi ? 'परीक्षा ट्रैप' : 'Exam Trap',
        type: 'standard',
        items: rest ? [renderInlineBullet(rest, false)] : []
      };
      return;
    }

    if (legacyTwistRegex.test(txt)) {
      flushBox();
      const isHi = /अगला|ट्विस्ट/.test(txt);
      const rest = txt.replace(legacyTwistRegex, '').trim();
      activeBox = {
        cls: 'sol-sub-legacy-twist',
        lblCls: 'sol-lbl-legacy-twist',
        title: isHi ? 'अगला संभावित सवाल' : 'Next Exam Twist',
        type: 'standard',
        items: rest ? [renderInlineBullet(rest, false)] : []
      };
      return;
    }

    if (activeBox) {
      if (activeBox.type === 'trap') {
        const plainCheck = txt.replace(/<\/?(?:b|strong)>/gi, '').trim();
        if (trapHeadRegex.test(plainCheck)) {
          const tagMatch = plainCheck.match(/\s*(\[[^\[\]]*(?:BPSC|SSC|RRB|CDS|NDA|UPSC|PCS|TRE|BSSC|NTPC|ALP|Group\s*D|NCERT|PYQ|vs)[^\[\]]*\])\s*$/i);
          let trapTitle = plainCheck;
          let trapTagHtml = '';
          if (tagMatch) {
            trapTitle = plainCheck.slice(0, tagMatch.index).trim();
            trapTagHtml = `<span class="sol-trap-tag">${tagMatch[1]}</span>`;
          }
          activeBox.items.push(
            `<div class="sol-trap-head"><span class="sol-trap-dot">◦</span><div><strong>${trapTitle}</strong>${trapTagHtml}</div></div>`
          );
          return;
        }
        if (examTagOnlyRegex.test(plainCheck)) {
          activeBox.items.push(`<div class="sol-trap-tag-row"><span class="sol-trap-tag">${plainCheck}</span></div>`);
          return;
        }
        let body = txt;
        if (!/^<(?:b|strong)>/i.test(body)) {
          body = body.replace(trapSubLabelRegex, '<b>$1</b>');
        }
        activeBox.items.push(
          `<div class="sol-trap-item"><span class="sol-trap-subdot">◦</span><div>${body}</div></div>`
        );
        return;
      }

      activeBox.items.push(renderInlineBullet(txt, hadBullet || activeBox.items.length > 0 || activeBox.cls === 'sol-sub-cap'));
      return;
    }

    out.push(renderInlineBullet(txt, hadBullet || lines.length > 1));
  });

  flushBox();
  return out.join('');
}

function getDualBlockHtml(v) {
  if (!v) return '';
  if (typeof v === 'string') return `<div class="sol-rich">${beautifySolutionText(v)}</div>`;
  if (appLang === 'both') {
    if (v.en && v.hi) {
      return `<div class="sol-rich">${beautifySolutionText(v.en)}</div><div class="sol-hi-sub sol-rich sol-hi-sep">${beautifySolutionText(v.hi)}</div>`;
    }
    return `<div class="sol-rich">${beautifySolutionText(v.en || v.hi || '')}</div>`;
  }
  return `<div class="sol-rich">${beautifySolutionText(v[appLang] || v.en || v.hi || '')}</div>`;
}

function getDualOptHtml(optsObj, idx) {
  if (!optsObj) return '';
  if (Array.isArray(optsObj)) return `<span>${cleanOptionDisplayText(optsObj[idx] || '')}</span>`;
  if (appLang === 'both' && optsObj.en && optsObj.hi) {
    return `<span><span class="opt-en">${cleanOptionDisplayText(optsObj.en[idx] || '')}</span><span class="opt-hi">${cleanOptionDisplayText(optsObj.hi[idx] || '')}</span></span>`;
  }
  const arr = optsObj[appLang] || optsObj.en || optsObj.hi || [];
  return `<span>${cleanOptionDisplayText(arr[idx] || '')}</span>`;
}

// --- CLEAN PRIMARY SOURCE LOGIC ---
function getPrimarySource(q) {
  if (q.source && typeof q.source === 'object') {
    return {
      exam: q.source.exam || q.exams?.[0] || q.subject || 'PYQ',
      stage: q.source.stage || q.stage || '',
      date: q.source.date || q.year || '',
      shift: q.source.shift || q.shift || ''
    };
  }
  let primaryExam = q.subject || 'PYQ';
  if (Array.isArray(q.exams) && q.exams.length) {
    const specific = q.exams.find(e => {
      const low = e.toLowerCase();
      return low.includes('aedo') || low.includes('tre') || low.includes('aso') || low.includes('bssc');
    });
    primaryExam = specific || q.exams[0];
  }
  return {
    exam: primaryExam,
    stage: q.stage || '',
    date: q.year || '',
    shift: q.shift || ''
  };
}

// --- STRICT EXAM CONFIG MATCHING (NO CROSS-EXAM LEAKAGE) ---
function findExamConfig(examKey) {
  const key = String(examKey || '').toLowerCase().trim();
  if (!key) return null;
  for (const b of (CFG.boards || [])) {
    for (const e of (b.exams || [])) {
      if (e.id.toLowerCase() === key || e.name.toLowerCase() === key) return e;
    }
  }
  for (const b of (CFG.boards || [])) {
    for (const e of (b.exams || [])) {
      if (key.includes('tre') && e.id.toLowerCase().includes('tre')) return e;
      if (key.includes('bssc') && e.id.toLowerCase() === 'bssc') return e;
      if (key.includes('bpsc') && !key.includes('tre') && e.id.toLowerCase() === 'bpsc') return e;
    }
  }
  return null;
}

function matchesExamConfig(q, examKey) {
  const key = String(examKey || '').toLowerCase().trim();
  if (!key) return false;

  const primaryExam = String(getPrimarySource(q).exam || '').toLowerCase().trim();
  const examObj = findExamConfig(examKey);

  if (examObj) {
    if (Array.isArray(examObj.excludeExams) && examObj.excludeExams.some(ex => primaryExam.includes(ex.toLowerCase()))) {
      return false;
    }
    if (Array.isArray(examObj.matchExams) && examObj.matchExams.length) {
      return examObj.matchExams.some(m => primaryExam.includes(m.toLowerCase()));
    }
    return primaryExam.includes(examObj.id.toLowerCase());
  }

  if (key === 'bpsc' && primaryExam.includes('tre')) return false;
  return primaryExam.includes(key);
}

function getSourceBadgeHtml(q) {
  const s = getPrimarySource(q);
  const shortLabel = [s.exam, q.year || s.date].filter(Boolean).join(' ');
  const safeId = escJs(q.id || '');
  return `<button type="button" class="src-pill" onclick="openSourceModal('${safeId}')"><span>${shortLabel || 'PYQ'}</span><span class="src-pill-ico">ⓘ</span></button>`;
}

function openSourceModal(qId) {
  const q = activeQs.find(x => x.id === qId) || FULL_Q_MAP.get(qId) || META_ITEMS.find(x => x.id === qId);
  if (!q) return;
  const s = getPrimarySource(q);

  let modal = document.getElementById('source-modal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'source-modal';
    modal.className = 'modal';
    modal.onclick = (e) => { if (e.target === modal) closeSourceModal(); };
    document.body.appendChild(modal);
  }

  modal.innerHTML = `
    <div class="modal-box">
      <h3 style="font-size:16px; margin-bottom:10px; color:var(--primary);">📄 Question Source Details</h3>
      <div class="src-row"><span>Primary Exam</span><strong>${s.exam}</strong></div>
      ${s.stage ? `<div class="src-row"><span>Stage / Phase</span><strong>${s.stage}</strong></div>` : ''}
      ${s.date ? `<div class="src-row"><span>Exam Date / Year</span><strong>${s.date}</strong></div>` : ''}
      ${s.shift ? `<div class="src-row"><span>Shift / Set</span><strong>${s.shift}</strong></div>` : ''}
      <div class="src-row"><span>Subject</span><strong>${q.subject || 'General'}${q.subSubject ? ` (${q.subSubject})` : ''}</strong></div>
      ${q.topic ? `<div class="src-row"><span>Topic</span><strong>${q.topic}</strong></div>` : ''}
      ${q.difficulty ? `<div class="src-row"><span>Difficulty</span><strong>${q.difficulty}</strong></div>` : ''}
      <div class="src-row"><span>Question ID</span><strong style="font-size:11px; color:var(--muted);">${q.id}</strong></div>
      <button class="btn btn-sec" style="width:100%; margin-top:14px;" onclick="closeSourceModal()">Close</button>
    </div>
  `;
  modal.classList.add('open');
}

function closeSourceModal() {
  const modal = document.getElementById('source-modal');
  if (modal) modal.classList.remove('open');
}

async function initApp() {
  ensureSolutionStyles();
  document.getElementById('app-version').textContent = CFG.version || 'v6.2 • Clean CBT & Modular Bank';
  document.getElementById('user-greeting').textContent = `Good Morning, ${userName}`;
  document.getElementById('total-bank-stat').textContent = 'Loading question index...';
  document.getElementById('ticker-content').innerHTML = (CFG.announcements || []).map(a =>
    `<span class="ticker-item"><span class="ticker-new">[${a.tag}]</span>${a.text}</span>`
  ).join('');

  updateStreak();
  updateLangButtons();

  await bootDataIndex();

  const shardLabel = (MANIFEST && Array.isArray(MANIFEST.shards)) ? ` • ${MANIFEST.shards.length} Modular Packs` : '';
  document.getElementById('total-bank-stat').textContent = `${META_ITEMS.length} Master Questions${shardLabel}`;
  document.getElementById('merger-cur-cnt').textContent = `${META_ITEMS.length} Questions`;

  populateDynamicFilterDropdowns();
  renderHomeDashboard();
  renderTaxonomy();
  updateStatsUI();
}

function populateDynamicFilterDropdowns() {
  const years = Array.from(new Set(META_ITEMS.map(q => q.year).filter(Boolean))).sort().reverse();
  const shifts = Array.from(new Set(META_ITEMS.map(q => q.shift).filter(Boolean))).sort();

  const yearSel = document.getElementById('flt-year');
  const shiftSel = document.getElementById('flt-shift');
  if (yearSel) {
    yearSel.innerHTML = `<option value="ALL">All Years</option>` + years.map(y => `<option value="${y}">${y}</option>`).join('');
  }
  if (shiftSel) {
    shiftSel.innerHTML = `<option value="ALL">All Shifts</option>` + shifts.map(s => `<option value="${s}">${s}</option>`).join('');
  }
}

function renderHomeDashboard() {
  document.getElementById('quick-saved-cnt').textContent = `${savedIds.length} saved`;
  const last = JSON.parse(localStorage.getItem('sh5_last') || 'null');
  document.getElementById('quick-resume-sub').textContent = last ? last.title : 'No recent quiz';

  document.getElementById('target-ico').textContent = activeTarget.icon || '🏛️';
  document.getElementById('target-name').textContent = activeTarget.exam;
  document.getElementById('target-sub').textContent = activeTarget.sub;
  const targetPool = resolveQuestions({ modeType: 'exam', exam: activeTarget.exam }, false);
  document.getElementById('target-q-cnt').textContent = `${targetPool.length} Qs`;

  const grid = document.getElementById('home-subject-grid');
  grid.innerHTML = (CFG.subjects || []).map(s => {
    const cnt = META_ITEMS.filter(q => (q.subject || '').toLowerCase() === s.id.toLowerCase()).length;
    return `
      <div class="sub-card" style="${cnt === 0 ? 'opacity:0.55;' : ''}" onclick="${cnt === 0 ? `alert('No questions uploaded in ${escJs(s.name)} yet (0 Questions).')` : `openConfigModal({ modeType: 'subject', subject: '${escJs(s.id)}', title: '${escJs(s.name)} — All Exams' })`}">
        <div class="sub-ico" style="background:${s.bg}; color:${s.color};">${s.icon}</div>
        <div>
          <h4>${s.name}</h4>
          <span>${cnt} Questions</span>
        </div>
      </div>
    `;
  }).join('');
}

// --- TOPIC-WISE PRACTICE HUB ---
function openTopicHub() {
  selectedTopicSubject = null;
  const inp = document.getElementById('topic-search');
  if (inp) inp.value = '';
  switchTab('topics');
  renderTopicHub();
}

function topicGoBack() {
  const inp = document.getElementById('topic-search');
  if (inp) inp.value = '';
  selectedTopicSubject = null;
  renderTopicHub();
}

function renderTopicHub() {
  const q = (document.getElementById('topic-search')?.value || '').toLowerCase().trim();
  const crumbs = document.getElementById('topic-crumbs');
  const h = document.getElementById('topic-heading');
  const sub = document.getElementById('topic-subheading');
  const box = document.getElementById('topic-list');

  if (!selectedTopicSubject) {
    crumbs.style.display = 'none';
    h.textContent = 'Topic-Wise Practice';
    sub.textContent = 'Select a subject to view its topics';

    const subs = (CFG.subjects || []).filter(s =>
      s.name.toLowerCase().includes(q) || s.id.toLowerCase().includes(q)
    );

    box.innerHTML = subs.map(s => {
      const sQs = META_ITEMS.filter(item => (item.subject || '').toLowerCase() === s.id.toLowerCase());
      const topicCount = new Set(sQs.map(item => (item.topic || 'General').trim()).filter(Boolean)).size;
      return `
        <div class="board-card" style="${sQs.length === 0 ? 'opacity:0.55;' : ''}" onclick="selectTopicSubject('${escJs(s.id)}', '${escJs(s.name)}')">
          <div class="board-left">
            <div class="board-ico" style="background:${s.bg}; color:${s.color};">${s.icon}</div>
            <div>
              <div class="board-name">${s.name}</div>
              <div class="board-sub">${sQs.length} Questions • ${topicCount} Topics</div>
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
    return;
  }

  crumbs.style.display = 'flex';
  document.getElementById('topic-crumb-label').textContent = `Topics › ${selectedTopicSubject.name}`;
  h.textContent = `${selectedTopicSubject.name} — Topics`;
  sub.textContent = 'Choose a topic to start practice';

  const subQs = META_ITEMS.filter(item => (item.subject || '').toLowerCase() === selectedTopicSubject.id.toLowerCase());
  const topicMap = new Map();
  subQs.forEach(item => {
    const tName = (item.topic || 'General').trim() || 'General';
    const cur = topicMap.get(tName) || { cnt: 0, subs: new Set() };
    cur.cnt++;
    if (item.subSubject) cur.subs.add(item.subSubject);
    topicMap.set(tName, cur);
  });

  const topics = Array.from(topicMap.entries())
    .filter(([tName, info]) =>
      tName.toLowerCase().includes(q) ||
      Array.from(info.subs).some(ss => ss.toLowerCase().includes(q))
    )
    .sort((a, b) => b[1].cnt - a[1].cnt);

  if (!topics.length) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No topics found for this filter.</p>';
    return;
  }

  box.innerHTML = topics.map(([tName, info]) => {
    const safeTitle = escJs(`${selectedTopicSubject.name}: ${tName}`);
    const safeTopic = escJs(tName);
    const subTag = info.subs.size ? `${selectedTopicSubject.name} › ${Array.from(info.subs).join(', ')}` : selectedTopicSubject.name;
    return `
      <div class="board-card" onclick="openConfigModal({ modeType: 'topic', subject: '${escJs(selectedTopicSubject.id)}', topic: '${safeTopic}', title: '${safeTitle}' })">
        <div class="board-left">
          <div class="board-ico">📌</div>
          <div>
            <div class="board-name">${tName}</div>
            <div class="board-sub">${subTag} • ${info.cnt} Questions</div>
          </div>
        </div>
        <span style="color:var(--primary); font-weight:700; font-size:13px;">Practice ›</span>
      </div>
    `;
  }).join('');
}

function selectTopicSubject(id, name) {
  selectedTopicSubject = { id, name };
  const inp = document.getElementById('topic-search');
  if (inp) inp.value = '';
  renderTopicHub();
}

// --- CUSTOMIZE QUIZ HUB ---
function openCustomizeHub() {
  const box = document.getElementById('customize-subject-list');
  box.innerHTML = (CFG.subjects || []).map(s => {
    const cnt = META_ITEMS.filter(q => (q.subject || '').toLowerCase() === s.id.toLowerCase()).length;
    return `
      <div class="board-card" style="${cnt === 0 ? 'opacity:0.55;' : ''}" onclick="${cnt === 0 ? `alert('No questions uploaded in ${escJs(s.name)} yet (0 Questions).')` : `openConfigModal({ modeType: 'subject', subject: '${escJs(s.id)}', title: 'Custom ${escJs(s.name)} Quiz' })`}">
        <div class="board-left">
          <div class="board-ico" style="background:${s.bg}; color:${s.color};">${s.icon}</div>
          <div>
            <div class="board-name">${s.name}</div>
            <div class="board-sub">${cnt} Questions available • Filter by level, year & shift</div>
          </div>
        </div>
        <span style="color:${cnt ? 'var(--primary)' : 'var(--muted)'}; font-weight:700; font-size:13px;">${cnt ? 'Customize ›' : '0 Qs'}</span>
      </div>
    `;
  }).join('');
  switchTab('customize');
}

// --- STRICT QUESTION RESOLVER ---
function resolveQuestions(filter, applyModalFilters = true) {
  let pool = [...META_ITEMS];

  if (filter && filter.modeType === 'subject') {
    pool = pool.filter(q => (q.subject || '').toLowerCase() === (filter.subject || '').toLowerCase());
  } else if (filter && filter.modeType === 'topic') {
    pool = pool.filter(q =>
      (q.subject || '').toLowerCase() === (filter.subject || '').toLowerCase() &&
      ((q.topic || 'General').trim().toLowerCase() === (filter.topic || '').trim().toLowerCase())
    );
  } else if (filter && filter.modeType === 'exam') {
    let examPool = pool.filter(q => matchesExamConfig(q, filter.exam));
    if (filter.stage && filter.stage !== 'ALL') {
      examPool = examPool.filter(q => (q.stage || '').toLowerCase() === filter.stage.toLowerCase());
    }
    if (filter.subject && filter.subject !== 'ALL') {
      examPool = examPool.filter(q => (q.subject || '').toLowerCase() === filter.subject.toLowerCase());
    }
    pool = examPool;
  }

  if (applyModalFilters) {
    const diff = (document.getElementById('flt-diff')?.value || 'ALL');
    const year = (document.getElementById('flt-year')?.value || 'ALL');
    const shift = (document.getElementById('flt-shift')?.value || 'ALL');

    if (diff !== 'ALL') {
      pool = pool.filter(q => (q.difficulty || '').toLowerCase() === diff.toLowerCase());
    }
    if (year !== 'ALL') {
      pool = pool.filter(q => String(q.year || '') === String(year));
    }
    if (shift !== 'ALL') {
      pool = pool.filter(q => (q.shift || '').toLowerCase() === shift.toLowerCase());
    }
  }

  return pool;
}

// Dynamic Multi-Level Taxonomy
function openExamExplorer() {
  taxLevel = 1; selBoard = null; selExam = null; selStage = null;
  document.getElementById('exam-search').value = '';
  switchTab('exams');
  renderTaxonomy();
}

function taxGoBack() {
  document.getElementById('exam-search').value = '';
  if (taxLevel === 4) {
    const hasStages = selExam && Array.isArray(selExam.stages) && selExam.stages.length > 0;
    if (hasStages) {
      taxLevel = 3;
      selStage = null;
    } else {
      taxLevel = 2;
      selExam = null;
      selStage = null;
    }
  } else if (taxLevel === 3) {
    taxLevel = 2;
    selExam = null;
    selStage = null;
  } else if (taxLevel === 2) {
    taxLevel = 1;
    selBoard = null;
  }
  renderTaxonomy();
}

function renderTaxonomy() {
  const q = document.getElementById('exam-search').value.toLowerCase().trim();
  const crumbs = document.getElementById('tax-crumbs');
  const h = document.getElementById('tax-heading');
  const sub = document.getElementById('tax-subheading');
  const box = document.getElementById('tax-list');

  if (taxLevel === 1) {
    crumbs.style.display = 'none';
    h.textContent = 'Choose Exam Board';
    sub.textContent = 'Select commission / exam board';
    box.innerHTML = (CFG.boards || []).filter(b => b.name.toLowerCase().includes(q) || b.sub.toLowerCase().includes(q)).map(b => {
      const boardTotal = (b.exams || []).reduce((acc, e) => acc + resolveQuestions({ modeType: 'exam', exam: e.id }, false).length, 0);
      const countTxt = b.comingSoon ? '' : ` • ${boardTotal} Qs`;
      return `
        <div class="board-card ${b.comingSoon ? 'disabled' : ''}" onclick="${b.comingSoon ? "alert('Coming Soon!')" : `pickBoard('${escJs(b.id)}')`}">
          <div class="board-left">
            <div class="board-ico">${b.icon}</div>
            <div>
              <div class="board-name">${b.name} ${b.badge ? `<span class="badge badge-${b.badgeType}">${b.badge}</span>` : ''}</div>
              <div class="board-sub">${b.sub}${countTxt}</div>
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
  } else if (taxLevel === 2 && selBoard) {
    crumbs.style.display = 'flex';
    document.getElementById('crumb-label').textContent = `Boards › ${selBoard.name}`;
    h.textContent = selBoard.name;
    sub.textContent = 'Select target exam / commission';
    box.innerHTML = selBoard.exams.filter(e => e.name.toLowerCase().includes(q) || e.sub.toLowerCase().includes(q)).map(e => {
      const exCnt = resolveQuestions({ modeType: 'exam', exam: e.id }, false).length;
      const stageInfo = (e.stages && e.stages.length) ? ` • ${e.stages.join(', ')}` : '';
      return `
        <div class="board-card" style="${exCnt === 0 ? 'opacity:0.65;' : ''}" onclick="pickExam('${escJs(e.id)}')">
          <div class="board-left">
            <div class="board-ico">${e.icon}</div>
            <div>
              <div class="board-name">${e.name}</div>
              <div class="board-sub">${e.sub}${stageInfo} • <strong>${exCnt} Questions</strong></div>
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
  } else if (taxLevel === 3 && selExam) {
    crumbs.style.display = 'flex';
    document.getElementById('crumb-label').textContent = `${selBoard.name} › ${selExam.name}`;
    h.textContent = `${selExam.name} — Select Stage`;
    sub.textContent = 'Choose Tier / Stage';
    const stages = (selExam.stages && selExam.stages.length) ? selExam.stages : [];
    box.innerHTML = stages.map(st => {
      const stCnt = resolveQuestions({ modeType: 'exam', exam: selExam.id, stage: st }, false).length;
      return `
        <div class="board-card" style="${stCnt === 0 ? 'opacity:0.6;' : ''}" onclick="pickStage('${escJs(st)}')">
          <div class="board-left">
            <div class="board-ico">🎯</div>
            <div>
              <div class="board-name">${selExam.name} — ${st}</div>
              <div class="board-sub">${stCnt} Questions available</div>
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
  } else if (taxLevel === 4 && selExam) {
    crumbs.style.display = 'flex';
    document.getElementById('crumb-label').textContent = selStage ? `${selExam.name} › ${selStage}` : `${selBoard.name} › ${selExam.name}`;
    h.textContent = selStage ? `${selExam.name} (${selStage})` : selExam.name;
    sub.textContent = 'Choose Subject or Full Mix';

    const examTotal = resolveQuestions({ modeType: 'exam', exam: selExam.id, stage: selStage || '' }, false).length;
    const emptyNotice = examTotal === 0
      ? `<div style="padding:12px 14px; margin-bottom:12px; border-radius:10px; background:rgba(245,158,11,0.12); border:1px solid rgba(245,158,11,0.3); font-size:13px; color:var(--text);">
           📭 <strong>${selExam.name}</strong> में अभी कोई प्रश्न अपलोड नहीं है (<strong>0 Questions</strong>)। जब आप इस सेक्शन के प्रश्न अपलोड करेंगे, तो वे अपने-आप यहाँ दिखने लगेंगे।
         </div>`
      : '';

    const items = [{ id: 'ALL', name: 'All Subjects Combined', icon: '⚡' }, ...(CFG.subjects || [])];
    const cardsHtml = items.filter(s => s.name.toLowerCase().includes(q)).map(s => {
      const cnt = resolveQuestions({ modeType: 'exam', exam: selExam.id, stage: selStage || '', subject: s.id }, false).length;
      const titleTxt = selStage ? `${selExam.name} ${selStage} — ${s.name}` : `${selExam.name} — ${s.name}`;
      const clickAction = cnt === 0
        ? `alert('इस सेक्शन में अभी कोई प्रश्न अपलोड नहीं है (0 Questions)।')`
        : `openConfigModal({ modeType: 'exam', exam: '${escJs(selExam.id)}', stage: '${escJs(selStage || '')}', subject: '${escJs(s.id)}', title: '${escJs(titleTxt)}' })`;
      return `
        <div class="board-card" style="${cnt === 0 ? 'opacity:0.5;' : ''}" onclick="${clickAction}">
          <div class="board-left">
            <div class="board-ico">${s.icon}</div>
            <div>
              <div class="board-name">${s.name}</div>
              <div class="board-sub">${cnt} Questions • ${selStage ? `${selExam.name} (${selStage})` : selExam.name}</div>
            </div>
          </div>
          <span style="color:${cnt ? 'var(--primary)' : 'var(--muted)'}; font-weight:700; font-size:13px;">${cnt ? 'Start ›' : '0 Qs'}</span>
        </div>
      `;
    }).join('');

    box.innerHTML = emptyNotice + cardsHtml;
  }
}

function pickBoard(id) {
  selBoard = (CFG.boards || []).find(b => b.id === id);
  taxLevel = 2;
  renderTaxonomy();
}

function pickExam(id) {
  selExam = selBoard.exams.find(e => e.id === id);
  const hasStages = Array.isArray(selExam.stages) && selExam.stages.length > 0;
  activeTarget = {
    exam: selExam.id,
    sub: hasStages ? `${selExam.sub} • ${selExam.stages.join(' & ')}` : selExam.sub,
    icon: selExam.icon
  };
  localStorage.setItem('sh5_target', JSON.stringify(activeTarget));
  if (hasStages) {
    selStage = null;
    taxLevel = 3;
  } else {
    selStage = null;
    taxLevel = 4;
  }
  renderTaxonomy();
}

function pickStage(st) {
  selStage = st;
  taxLevel = 4;
  renderTaxonomy();
}

async function quickStartTarget() {
  const targetPool = resolveQuestions({ modeType: 'exam', exam: activeTarget.exam }, false);
  if (!targetPool.length) {
    return alert(`${activeTarget.exam} में अभी कोई प्रश्न अपलोड नहीं है (0 Questions)। कृपया Exams में जाकर कोई दूसरा सेक्शन चुनें।`);
  }
  cfgCount = 10;
  currentFilter = { modeType: 'exam', exam: activeTarget.exam, title: `${activeTarget.exam} Quick 10` };
  document.getElementById('flt-diff').value = 'ALL';
  document.getElementById('flt-year').value = 'ALL';
  document.getElementById('flt-shift').value = 'ALL';
  await startQuiz('practice');
}

function resumeLastActivity() {
  const last = JSON.parse(localStorage.getItem('sh5_last') || 'null');
  if (!last) return alert('No previous quiz found. Start any subject or exam first!');
  openConfigModal(last.filter);
}

// Config & Multi-Filter Logic
function openConfigModal(filterObj) {
  currentFilter = filterObj;
  document.getElementById('flt-diff').value = 'ALL';
  document.getElementById('flt-year').value = 'ALL';
  document.getElementById('flt-shift').value = 'ALL';
  document.getElementById('modal-title').textContent = filterObj.title;
  refreshModalMatchCount();
  document.getElementById('config-modal').classList.add('open');
}

function refreshModalMatchCount() {
  const pool = resolveQuestions(currentFilter, true);
  const badge = document.getElementById('modal-avail');
  badge.textContent = `Matching Questions: ${pool.length} Qs`;
  badge.style.color = pool.length ? 'var(--green)' : 'var(--red)';
}

function closeModal() { document.getElementById('config-modal').classList.remove('open'); }

function selectCfgCount(val, btn) {
  cfgCount = val;
  document.querySelectorAll('#cfg-count-group .cfg-pill').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
}

function selectScheme(pos, neg, btn, isManual) {
  document.querySelectorAll('#cfg-scheme-group .cfg-pill').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
  const mBox = document.getElementById('manual-scheme-box');
  if (isManual) { mBox.classList.add('show'); updateManualScheme(); }
  else { mBox.classList.remove('show'); cfgPos = pos; cfgNeg = neg; }
}

function updateManualScheme() {
  const p = parseFloat(document.getElementById('inp-pos').value);
  const n = parseFloat(document.getElementById('inp-neg').value);
  cfgPos = (!isNaN(p) && p > 0) ? p : 1;
  cfgNeg = (!isNaN(n) && n >= 0) ? n : 0;
}

async function startQuiz(mode) {
  if (isStartingQuiz) return;
  const metaPool = resolveQuestions(currentFilter, true).sort(() => Math.random() - 0.5);
  if (!metaPool.length) {
    return alert('इस सेक्शन या फ़िल्टर के लिए कोई प्रश्न उपलब्ध नहीं है (0 Questions)।');
  }

  isStartingQuiz = true;
  const availBadge = document.getElementById('modal-avail');
  const prevBadgeTxt = availBadge ? availBadge.textContent : '';

  try {
    if (document.getElementById('manual-scheme-box').classList.contains('show')) updateManualScheme();
    const chosenMeta = cfgCount === 'all' ? metaPool : metaPool.slice(0, Math.min(cfgCount, metaPool.length));

    const neededShards = chosenMeta.map(m => m.shard).filter(Boolean);
    if (neededShards.length) {
      if (availBadge) availBadge.textContent = '⏳ Loading selected subject pack...';
      await ensureShardsLoaded(neededShards);
    }

    const resolvedFull = chosenMeta.map(m => FULL_Q_MAP.get(m.id) || m).filter(q => q && q.q && q.options);
    if (!resolvedFull.length) {
      throw new Error('Could not load question pack. Check your internet connection and retry.');
    }

    closeModal();
    quizMode = mode;
    localStorage.setItem('sh5_last', JSON.stringify({ title: currentFilter.title, filter: currentFilter }));

    activeQs = resolvedFull;
    curIdx = 0;
    answers = new Array(activeQs.length).fill(null);
    visited = new Array(activeQs.length).fill(false);
    markedReview = new Array(activeQs.length).fill(false);
    visited[0] = true;

    document.getElementById('quiz-title').textContent = currentFilter.title;
    switchTab('quiz');

    const timerEl = document.getElementById('q-timer');
    timerEl.classList.remove('danger');
    if (mode === 'exam') {
      totalTimeSec = activeQs.length * 45;
      timerSec = totalTimeSec;
      updateTimerText();
      timerId = setInterval(() => {
        timerSec--;
        updateTimerText();
        if (timerSec <= 30) timerEl.classList.add('danger');
        if (timerSec <= 0) finishQuiz();
      }, 1000);
    } else {
      totalTimeSec = 0; timerSec = 0;
      timerEl.textContent = 'Practice';
      timerId = setInterval(() => { timerSec++; }, 1000);
    }
    renderQ();
  } catch (err) {
    if (availBadge) availBadge.textContent = prevBadgeTxt;
    alert(err.message || 'Could not load questions.');
  } finally {
    isStartingQuiz = false;
  }
}

function updateTimerText() {
  const m = String(Math.floor(timerSec / 60)).padStart(2, '0');
  const s = String(timerSec % 60).padStart(2, '0');
  document.getElementById('q-timer').textContent = `⏱ ${m}:${s}`;
}

function renderQ() {
  visited[curIdx] = true;
  const q = activeQs[curIdx];
  document.getElementById('q-progress').textContent = `Q ${curIdx + 1} / ${activeQs.length}`;
  const tagEl = document.getElementById('q-exam-tag');
  tagEl.className = '';
  tagEl.innerHTML = getSourceBadgeHtml(q);
  document.getElementById('q-text').innerHTML = getDualQuestionHtml(q.q, q.options);
  document.getElementById('bookmark-btn').textContent = savedIds.includes(q.id) ? '★ Saved' : '☆ Save';

  document.getElementById('q-palette').innerHTML = activeQs.map((_, i) => {
    let cls = 'p-dot';
    if (markedReview[i]) cls += ' rev';
    else if (answers[i] !== null) cls += ' ans';
    else if (visited[i]) cls += ' visited';
    if (i === curIdx) cls += ' cur';
    return `<button class="${cls}" onclick="curIdx=${i};renderQ()">${i + 1}</button>`;
  }).join('');

  const picked = answers[curIdx];
  const baseOpts = getOpts(q.options);
  document.getElementById('q-options').innerHTML = baseOpts.map((_, i) => {
    let cls = 'opt';
    if (picked !== null) {
      if (quizMode === 'practice') {
        if (i === q.correct) cls += ' ok';
        else if (i === picked) cls += ' bad';
      } else if (i === picked) cls += ' sel';
    }
    return `<button class="${cls}" onclick="pickOpt(${i})"><span class="opt-badge">${getOptTag(i)}</span>${getDualOptHtml(q.options, i)}</button>`;
  }).join('');

  const expBox = document.getElementById('q-exp');
  if (quizMode === 'practice' && picked !== null) {
    expBox.style.display = 'block';
    expBox.innerHTML = buildRichSolutionBlocks(q, picked, false);
  } else {
    expBox.style.display = 'none';
  }
}

function pickOpt(i) {
  if (quizMode === 'practice' && answers[curIdx] !== null) return;
  const q = activeQs[curIdx];
  if (answers[curIdx] === null) {
    stats.attempted++;
    const isRight = (i === q.correct);
    if (isRight) stats.correct++;
    localStorage.setItem('sh5_stats', JSON.stringify(stats));

    const sk = (q.subject || 'General').toLowerCase();
    if (!subStats[sk]) subStats[sk] = { attempted: 0, correct: 0 };
    subStats[sk].attempted++;
    if (isRight) subStats[sk].correct++;
    localStorage.setItem('sh5_sub_stats', JSON.stringify(subStats));
  }
  answers[curIdx] = i;
  markedReview[curIdx] = false;
  renderQ();
}

function clearResponse() { answers[curIdx] = null; markedReview[curIdx] = false; renderQ(); }
function markReviewNext() { markedReview[curIdx] = true; if (curIdx < activeQs.length - 1) curIdx++; renderQ(); }
function navQ(dir) { const n = curIdx + dir; if (n >= 0 && n < activeQs.length) { curIdx = n; renderQ(); } }

function finishQuiz() {
  clearInterval(timerId);
  let ok = 0, bad = 0, skip = 0;
  lastResultData = activeQs.map((q, i) => {
    const picked = answers[i];
    let status = 'skip';
    if (picked === null) skip++;
    else if (picked === q.correct) { ok++; status = 'correct'; }
    else { bad++; status = 'wrong'; }
    return { q, picked, status };
  });

  activePos = quizMode === 'exam' ? cfgPos : 1;
  activeNeg = quizMode === 'exam' ? cfgNeg : 0;
  const maxScore = (activeQs.length * activePos).toFixed(0);
  const score = (ok * activePos - bad * activeNeg).toFixed(2);
  const attempted = ok + bad;
  const acc = attempted ? Math.round((ok / attempted) * 100) : 0;

  testHistory.unshift({
    title: currentFilter.title,
    score: `${score}/${maxScore}`,
    acc: `${acc}%`,
    date: new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })
  });
  localStorage.setItem('sh5_history', JSON.stringify(testHistory.slice(0, 15)));

  lastShareText = `🏆 *StudyHub Pro Scorecard*\n👤 ${userName}\n📘 ${currentFilter.title}\n🎯 Score: *${score}/${maxScore}* (${acc}% Accuracy)\n🔗 ${window.location.href}`;

  document.getElementById('res-test-name').textContent = currentFilter.title;
  document.getElementById('res-score').textContent = `${score} / ${maxScore}`;
  document.getElementById('res-sub-info').textContent = `Accuracy: ${acc}% • Scheme: +${activePos} / -${activeNeg}`;
  document.getElementById('r-ok').textContent = ok;
  document.getElementById('r-bad').textContent = bad;
  document.getElementById('r-skip').textContent = skip;
  document.getElementById('r-acc').textContent = `${acc}%`;

  renderSolutions('all');
  switchTab('result');
}

function buildRichSolutionBlocks(q, picked, showYourAns = true) {
  const enOpts = Array.isArray(q.options) ? q.options : (q.options?.en || []);
  const hiOpts = Array.isArray(q.options) ? [] : (q.options?.hi || []);
  const rightEn = enOpts[q.correct] ? `${getOptTag(q.correct)}) ${cleanOptionDisplayText(enOpts[q.correct])}` : '';
  const rightHi = hiOpts[q.correct] ? `${getOptTag(q.correct)}) ${cleanOptionDisplayText(hiOpts[q.correct])}` : '';

  let ansHtml = `<div class="sol-ans-box">`;
  if (showYourAns) {
    const curOpts = getOpts(q.options);
    const yourTxt = picked !== null ? `${getOptTag(picked)}) ${cleanOptionDisplayText(curOpts[picked] || '')}` : 'Skipped';
    ansHtml += `<div style="margin-bottom:4px; color:var(--muted);">Your Answer: <strong style="color:var(--text);">${yourTxt}</strong></div>`;
  }
  if (appLang === 'both' && rightEn && rightHi) {
    ansHtml += `<div><strong style="color:var(--primary);">Correct Answer:</strong> ${rightEn}</div><div style="margin-top:2px; color:var(--green);"><strong>सही उत्तर:</strong> ${rightHi}</div>`;
  } else {
    const curOpts = getOpts(q.options);
    ansHtml += `<div><strong style="color:var(--green);">Correct Answer:</strong> ${getOptTag(q.correct)}) ${cleanOptionDisplayText(curOpts[q.correct] || '')}</div>`;
  }
  ansHtml += `</div>`;

  const hasContent = (val) => {
    if (!val) return false;
    if (typeof val === 'string') return val.trim().length > 0;
    return Boolean((val.en && val.en.trim()) || (val.hi && val.hi.trim()));
  };

  const whyOk = q.whyCorrect || q.explanation;
  let html = ansHtml + `
    <div class="sol-sec sol-why-ok">
      <span class="sol-sec-title">✓ Why This Is Correct</span>
      ${getDualBlockHtml(whyOk || 'N/A')}
    </div>
  `;

  if (hasContent(q.whyWrong)) {
    html += `
      <div class="sol-sec sol-why-bad">
        <span class="sol-sec-title">✕ Why Other Options Are Incorrect</span>
        ${getDualBlockHtml(q.whyWrong)}
      </div>
    `;
  }

  if (hasContent(q.keyTakeaway)) {
    html += `
      <div class="sol-sec sol-takeaway">
        <span class="sol-sec-title">📌 Key Takeaway</span>
        ${getDualBlockHtml(q.keyTakeaway)}
      </div>
    `;
  }

  if (hasContent(q.didYouKnow)) {
    html += `
      <div class="sol-sec sol-dyk">
        <span class="sol-sec-title">💡 Did You Know?</span>
        ${getDualBlockHtml(q.didYouKnow)}
      </div>
    `;
  }

  return html;
}

function renderSolutions(filter) {
  currentSolFilter = filter;
  const list = filter === 'all' ? lastResultData : lastResultData.filter(x => x.status === filter);
  const box = document.getElementById('solutions-list');
  if (!list.length) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No questions here.</p>';
    return;
  }

  box.innerHTML = list.map((item, idx) => {
    const c = item.status === 'correct' ? 'var(--green)' : (item.status === 'wrong' ? 'var(--red)' : 'var(--muted)');
    return `
      <div class="sol-card">
        <div style="display:flex; justify-content:space-between; align-items:center; font-size:11px; font-weight:700; margin-bottom:8px;">
          <div><span>Q${idx + 1}</span>${getSourceBadgeHtml(item.q)}</div>
          <span style="color:${c}; text-transform:uppercase;">${item.status}</span>
        </div>
        <div class="sol-q-text" style="font-size:14px; font-weight:600; margin-bottom:10px;">${getDualQuestionHtml(item.q.q, item.q.options)}</div>
        ${buildRichSolutionBlocks(item.q, item.picked, true)}
      </div>
    `;
  }).join('');
}

function filterSolutions(t, btn) {
  document.querySelectorAll('#view-result .f-chip').forEach(c => c.classList.remove('active'));
  btn.classList.add('active');
  renderSolutions(t);
}

function shareScorecard() {
  if (navigator.share) navigator.share({ title: 'StudyHub Pro', text: lastShareText }).catch(() => {});
  else navigator.clipboard.writeText(lastShareText).then(() => alert('Scorecard copied to clipboard!'));
}

// --- SMART ADMIN DATA MERGER (COMPATIBLE WITH SHARDED BANK) ---
async function processAndDownloadMerge() {
  const raw = document.getElementById('merger-input').value.trim();
  const statusBox = document.getElementById('merger-status');
  statusBox.className = 'merge-status';

  if (!raw) {
    statusBox.className = 'merge-status err';
    statusBox.textContent = 'Please paste the new questions code first (or type CLEAN to remove old shallow duplicates).';
    return;
  }

  statusBox.className = 'merge-status ok';
  statusBox.textContent = '⏳ Loading all subject packs for merge...';
  await loadAllShardsForAdmin();
  const allLoaded = META_ITEMS.map(m => FULL_Q_MAP.get(m.id)).filter(Boolean);

  if (raw.toUpperCase() === 'CLEAN') {
    const beforeCount = allLoaded.length;
    const isDeep = (q) => Boolean(q && (q.whyCorrect || q.whyWrong || q.keyTakeaway));

    let cleaned = allLoaded.filter(q => {
      const idStr = String(q.id || '');
      if (idStr.startsWith('bpsc_aedo_2026_') && !isDeep(q)) return false;
      return true;
    });

    const seenMap = new Map();
    const finalMerged = [];
    cleaned.forEach(q => {
      const key = (typeof q.q === 'string' ? q.q : (q.q?.en || q.q?.hi || '')).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase();
      if (!key) { finalMerged.push(q); return; }
      if (!seenMap.has(key)) {
        seenMap.set(key, finalMerged.length);
        finalMerged.push(q);
      } else {
        const existingIdx = seenMap.get(key);
        if (isDeep(q) && !isDeep(finalMerged[existingIdx])) finalMerged[existingIdx] = q;
      }
    });

    const removedCount = beforeCount - finalMerged.length;
    const deepCount = finalMerged.filter(isDeep).length;
    const fileOutput = `window.MASTER_QUESTIONS = ${JSON.stringify(finalMerged, null, 2)};\n`;
    const blob = new Blob([fileOutput], { type: 'application/javascript' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'questions.js';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);

    statusBox.className = 'merge-status ok';
    statusBox.innerHTML = `✅ <strong>Auto-Clean Done!</strong> Removed <strong>${removedCount}</strong> old duplicates. Deep Safe: <strong>${deepCount}</strong> | Total: <strong>${finalMerged.length} Questions</strong>.`;
    return;
  }

  try {
    let cleaned = raw.replace(/^[\s\S]*?window\.MASTER_QUESTIONS\s*=\s*/, '').replace(/;\s*$/, '').trim();
    const parsedNew = (new Function('return (' + cleaned + ')'))();

    if (!Array.isArray(parsedNew) || !parsedNew.length) {
      throw new Error('Input must be a valid non-empty array of question objects.');
    }

    const existingIds = new Set(allLoaded.map(q => q.id));
    let addedCount = 0;
    let updatedCount = 0;
    const merged = [...allLoaded];

    parsedNew.forEach((item, idx) => {
      if (!item || !item.q || !item.options) return;
      if (item.id && existingIds.has(item.id)) {
        const oldIndex = merged.findIndex(x => x.id === item.id);
        if (oldIndex !== -1) merged[oldIndex] = { ...merged[oldIndex], ...item };
        updatedCount++;
        return;
      }
      const qId = item.id || `q_${Date.now()}_${idx}`;
      existingIds.add(qId);
      merged.push({ ...item, id: qId });
      addedCount++;
    });

    if (!addedCount && !updatedCount) throw new Error('No valid questions found to merge.');

    const fileOutput = `window.MASTER_QUESTIONS = ${JSON.stringify(merged, null, 2)};\n`;
    const blob = new Blob([fileOutput], { type: 'application/javascript' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'questions.js';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);

    statusBox.className = 'merge-status ok';
    statusBox.innerHTML = `✅ <strong>Success!</strong> Updated: <strong>${updatedCount}</strong> | New Added: <strong>${addedCount}</strong><br>New Total: <strong>${merged.length} Questions</strong>. Upload to GitHub <code>data/questions.js</code> and run Auto-Pipeline to auto-shard.`;
  } catch (err) {
    statusBox.className = 'merge-status err';
    statusBox.textContent = `❌ Format Error: ${err.message}. Make sure you copied the full code block without missing brackets.`;
  }
}

// Language, Bookmarks, Report, Analytics, Backup & Calculator
function updateLangButtons() {
  const lbl = appLang === 'both' ? '🌐 EN + हिंदी' : (appLang === 'en' ? '🌐 Only EN' : '🌐 केवल हिंदी');
  ['quiz-lang-btn', 'res-lang-btn', 'saved-lang-btn'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = lbl;
  });
  const dl = document.getElementById('drawer-lang');
  if (dl) dl.textContent = appLang === 'both' ? 'BOTH' : appLang.toUpperCase();
}

function toggleLang() {
  appLang = appLang === 'both' ? 'en' : (appLang === 'en' ? 'hi' : 'both');
  localStorage.setItem('sh5_lang', appLang);
  updateLangButtons();
  if (document.getElementById('view-quiz').classList.contains('active')) renderQ();
  if (document.getElementById('view-result').classList.contains('active')) renderSolutions(currentSolFilter);
  if (document.getElementById('view-saved').classList.contains('active')) renderSaved();
}

function toggleBookmark() {
  const id = activeQs[curIdx].id;
  savedIds = savedIds.includes(id) ? savedIds.filter(x => x !== id) : [...savedIds, id];
  localStorage.setItem('sh5_saved', JSON.stringify(savedIds));
  renderQ();
  renderHomeDashboard();
}

async function renderSaved() {
  const box = document.getElementById('saved-list');
  const savedMeta = META_ITEMS.filter(q => savedIds.includes(q.id));
  if (!savedMeta.length) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No saved questions yet.</p>';
    return;
  }

  const neededShards = savedMeta.map(m => m.shard).filter(Boolean);
  if (neededShards.some(s => !LOADED_SHARDS.has(s))) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">⏳ Loading saved questions...</p>';
    try {
      await ensureShardsLoaded(neededShards);
    } catch (_) {
      box.innerHTML = '<p style="color:var(--red); font-size:13px;">Could not load saved questions. Please retry.</p>';
      return;
    }
  }

  const items = savedMeta.map(m => FULL_Q_MAP.get(m.id)).filter(Boolean);
  if (!items.length) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No saved questions found.</p>';
    return;
  }
  box.innerHTML = items.map(q => `<div class="sol-card"><div style="font-size:14px; font-weight:600; margin-bottom:6px;">${getDualQuestionHtml(q.q, q.options)}</div><div style="font-size:12px; color:var(--green);">Answer: ${cleanOptionDisplayText(getOpts(q.options)[q.correct] || '')}</div></div>`).join('');
}

function openReportModal() {
  const q = activeQs[curIdx];
  document.getElementById('rep-q-preview').innerHTML = `<strong>ID: ${q.id}</strong><br>${formatQuestionText(getTxt(q.q), getOpts(q.options))}`;
  document.getElementById('report-modal').classList.add('open');
}
function closeReportModal() { document.getElementById('report-modal').classList.remove('open'); }
function selectRepType(t, btn) { selectedReportIssue = t; document.querySelectorAll('#rep-type-group .cfg-pill').forEach(p => p.classList.remove('active')); btn.classList.add('active'); }
function submitReport(m) {
  const q = activeQs[curIdx];
  const note = document.getElementById('rep-custom-note').value.trim();
  const msg = `🚩 StudyHub Report\nID: ${q.id}\nIssue: ${selectedReportIssue}\nQ: ${getPlainTxt(q.q)}${note ? `\nNote: ${note}` : ''}`;
  closeReportModal();
  if (m === 'whatsapp') window.open(`https://api.whatsapp.com/send?text=${encodeURIComponent(msg)}`, '_blank');
  else navigator.clipboard.writeText(msg).then(() => alert('Report copied!'));
}

function updateStatsUI() {
  document.getElementById('stat-att').textContent = stats.attempted;
  const acc = stats.attempted ? Math.round((stats.correct / stats.attempted) * 100) : 0;
  document.getElementById('stat-acc').textContent = `${acc}%`;
  document.getElementById('drawer-saved').textContent = savedIds.length;

  let weakSub = null, lowAcc = 101;
  const keys = Array.from(new Set(['history', 'polity', 'science', ...Object.keys(subStats)]));
  document.getElementById('subject-bars').innerHTML = keys.map(k => {
    const d = subStats[k] || { attempted: 0, correct: 0 };
    const sa = d.attempted ? Math.round((d.correct / d.attempted) * 100) : 0;
    const col = !d.attempted ? 'var(--muted)' : (sa >= 70 ? 'var(--green)' : (sa >= 45 ? 'var(--amber)' : 'var(--red)'));
    if (d.attempted > 0 && sa < lowAcc) { lowAcc = sa; weakSub = k; }
    return `<div class="sub-bar-card"><div class="sub-bar-top"><span>${k}</span><span style="color:${col};">${d.correct}/${d.attempted} (${sa}%)</span></div><div class="prog-track"><div class="prog-fill" style="width:${sa}%; background:${col};"></div></div></div>`;
  }).join('');

  const fc = document.getElementById('focus-card');
  if (weakSub) {
    fc.classList.add('show');
    document.getElementById('focus-sub-name').textContent = `${weakSub} (${lowAcc}% Accuracy)`;
    document.getElementById('focus-practice-btn').onclick = () => openConfigModal({ modeType: 'subject', subject: weakSub, title: `${weakSub.toUpperCase()} Revision` });
  } else fc.classList.remove('show');

  document.getElementById('history-list').innerHTML = testHistory.length ? testHistory.map(h =>
    `<div class="hist-item"><div><strong style="font-size:13.5px; display:block;">${h.title}</strong><span style="font-size:11px; color:var(--muted);">${h.date} • Acc: ${h.acc}</span></div><strong style="color:var(--primary);">${h.score}</strong></div>`
  ).join('') : '<p style="color:var(--muted); font-size:13px;">No tests completed yet.</p>';
}

function selectCalcScheme(pos, neg, btn, isM) {
  document.querySelectorAll('#calc-scheme-group .cfg-pill').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('calc-manual-box').classList.toggle('show', isM);
  if (!isM) { calcPos = pos; calcNeg = neg; }
}
function loadAnswerKeyFile(e) {
  const f = e.target.files[0]; if (!f) return;
  const r = new FileReader();
  r.onload = (ev) => { document.getElementById('calc-html-input').value = ev.target.result; calculateAnswerKey(); };
  r.readAsText(f);
}
function loadDemoResponseHtml() {
  document.getElementById('calc-html-input').value = `<div class="question-pnl"><td class="rightAns">2. 1764</td><table class="menu-tbl"><td>Chosen Option :</td><td>2</td></table></div><div class="question-pnl"><td class="rightAns">3. Ampere</td><table class="menu-tbl"><td>Chosen Option :</td><td>1</td></table></div>`;
  calculateAnswerKey();
}
function calculateAnswerKey() {
  if (document.getElementById('calc-manual-box').classList.contains('show')) {
    calcPos = parseFloat(document.getElementById('calc-pos').value) || 1;
    calcNeg = parseFloat(document.getElementById('calc-neg').value) || 0;
  }
  const html = document.getElementById('calc-html-input').value.trim();
  if (!html) return alert('Upload or paste response HTML first.');
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const pnls = doc.querySelectorAll('.question-pnl');
  let right = 0, wrong = 0, skip = 0;
  pnls.forEach(p => {
    const rc = p.querySelector('.rightAns');
    const rOpt = rc ? (rc.textContent.trim().match(/^([1-4])/) || [])[1] : null;
    let cOpt = '--';
    const tds = p.querySelectorAll('td');
    for (let i = 0; i < tds.length - 1; i++) {
      if (tds[i].textContent.toLowerCase().includes('chosen option')) { cOpt = tds[i + 1].textContent.trim(); break; }
    }
    if (rOpt) { if (cOpt === '--') skip++; else if (cOpt === rOpt) right++; else wrong++; }
  });
  const total = right + wrong + skip;
  if (!total) return alert('Could not detect response table. Try Demo.');
  const score = (right * calcPos - wrong * calcNeg).toFixed(2);
  document.getElementById('calc-res-card').classList.add('show');
  document.getElementById('calc-raw-score').textContent = `${score} / ${(total * calcPos).toFixed(0)}`;
  document.getElementById('calc-sub-summary').textContent = `Total: ${total} • Attempted: ${right + wrong}`;
  document.getElementById('c-right').textContent = right;
  document.getElementById('c-wrong').textContent = wrong;
  document.getElementById('c-skip').textContent = skip;
  document.getElementById('c-neg-marks').textContent = `-${(wrong * calcNeg).toFixed(2)}`;
}

function switchTab(tab) {
  clearInterval(timerId);
  document.body.classList.toggle('in-test', tab === 'quiz' || tab === 'result');
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  document.getElementById(`view-${tab}`).classList.add('active');
  const nb = document.getElementById(`nav-${tab}`);
  if (nb) nb.classList.add('active');
  if (tab === 'saved') renderSaved();
  if (tab === 'analytics') updateStatsUI();
  if (tab === 'home') renderHomeDashboard();
  window.scrollTo(0, 0);
}
function toggleTheme() { const l = document.body.classList.toggle('light'); document.getElementById('theme-btn').textContent = l ? '🌙' : '☀️'; }
function toggleDrawer(o) { document.getElementById('drawer').classList.toggle('open', o); document.getElementById('overlay').style.display = o ? 'block' : 'none'; }
function editUserName() { const n = prompt('Enter your name:', userName); if (n && n.trim()) { userName = n.trim(); localStorage.setItem('sh5_user', userName); initApp(); } }
function exitQuiz() { if (confirm('Exit current test?')) switchTab('home'); }
function updateStreak() {
  const t = new Date().toDateString(), l = localStorage.getItem('sh5_visit');
  let s = parseInt(localStorage.getItem('sh5_streak') || '1', 10);
  if (l && l !== t) s = (l === new Date(Date.now() - 86400000).toDateString()) ? s + 1 : 1;
  localStorage.setItem('sh5_visit', t); localStorage.setItem('sh5_streak', s);
  document.getElementById('top-streak').textContent = `🔥 ${s}d`;
}
function exportProgress() {
  const blob = new Blob([JSON.stringify({ app: 'StudyHub5', userName, savedIds, stats, subStats, testHistory }, null, 2)], { type: 'application/json' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'StudyHub_Backup.json'; a.click();
}
function importProgress(e) {
  const f = e.target.files[0]; if (!f) return;
  const r = new FileReader();
  r.onload = (ev) => {
    try {
      const d = JSON.parse(ev.target.result);
      if (d.app !== 'StudyHub5') throw new Error();
      userName = d.userName || userName; savedIds = d.savedIds || []; stats = d.stats || stats; subStats = d.subStats || {}; testHistory = d.testHistory || [];
      localStorage.setItem('sh5_user', userName); localStorage.setItem('sh5_saved', JSON.stringify(savedIds));
      localStorage.setItem('sh5_stats', JSON.stringify(stats)); localStorage.setItem('sh5_sub_stats', JSON.stringify(subStats));
      localStorage.setItem('sh5_history', JSON.stringify(testHistory));
      initApp(); alert('Backup restored!');
    } catch { alert('Invalid backup file.'); }
  };
  r.readAsText(f);
}
function resetStats() { if (confirm('Reset all local progress?')) { localStorage.clear(); location.reload(); } }

initApp();
