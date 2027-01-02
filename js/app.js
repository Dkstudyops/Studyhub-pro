const CFG = window.APP_CONFIG || {};

// --- MODULAR SHARD & MANIFEST ENGINE (v7.0 Premium UX) ---
let MANIFEST = window.DATA_MANIFEST || null;
const LOADED_SHARDS = new Set();
const FULL_Q_MAP = new Map();
let META_ITEMS = [];
let isStartingQuiz = false;

const PART_SIZE = 25;
const LIVE_UI_KEY = 'sh7_ui_state';
const LIVE_QUIZ_KEY = 'sh7_active_quiz';
const Q_STATUS_KEY = 'sh7_q_status';
const PART_PROG_KEY = 'sh7_part_progress';

let appLang = localStorage.getItem('sh5_lang') || 'both';
let userName = localStorage.getItem('sh5_user') || 'Aspirant';
let savedIds = JSON.parse(localStorage.getItem('sh5_saved') || '[]');
let stats = JSON.parse(localStorage.getItem('sh5_stats') || '{"attempted":0,"correct":0}');
let subStats = JSON.parse(localStorage.getItem('sh5_sub_stats') || '{}');
let testHistory = JSON.parse(localStorage.getItem('sh5_history') || '[]');
let qStatusMap = JSON.parse(localStorage.getItem(Q_STATUS_KEY) || '{}');
let partProgress = JSON.parse(localStorage.getItem(PART_PROG_KEY) || '{}');
let activeTarget = JSON.parse(localStorage.getItem('sh5_target') || '{"exam":"BPSC","sub":"Combined, ASO, AEDO & Commission Exams","icon":"🏛️"}');

// --- NAVIGATION STACK & SCREEN STATE (1-STEP BACK + REFRESH PERSISTENCE) ---
let currentTab = 'home';
let navStack = [];
let isRestoringNav = false;

let taxLevel = 1, selBoard = null, selExam = null, selStage = null;
let topicState = {
  view: 'subjects',   // 'subjects' | 'chapters' | 'parts'
  subjectId: null,
  subjectName: '',
  subChip: 'ALL',
  examChip: 'ALL',
  chapter: null
};
let savedSubTab = 'saved'; // 'saved' | 'mistakes'

let currentFilter = { modeType: 'all', title: 'Daily Mixed Booster' };
let quizMode = 'practice', cfgCount = 'all', cfgPos = 1, cfgNeg = 0.33;
let activePos = 1, activeNeg = 0.33, lastShareText = '';
let calcPos = 2, calcNeg = 0.5;
let activeQs = [], curIdx = 0, answers = [], visited = [], markedReview = [];
let activePartKey = null;
let totalTimeSec = 0, timerSec = 0, timerId = null, lastResultData = [], currentSolFilter = 'all';
let selectedReportIssue = 'Wrong Answer Key';

const OPT_TAGS = ['A', 'B', 'C', 'D', 'E'];
const getOptTag = (i) => OPT_TAGS[i] || String.fromCharCode(65 + i);
const escJs = (s) => String(s || '').replace(/\\/g, '\\\\').replace(/'/g, "\\'");
const escHtml = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

const getTxt = (v) => !v ? '' : (typeof v === 'string' ? v : (v[appLang] || v.en || v.hi || ''));
const getPlainTxt = (v) => cleanOptionDisplayText(getTxt(v).replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>/g, '').trim());
const getOpts = (v) => !v ? [] : (Array.isArray(v) ? v : (v[appLang] || v.en || v.hi || []));

// --- SPOILER STRIPPER ---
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

// --- LIVE SESSION & NAVIGATION STATE SNAPSHOTS ---
function getCurrentSnapshot() {
  return {
    tab: currentTab,
    tax: {
      level: taxLevel,
      boardId: selBoard ? selBoard.id : null,
      examId: selExam ? selExam.id : null,
      stage: selStage || null
    },
    topic: { ...topicState },
    savedSubTab
  };
}

function snapshotsEqual(a, b) {
  if (!a || !b) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

function saveUiState() {
  try {
    const payload = {
      current: getCurrentSnapshot(),
      navStack: navStack.slice(-25),
      ts: Date.now()
    };
    localStorage.setItem(LIVE_UI_KEY, JSON.stringify(payload));
  } catch (_) {}
}

function saveActiveQuizState(inQuizFlag = null) {
  try {
    if (!activeQs.length) return;
    const inQuiz = inQuizFlag !== null ? inQuizFlag : (currentTab === 'quiz');
    const payload = {
      activeIds: activeQs.map(q => q.id),
      shards: Array.from(new Set(activeQs.map(q => {
        const meta = META_ITEMS.find(m => m.id === q.id);
        return (meta && meta.shard) || '';
      }).filter(Boolean))),
      curIdx,
      answers,
      visited,
      markedReview,
      quizMode,
      currentFilter,
      cfgPos,
      cfgNeg,
      totalTimeSec,
      timerSec,
      partKey: activePartKey,
      inQuiz,
      ts: Date.now()
    };
    localStorage.setItem(LIVE_QUIZ_KEY, JSON.stringify(payload));

    if (activePartKey) {
      const attemptedCnt = answers.filter(a => a !== null).length;
      if (attemptedCnt > 0) {
        const existing = partProgress[activePartKey];
        if (!existing || existing.status !== 'done') {
          partProgress[activePartKey] = {
            status: 'in_progress',
            attempted: attemptedCnt,
            total: activeQs.length,
            updatedAt: Date.now()
          };
          localStorage.setItem(PART_PROG_KEY, JSON.stringify(partProgress));
        }
      }
    }
  } catch (_) {}
}

function clearActiveQuizFlag() {
  try {
    const saved = JSON.parse(localStorage.getItem(LIVE_QUIZ_KEY) || 'null');
    if (saved) {
      saved.inQuiz = false;
      localStorage.setItem(LIVE_QUIZ_KEY, JSON.stringify(saved));
    }
  } catch (_) {}
}

function applySnapshot(snap) {
  if (!snap) return;
  clearInterval(timerId);

  const tx = snap.tax || {};
  taxLevel = tx.level || 1;
  selBoard = tx.boardId ? ((CFG.boards || []).find(b => b.id === tx.boardId) || null) : null;
  selExam = (selBoard && tx.examId) ? ((selBoard.exams || []).find(e => e.id === tx.examId) || null) : null;
  selStage = tx.stage || null;

  topicState = {
    view: (snap.topic && snap.topic.view) || 'subjects',
    subjectId: (snap.topic && snap.topic.subjectId) || null,
    subjectName: (snap.topic && snap.topic.subjectName) || '',
    subChip: (snap.topic && snap.topic.subChip) || 'ALL',
    examChip: (snap.topic && snap.topic.examChip) || 'ALL',
    chapter: (snap.topic && snap.topic.chapter) || null
  };

  savedSubTab = snap.savedSubTab || 'saved';
  const tab = snap.tab || 'home';
  currentTab = tab;

  document.body.classList.toggle('in-test', tab === 'quiz' || tab === 'result');
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

  const viewEl = document.getElementById(`view-${tab}`);
  if (viewEl) viewEl.classList.add('active');
  const navEl = document.getElementById(`nav-${tab}`);
  if (navEl) navEl.classList.add('active');

  if (tab === 'home') renderHomeDashboard();
  else if (tab === 'exams') renderTaxonomy();
  else if (tab === 'topics') renderTopicHub();
  else if (tab === 'customize') renderCustomizeList();
  else if (tab === 'saved') renderSaved();
  else if (tab === 'analytics') updateStatsUI();

  window.scrollTo(0, 0);
  saveUiState();
}

function pushCurrentToStack() {
  if (isRestoringNav) return;
  const snap = getCurrentSnapshot();
  if (snap.tab === 'quiz' || snap.tab === 'result') return;
  if (!navStack.length || !snapshotsEqual(navStack[navStack.length - 1], snap)) {
    navStack.push(snap);
    if (navStack.length > 30) navStack.shift();
  }
  try {
    window.history.pushState({ shNav: true, depth: navStack.length }, '');
  } catch (_) {}
}

function navigateTo(tab, opts = {}) {
  if (opts.resetStack) {
    navStack = [];
    if (currentTab === 'quiz') clearActiveQuizFlag();
  } else if (!opts.skipPush && currentTab !== tab) {
    pushCurrentToStack();
  }
  clearInterval(timerId);
  currentTab = tab;

  document.body.classList.toggle('in-test', tab === 'quiz' || tab === 'result');
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  const viewEl = document.getElementById(`view-${tab}`);
  if (viewEl) viewEl.classList.add('active');
  const nb = document.getElementById(`nav-${tab}`);
  if (nb) nb.classList.add('active');

  if (tab === 'saved') renderSaved();
  if (tab === 'analytics') updateStatsUI();
  if (tab === 'home') renderHomeDashboard();
  if (tab === 'topics') renderTopicHub();
  if (tab === 'exams') renderTaxonomy();
  if (tab === 'customize') renderCustomizeList();

  window.scrollTo(0, 0);
  saveUiState();
}

function switchTab(tab) {
  navigateTo(tab);
}

function goBackOneStep(fromPopState = false) {
  if (currentTab === 'quiz') {
    exitQuiz(fromPopState);
    return;
  }

  if (currentTab === 'topics' && !navStack.length) {
    if (topicState.view === 'parts') {
      topicState.view = 'chapters';
      topicState.chapter = null;
      renderTopicHub();
      saveUiState();
      return;
    }
    if (topicState.view === 'chapters') {
      topicState.view = 'subjects';
      topicState.subjectId = null;
      topicState.subjectName = '';
      renderTopicHub();
      saveUiState();
      return;
    }
  }

  if (navStack.length > 0) {
    const prev = navStack.pop();
    isRestoringNav = true;
    applySnapshot(prev);
    isRestoringNav = false;
    return;
  }

  if (currentTab !== 'home') {
    navigateTo('home', { resetStack: true });
  }
}

window.addEventListener('popstate', () => {
  if (document.getElementById('config-modal')?.classList.contains('open')) {
    closeModal();
    return;
  }
  if (document.getElementById('report-modal')?.classList.contains('open')) {
    closeReportModal();
    return;
  }
  const srcMod = document.getElementById('source-modal');
  if (srcMod && srcMod.classList.contains('open')) {
    closeSourceModal();
    return;
  }
  if (currentTab !== 'home') {
    goBackOneStep(true);
  }
});

// Auto-save live state right before refresh / Desktop Mode switch!
window.addEventListener('pagehide', () => {
  saveUiState();
  if (currentTab === 'quiz' && activeQs.length) saveActiveQuizState(true);
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') {
    saveUiState();
    if (currentTab === 'quiz' && activeQs.length) saveActiveQuizState(true);
  }
});

// --- CLEAN QUESTION FORMATTER ---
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
      /\s*(?:;\s*|\|\s*|\s+)(?=(?:Options?\s+\(?[A-E]\)?(?:\s*\([^)]+\))?\s*:|विकल्प\s*\(?[A-Eक-ङa-e]\)?(?:\s*\([^)]+\))?\s*:|Statement\s+\d|कथन\s+\d|Note:|नोट:|Exception:|अपवाद:|Formula:|सूत्र:|⚡|⚠️|🎯))/gi,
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
        /^((?:Options?\s+\(?[A-E](?:\s*(?:&|and)\s*\(?[A-E]\)?)?\)?(?:\s*\([^)]+\))?|विकल्प\s*\(?[A-Eक-ङa-e](?:\s*(?:एवं|व|&)\s*\(?[A-Eक-ङa-e]\)?)?\)?(?:\s*\([^)]+\))?|Statement\s+\d+|कथन\s+\d+|Concept|अवधारणा|Mechanism\s*\/\s*Key\s*Facts|प्रक्रिया\s*\/\s*मुख्य\s*तथ्य|Definition|परिभाषा|Revision|रिवीज़न|Formula|सूत्र|Note|नोट|Exception|अपवाद|Memory\s*Hook|मेमोरी\s*हुक|Bonus\s*PYQ|बोनस\s*PYQ|Latest\s*Official\s*Update(?:\s*\([^)]+\))?|ताज़ा\s*आधिकारिक\s*आँकड़ा(?:\s*\([^)]+\))?)\s*:)/i,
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

// --- PRIMARY SOURCE & STRICT EXAM MATCHING ---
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
  if (!key || key === 'all') return true;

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

function getAllConfiguredExams() {
  const list = [];
  (CFG.boards || []).forEach(b => {
    (b.exams || []).forEach(e => list.push(e));
  });
  return list;
}

function getMistakeIds() {
  return Object.keys(qStatusMap).filter(id => qStatusMap[id] === 'wrong');
}

function getSourceBadgeHtml(q) {
  const s = getPrimarySource(q);
  const shortLabel = [s.exam, q.year || s.date].filter(Boolean).join(' ');
  const safeId = escJs(q.id || '');
  return `<button type="button" class="src-pill" onclick="openSourceModal('${safeId}')"><span>${escHtml(shortLabel || 'PYQ')}</span><span class="src-pill-ico">ⓘ</span></button>`;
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
      <div class="src-row"><span>Primary Exam</span><strong>${escHtml(s.exam)}</strong></div>
      ${s.stage ? `<div class="src-row"><span>Stage / Phase</span><strong>${escHtml(s.stage)}</strong></div>` : ''}
      ${s.date ? `<div class="src-row"><span>Exam Date / Year</span><strong>${escHtml(s.date)}</strong></div>` : ''}
      ${s.shift ? `<div class="src-row"><span>Shift / Set</span><strong>${escHtml(s.shift)}</strong></div>` : ''}
      <div class="src-row"><span>Subject</span><strong>${escHtml(q.subject || 'General')}${q.subSubject ? ` (${escHtml(q.subSubject)})` : ''}</strong></div>
      ${q.topic ? `<div class="src-row"><span>Chapter / Topic</span><strong>${escHtml(q.topic)}</strong></div>` : ''}
      ${q.difficulty ? `<div class="src-row"><span>Difficulty</span><strong>${escHtml(q.difficulty)}</strong></div>` : ''}
      <div class="src-row"><span>Question ID</span><strong style="font-size:11px; color:var(--muted);">${escHtml(q.id)}</strong></div>
      <button class="btn btn-sec" style="width:100%; margin-top:14px;" onclick="closeSourceModal()">Close</button>
    </div>
  `;
  modal.classList.add('open');
}

function closeSourceModal() {
  const modal = document.getElementById('source-modal');
  if (modal) modal.classList.remove('open');
}

// --- CHRONOLOGICAL SYLLABUS ORDER HELPER ---
function getSyllabusOrderForSubject(subjectId) {
  const syl = (MANIFEST && MANIFEST.syllabus) || null;
  if (!syl) return { subOrder: [], topicOrder: new Map() };

  const matchKey = Object.keys(syl).find(k => k.toLowerCase() === String(subjectId || '').toLowerCase());
  if (!matchKey) return { subOrder: [], topicOrder: new Map() };

  const entry = syl[matchKey];
  const subOrder = [];
  const topicOrder = new Map();
  let rank = 1;

  if (Array.isArray(entry)) {
    entry.forEach(t => topicOrder.set(t.toLowerCase(), rank++));
  } else if (entry && typeof entry === 'object') {
    Object.entries(entry).forEach(([subName, topics]) => {
      subOrder.push(subName);
      if (Array.isArray(topics)) {
        topics.forEach(t => topicOrder.set(t.toLowerCase(), rank++));
      }
    });
  }
  return { subOrder, topicOrder };
}

// --- APP BOOTSTRAP & SESSION AUTO-RESTORE ---
async function initApp() {
  ensureSolutionStyles();

  // Restore saved Dark / Light theme immediately
  const savedTheme = localStorage.getItem('sh5_theme') || 'dark';
  if (savedTheme === 'light') {
    document.body.classList.add('light');
    const tb = document.getElementById('theme-btn');
    if (tb) tb.textContent = '🌙';
  }

  document.getElementById('app-version').textContent = 'v7.0 • Premium CBT Pro';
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

  // Auto-restore exact screen or active quiz after Refresh / Desktop Mode toggle!
  await tryRestoreLiveSession();
}

async function tryRestoreLiveSession() {
  let savedUi = null;
  let savedQuiz = null;
  try {
    savedUi = JSON.parse(localStorage.getItem(LIVE_UI_KEY) || 'null');
    savedQuiz = JSON.parse(localStorage.getItem(LIVE_QUIZ_KEY) || 'null');
  } catch (_) {}

  if (savedUi && Array.isArray(savedUi.navStack)) {
    navStack = savedUi.navStack;
  }

  // Case 1: User refreshed or toggled Desktop Mode right in the middle of a Quiz/Practice!
  if (savedUi?.current?.tab === 'quiz' && savedQuiz && savedQuiz.inQuiz && Array.isArray(savedQuiz.activeIds) && savedQuiz.activeIds.length) {
    const restored = await restoreQuizFromSavedObject(savedQuiz, savedUi.current);
    if (restored) return;
  }

  // Case 2: User was browsing Chapters, Parts, Exams, Saved, Analytics, Calc, etc.
  if (savedUi && savedUi.current && savedUi.current.tab && savedUi.current.tab !== 'home' && savedUi.current.tab !== 'quiz' && savedUi.current.tab !== 'result') {
    isRestoringNav = true;
    applySnapshot(savedUi.current);
    isRestoringNav = false;
  }
}

async function restoreQuizFromSavedObject(savedQuiz, uiSnap = null) {
  try {
    const neededShards = new Set(savedQuiz.shards || []);
    const metaById = new Map(META_ITEMS.map(m => [m.id, m]));
    savedQuiz.activeIds.forEach(id => {
      const m = metaById.get(id);
      if (m && m.shard) neededShards.add(m.shard);
    });
    if (neededShards.size) {
      await ensureShardsLoaded(Array.from(neededShards));
    }

    const rebuilt = savedQuiz.activeIds.map(id => FULL_Q_MAP.get(id)).filter(q => q && q.q && q.options);
    if (!rebuilt.length) return false;

    if (uiSnap) {
      const tx = uiSnap.tax || {};
      taxLevel = tx.level || 1;
      selBoard = tx.boardId ? ((CFG.boards || []).find(b => b.id === tx.boardId) || null) : null;
      selExam = (selBoard && tx.examId) ? ((selBoard.exams || []).find(e => e.id === tx.examId) || null) : null;
      selStage = tx.stage || null;
      if (uiSnap.topic) topicState = { ...topicState, ...uiSnap.topic };
      savedSubTab = uiSnap.savedSubTab || 'saved';
    }

    activeQs = rebuilt;
    curIdx = Math.min(Math.max(0, savedQuiz.curIdx || 0), activeQs.length - 1);
    answers = Array.isArray(savedQuiz.answers) && savedQuiz.answers.length === activeQs.length
      ? savedQuiz.answers : new Array(activeQs.length).fill(null);
    visited = Array.isArray(savedQuiz.visited) && savedQuiz.visited.length === activeQs.length
      ? savedQuiz.visited : new Array(activeQs.length).fill(false);
    markedReview = Array.isArray(savedQuiz.markedReview) && savedQuiz.markedReview.length === activeQs.length
      ? savedQuiz.markedReview : new Array(activeQs.length).fill(false);

    quizMode = savedQuiz.quizMode || 'practice';
    currentFilter = savedQuiz.currentFilter || { modeType: 'all', title: 'Resumed Session' };
    cfgPos = savedQuiz.cfgPos || 1;
    cfgNeg = savedQuiz.cfgNeg ?? 0.33;
    totalTimeSec = savedQuiz.totalTimeSec || 0;
    timerSec = savedQuiz.timerSec || 0;
    activePartKey = savedQuiz.partKey || null;

    document.getElementById('quiz-title').textContent = currentFilter.title || 'Resumed Quiz';
    navigateTo('quiz', { skipPush: true });
    startQuizTimer(true);
    renderQ();
    saveActiveQuizState(true);
    return true;
  } catch (_) {
    return false;
  }
}

function populateDynamicFilterDropdowns() {
  const years = Array.from(new Set(META_ITEMS.map(q => q.year).filter(Boolean))).sort().reverse();
  const shifts = Array.from(new Set(META_ITEMS.map(q => q.shift).filter(Boolean))).sort();

  const examSel = document.getElementById('flt-exam');
  if (examSel) {
    const activeExams = getAllConfiguredExams().filter(e =>
      META_ITEMS.some(q => matchesExamConfig(q, e.id))
    );
    examSel.innerHTML = `<option value="ALL">All Exams</option>` + activeExams.map(e => {
      const cnt = META_ITEMS.filter(q => matchesExamConfig(q, e.id)).length;
      return `<option value="${escHtml(e.id)}">${escHtml(e.name)} (${cnt})</option>`;
    }).join('');
  }

  const yearSel = document.getElementById('flt-year');
  if (yearSel) {
    yearSel.innerHTML = `<option value="ALL">All Years</option>` + years.map(y => `<option value="${escHtml(y)}">${escHtml(y)}</option>`).join('');
  }

  const shiftSel = document.getElementById('flt-shift');
  const shiftWrap = document.getElementById('flt-shift-wrap');
  if (shiftSel) {
    shiftSel.innerHTML = `<option value="ALL">All Shifts</option>` + shifts.map(s => `<option value="${escHtml(s)}">${escHtml(s)}</option>`).join('');
    if (shiftWrap) shiftWrap.style.display = shifts.length > 0 ? 'block' : 'none';
  }
}

function renderHomeDashboard() {
  const mistakeCount = getMistakeIds().length;
  document.getElementById('quick-saved-cnt').textContent = `${savedIds.length} saved`;
  document.getElementById('quick-mistakes-cnt').textContent = `${mistakeCount} wrong`;
  const dm = document.getElementById('drawer-mistakes');
  if (dm) dm.textContent = mistakeCount;
  const ds = document.getElementById('drawer-saved');
  if (ds) ds.textContent = savedIds.length;

  let resumeLabel = 'No recent quiz';
  try {
    const liveQ = JSON.parse(localStorage.getItem(LIVE_QUIZ_KEY) || 'null');
    if (liveQ && Array.isArray(liveQ.activeIds) && liveQ.activeIds.length) {
      resumeLabel = `Q${(liveQ.curIdx || 0) + 1}/${liveQ.activeIds.length} • ${liveQ.currentFilter?.title || 'Quiz'}`;
    } else {
      const last = JSON.parse(localStorage.getItem('sh5_last') || 'null');
      if (last && last.title) resumeLabel = last.title;
    }
  } catch (_) {}
  document.getElementById('quick-resume-sub').textContent = resumeLabel;

  document.getElementById('target-ico').textContent = activeTarget.icon || '🏛️';
  document.getElementById('target-name').textContent = activeTarget.exam;
  document.getElementById('target-sub').textContent = activeTarget.sub;
  const targetPool = resolveQuestions({ modeType: 'exam', exam: activeTarget.exam }, false);
  document.getElementById('target-q-cnt').textContent = `${targetPool.length} Qs`;

  const grid = document.getElementById('home-subject-grid');
  grid.innerHTML = (CFG.subjects || []).map(s => {
    const subItems = META_ITEMS.filter(q => (q.subject || '').toLowerCase() === s.id.toLowerCase());
    const cnt = subItems.length;
    const solvedCnt = subItems.filter(q => qStatusMap[q.id]).length;
    const pct = cnt ? Math.round((solvedCnt / cnt) * 100) : 0;
    return `
      <div class="sub-card" style="${cnt === 0 ? 'opacity:0.55;' : ''}" onclick="${cnt === 0 ? `alert('No questions uploaded in ${escJs(s.name)} yet (0 Questions).')` : `openSubjectChapters('${escJs(s.id)}', '${escJs(s.name)}')`}">
        <div class="sub-ico" style="background:${s.bg}; color:${s.color};">${s.icon}</div>
        <div style="flex:1; min-width:0;">
          <h4>${escHtml(s.name)}</h4>
          <span>${cnt} Qs${solvedCnt ? ` • ${pct}% done` : ''}</span>
          ${cnt > 0 ? `<div class="mini-prog-track"><div class="mini-prog-fill" style="width:${pct}%;"></div></div>` : ''}
        </div>
      </div>
    `;
  }).join('');
}

// --- MOCKMATRIX-STYLE CHAPTER-WISE & 25-QUESTION PART SETS HUB ---
function openTopicHub() {
  pushCurrentToStack();
  topicState = {
    view: 'subjects',
    subjectId: null,
    subjectName: '',
    subChip: 'ALL',
    examChip: 'ALL',
    chapter: null
  };
  const inp = document.getElementById('topic-search');
  if (inp) inp.value = '';
  navigateTo('topics', { skipPush: true });
}

function openSubjectChapters(subjectId, subjectName) {
  pushCurrentToStack();
  topicState = {
    view: 'chapters',
    subjectId,
    subjectName,
    subChip: 'ALL',
    examChip: 'ALL',
    chapter: null
  };
  const inp = document.getElementById('topic-search');
  if (inp) inp.value = '';
  navigateTo('topics', { skipPush: true });
}

function selectTopicSubject(id, name) {
  pushCurrentToStack();
  topicState.view = 'chapters';
  topicState.subjectId = id;
  topicState.subjectName = name;
  topicState.subChip = 'ALL';
  topicState.examChip = 'ALL';
  topicState.chapter = null;
  const inp = document.getElementById('topic-search');
  if (inp) inp.value = '';
  renderTopicHub();
  saveUiState();
}

function setTopicSubChip(subVal) {
  topicState.subChip = subVal;
  renderTopicHub();
  saveUiState();
}

function setTopicExamChip(examVal) {
  topicState.examChip = examVal;
  renderTopicHub();
  saveUiState();
}

function openChapterParts(chapterName) {
  pushCurrentToStack();
  topicState.view = 'parts';
  topicState.chapter = chapterName;
  const inp = document.getElementById('topic-search');
  if (inp) inp.value = '';
  renderTopicHub();
  saveUiState();
}

function renderTopicHub() {
  const qSearch = (document.getElementById('topic-search')?.value || '').toLowerCase().trim();
  const crumbLbl = document.getElementById('topic-crumb-label');
  const h = document.getElementById('topic-heading');
  const sub = document.getElementById('topic-subheading');
  const subChipsBox = document.getElementById('topic-sub-chips');
  const examChipsBox = document.getElementById('topic-exam-chips');
  const partsHeader = document.getElementById('topic-parts-header');
  const box = document.getElementById('topic-list');

  // LEVEL 1: SUBJECTS
  if (topicState.view === 'subjects' || !topicState.subjectId) {
    crumbLbl.textContent = 'Chapter-Wise Practice';
    h.textContent = 'Chapter-Wise Practice';
    sub.textContent = 'Select a subject to drill chapters & 25-Q Part sets';
    subChipsBox.style.display = 'none';
    examChipsBox.style.display = 'none';
    partsHeader.style.display = 'none';

    const subs = (CFG.subjects || []).filter(s =>
      s.name.toLowerCase().includes(qSearch) || s.id.toLowerCase().includes(qSearch)
    );

    box.innerHTML = subs.map(s => {
      const sQs = META_ITEMS.filter(item => (item.subject || '').toLowerCase() === s.id.toLowerCase());
      const topicCount = new Set(sQs.map(item => (item.topic || 'General').trim()).filter(Boolean)).size;
      const solved = sQs.filter(item => qStatusMap[item.id]).length;
      const pct = sQs.length ? Math.round((solved / sQs.length) * 100) : 0;
      return `
        <div class="board-card" style="${sQs.length === 0 ? 'opacity:0.55;' : ''}" onclick="${sQs.length === 0 ? `alert('No questions in ${escJs(s.name)} yet.')` : `selectTopicSubject('${escJs(s.id)}', '${escJs(s.name)}')`}">
          <div class="board-left">
            <div class="board-ico" style="background:${s.bg}; color:${s.color};">${s.icon}</div>
            <div style="flex:1; min-width:0;">
              <div class="board-name">${escHtml(s.name)}</div>
              <div class="board-sub">${sQs.length} Qs • ${topicCount} Chapters${solved ? ` • ${pct}% Done` : ''}</div>
              ${sQs.length ? `<div class="mini-prog-track"><div class="mini-prog-fill" style="width:${pct}%;"></div></div>` : ''}
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
    return;
  }

  const allSubQs = META_ITEMS.filter(item => (item.subject || '').toLowerCase() === topicState.subjectId.toLowerCase());
  const { subOrder, topicOrder } = getSyllabusOrderForSubject(topicState.subjectId);

  const activeExams = getAllConfiguredExams().filter(e =>
    allSubQs.some(item => matchesExamConfig(item, e.id))
  );
  if (topicState.examChip !== 'ALL' && !activeExams.some(e => e.id === topicState.examChip)) {
    topicState.examChip = 'ALL';
  }
  const examFilteredQs = topicState.examChip === 'ALL'
    ? allSubQs
    : allSubQs.filter(item => matchesExamConfig(item, topicState.examChip));

  // LEVEL 2: CHAPTERS (CHRONOLOGICAL + HORIZONTAL CHIPS)
  if (topicState.view === 'chapters' || !topicState.chapter) {
    crumbLbl.textContent = `Subjects › ${topicState.subjectName}`;
    h.textContent = `${topicState.subjectName} — Chapters`;
    sub.textContent = `${examFilteredQs.length} Questions • Tap any chapter for 25-Q Part sets`;
    partsHeader.style.display = 'none';

    const presentSubs = Array.from(new Set(examFilteredQs.map(x => (x.subSubject || '').trim()).filter(Boolean)));
    if (presentSubs.length > 1) {
      presentSubs.sort((a, b) => {
        const ia = subOrder.findIndex(s => s.toLowerCase() === a.toLowerCase());
        const ib = subOrder.findIndex(s => s.toLowerCase() === b.toLowerCase());
        return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
      });
      if (topicState.subChip !== 'ALL' && !presentSubs.includes(topicState.subChip)) {
        topicState.subChip = 'ALL';
      }
      subChipsBox.style.display = 'flex';
      subChipsBox.innerHTML = [
        `<button class="h-chip ${topicState.subChip === 'ALL' ? 'active' : ''}" onclick="setTopicSubChip('ALL')">All (${examFilteredQs.length})</button>`,
        ...presentSubs.map(ss => {
          const c = examFilteredQs.filter(x => (x.subSubject || '').trim() === ss).length;
          return `<button class="h-chip ${topicState.subChip === ss ? 'active' : ''}" onclick="setTopicSubChip('${escJs(ss)}')">${escHtml(ss)} (${c})</button>`;
        })
      ].join('');
    } else {
      topicState.subChip = 'ALL';
      subChipsBox.style.display = 'none';
    }

    if (activeExams.length > 1) {
      examChipsBox.style.display = 'flex';
      examChipsBox.innerHTML = [
        `<button class="h-chip ${topicState.examChip === 'ALL' ? 'active' : ''}" onclick="setTopicExamChip('ALL')">All Exams (${allSubQs.length})</button>`,
        ...activeExams.map(e => {
          const c = allSubQs.filter(item => matchesExamConfig(item, e.id)).length;
          return `<button class="h-chip ${topicState.examChip === e.id ? 'active' : ''}" onclick="setTopicExamChip('${escJs(e.id)}')">${escHtml(e.name)} (${c})</button>`;
        })
      ].join('');
    } else {
      examChipsBox.style.display = 'none';
    }

    const scopedQs = topicState.subChip === 'ALL'
      ? examFilteredQs
      : examFilteredQs.filter(x => (x.subSubject || '').trim() === topicState.subChip);

    const topicMap = new Map();
    scopedQs.forEach(item => {
      const tName = (item.topic || 'General').trim() || 'General';
      const cur = topicMap.get(tName) || { cnt: 0, solved: 0, correct: 0, subs: new Set() };
      cur.cnt++;
      if (qStatusMap[item.id]) {
        cur.solved++;
        if (qStatusMap[item.id] === 'correct') cur.correct++;
      }
      if (item.subSubject) cur.subs.add(item.subSubject);
      topicMap.set(tName, cur);
    });

    const chapters = Array.from(topicMap.entries())
      .filter(([tName, info]) =>
        tName.toLowerCase().includes(qSearch) ||
        Array.from(info.subs).some(ss => ss.toLowerCase().includes(qSearch))
      )
      .sort((a, b) => {
        const ra = topicOrder.get(a[0].toLowerCase()) || 9999;
        const rb = topicOrder.get(b[0].toLowerCase()) || 9999;
        if (ra !== rb) return ra - rb;
        return b[1].cnt - a[1].cnt;
      });

    if (!chapters.length) {
      box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No chapters match this filter.</p>';
      return;
    }

    box.innerHTML = chapters.map(([tName, info], idx) => {
      const numStr = String(idx + 1).padStart(2, '0');
      const partsCnt = Math.ceil(info.cnt / PART_SIZE);
      const pct = info.cnt ? Math.round((info.solved / info.cnt) * 100) : 0;
      const accTxt = info.solved ? ` • ${Math.round((info.correct / info.solved) * 100)}% Acc` : '';
      const subTag = info.subs.size ? `${Array.from(info.subs).join(', ')} • ` : '';
      return `
        <div class="board-card" onclick="openChapterParts('${escJs(tName)}')">
          <div class="board-left">
            <div class="chap-num-ico">${numStr}</div>
            <div style="flex:1; min-width:0;">
              <div class="board-name">${escHtml(tName)}</div>
              <div class="board-sub">${escHtml(subTag)}${info.cnt} Qs • ${partsCnt} Part${partsCnt > 1 ? 's' : ''}${info.solved ? ` • ${info.solved}/${info.cnt} Done${accTxt}` : ''}</div>
              <div class="mini-prog-track"><div class="mini-prog-fill" style="width:${pct}%;"></div></div>
            </div>
          </div>
          <span style="color:var(--primary); font-weight:700; font-size:12.5px; flex-shrink:0;">Parts ›</span>
        </div>
      `;
    }).join('');
    return;
  }

  // LEVEL 3: 25-QUESTION PART SETS FOR SELECTED CHAPTER (MOCKMATRIX SIGNATURE UX!)
  subChipsBox.style.display = 'none';
  if (activeExams.length > 1) {
    examChipsBox.style.display = 'flex';
    examChipsBox.innerHTML = [
      `<button class="h-chip ${topicState.examChip === 'ALL' ? 'active' : ''}" onclick="setTopicExamChip('ALL')">All Exams</button>`,
      ...activeExams.map(e => `<button class="h-chip ${topicState.examChip === e.id ? 'active' : ''}" onclick="setTopicExamChip('${escJs(e.id)}')">${escHtml(e.name)}</button>`)
    ].join('');
  } else {
    examChipsBox.style.display = 'none';
  }

  const chapterQs = examFilteredQs
    .filter(item => ((item.topic || 'General').trim().toLowerCase() === topicState.chapter.toLowerCase()))
    .sort((a, b) => (parseInt(b.year || '0', 10) || 0) - (parseInt(a.year || '0', 10) || 0));

  crumbLbl.textContent = `${topicState.subjectName} › ${topicState.chapter}`;
  h.textContent = topicState.chapter;
  sub.textContent = `${chapterQs.length} Questions split into ${Math.max(1, Math.ceil(chapterQs.length / PART_SIZE))} bite-sized set(s)`;

  const safeChapter = escJs(topicState.chapter);
  const safeSubj = escJs(topicState.subjectId);
  const safeTitle = escJs(`${topicState.subjectName}: ${topicState.chapter}`);

  partsHeader.style.display = 'block';
  partsHeader.innerHTML = `
    <div class="part-banner">
      <div>
        <strong style="font-size:13px; display:block;">🎛️ Want Year / Level / Unattempted Filter?</strong>
        <span style="font-size:11px; color:var(--muted);">Customize this entire chapter (${chapterQs.length} Qs)</span>
      </div>
      <button class="btn btn-pri" style="padding:8px 12px; font-size:11.5px;" onclick="openConfigModal({ modeType: 'topic', subject: '${safeSubj}', topic: '${safeChapter}', exam: '${escJs(topicState.examChip)}', title: '${safeTitle}' })">Power Filter ›</button>
    </div>
  `;

  if (!chapterQs.length) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No questions for this exam filter in this chapter.</p>';
    return;
  }

  const parts = [];
  for (let start = 0; start < chapterQs.length; start += PART_SIZE) {
    parts.push(chapterQs.slice(start, start + PART_SIZE));
  }

  box.innerHTML = parts.map((chunk, pIdx) => {
    const pNum = pIdx + 1;
    const qStart = pIdx * PART_SIZE + 1;
    const qEnd = qStart + chunk.length - 1;
    const mins = Math.max(5, Math.ceil((chunk.length * 45) / 60));
    const pKey = `${topicState.subjectId}|${topicState.chapter}|${topicState.examChip}|P${pNum}`;
    const prog = partProgress[pKey];

    let badgeHtml = `<span class="part-status new">Not Attempted</span>`;
    if (prog && prog.status === 'done') {
      badgeHtml = `<span class="part-status done">✓ ${prog.correct}/${prog.total} (${prog.acc}%)</span>`;
    } else if (prog && prog.status === 'in_progress') {
      badgeHtml = `<span class="part-status prog">In Progress (${prog.attempted}/${chunk.length})</span>`;
    }

    return `
      <div class="part-card">
        <div class="part-card-top">
          <div>
            <div class="part-title">Part ${pNum} <span style="font-size:11.5px; color:var(--muted); font-weight:600;">(Q${qStart}–Q${qEnd})</span></div>
            <div class="part-meta">${chunk.length} Questions • ${mins} Min (Mock) • ${topicState.examChip === 'ALL' ? 'All Exams' : escHtml(topicState.examChip)}</div>
          </div>
          ${badgeHtml}
        </div>
        <div class="part-actions">
          <button class="btn btn-sec" onclick="launchChapterPart(${pIdx}, 'practice')">📖 Practice</button>
          <button class="btn btn-pri" onclick="launchChapterPart(${pIdx}, 'exam')">⏱️ Mock Test</button>
        </div>
      </div>
    `;
  }).join('');
}

async function launchChapterPart(partIndex, mode) {
  if (isStartingQuiz) return;
  const allSubQs = META_ITEMS.filter(item => (item.subject || '').toLowerCase() === topicState.subjectId.toLowerCase());
  const examFiltered = topicState.examChip === 'ALL'
    ? allSubQs
    : allSubQs.filter(item => matchesExamConfig(item, topicState.examChip));
  const chapterQs = examFiltered
    .filter(item => ((item.topic || 'General').trim().toLowerCase() === topicState.chapter.toLowerCase()))
    .sort((a, b) => (parseInt(b.year || '0', 10) || 0) - (parseInt(a.year || '0', 10) || 0));

  const start = partIndex * PART_SIZE;
  const chunkMeta = chapterQs.slice(start, start + PART_SIZE);
  if (!chunkMeta.length) return;

  const pNum = partIndex + 1;
  const pKey = `${topicState.subjectId}|${topicState.chapter}|${topicState.examChip}|P${pNum}`;
  const title = `${topicState.chapter} — Part ${pNum}`;

  cfgPos = 1;
  cfgNeg = 0.33;
  currentFilter = {
    modeType: 'part',
    subject: topicState.subjectId,
    topic: topicState.chapter,
    exam: topicState.examChip,
    partIndex,
    title
  };

  await launchQuizWithMetaList(chunkMeta, mode, pKey);
}

// --- CUSTOMIZE QUIZ HUB ---
function renderCustomizeList() {
  const box = document.getElementById('customize-subject-list');
  if (!box) return;
  box.innerHTML = (CFG.subjects || []).map(s => {
    const cnt = META_ITEMS.filter(q => (q.subject || '').toLowerCase() === s.id.toLowerCase()).length;
    return `
      <div class="board-card" style="${cnt === 0 ? 'opacity:0.55;' : ''}" onclick="${cnt === 0 ? `alert('No questions uploaded in ${escJs(s.name)} yet (0 Questions).')` : `openConfigModal({ modeType: 'subject', subject: '${escJs(s.id)}', title: 'Custom ${escJs(s.name)} Quiz' })`}">
        <div class="board-left">
          <div class="board-ico" style="background:${s.bg}; color:${s.color};">${s.icon}</div>
          <div>
            <div class="board-name">${escHtml(s.name)}</div>
            <div class="board-sub">${cnt} Questions • Filter by Exam, Year, Level & Status</div>
          </div>
        </div>
        <span style="color:${cnt ? 'var(--primary)' : 'var(--muted)'}; font-weight:700; font-size:13px;">${cnt ? 'Filter ›' : '0 Qs'}</span>
      </div>
    `;
  }).join('');
}

function openCustomizeHub() {
  renderCustomizeList();
  navigateTo('customize');
}

// --- STRICT MULTI-LAYER QUESTION RESOLVER (5 POWER FILTERS!) ---
function resolveQuestions(filter, applyModalFilters = true) {
  let pool = [...META_ITEMS];

  if (filter && filter.modeType === 'subject') {
    pool = pool.filter(q => (q.subject || '').toLowerCase() === (filter.subject || '').toLowerCase());
  } else if (filter && filter.modeType === 'topic') {
    pool = pool.filter(q =>
      (q.subject || '').toLowerCase() === (filter.subject || '').toLowerCase() &&
      ((q.topic || 'General').trim().toLowerCase() === (filter.topic || '').trim().toLowerCase())
    );
    if (filter.exam && filter.exam !== 'ALL') {
      pool = pool.filter(q => matchesExamConfig(q, filter.exam));
    }
  } else if (filter && filter.modeType === 'exam') {
    let examPool = pool.filter(q => matchesExamConfig(q, filter.exam));
    if (filter.stage && filter.stage !== 'ALL') {
      examPool = examPool.filter(q => (q.stage || '').toLowerCase() === filter.stage.toLowerCase());
    }
    if (filter.subject && filter.subject !== 'ALL') {
      examPool = examPool.filter(q => (q.subject || '').toLowerCase() === filter.subject.toLowerCase());
    }
    pool = examPool;
  } else if (filter && filter.modeType === 'mistakes') {
    const mSet = new Set(getMistakeIds());
    pool = pool.filter(q => mSet.has(q.id));
  } else if (filter && filter.modeType === 'saved') {
    const sSet = new Set(savedIds);
    pool = pool.filter(q => sSet.has(q.id));
  }

  if (applyModalFilters) {
    const examFlt = (document.getElementById('flt-exam')?.value || 'ALL');
    const diff = (document.getElementById('flt-diff')?.value || 'ALL');
    const year = (document.getElementById('flt-year')?.value || 'ALL');
    const status = (document.getElementById('flt-status')?.value || 'ALL');
    const shift = (document.getElementById('flt-shift')?.value || 'ALL');

    if (examFlt !== 'ALL') {
      pool = pool.filter(q => matchesExamConfig(q, examFlt));
    }
    if (diff !== 'ALL') {
      pool = pool.filter(q => (q.difficulty || '').toLowerCase() === diff.toLowerCase());
    }
    if (year !== 'ALL') {
      pool = pool.filter(q => String(q.year || '') === String(year));
    }
    if (status === 'unattempted') {
      pool = pool.filter(q => !qStatusMap[q.id]);
    } else if (status === 'mistakes') {
      pool = pool.filter(q => qStatusMap[q.id] === 'wrong');
    } else if (status === 'saved') {
      const sSet = new Set(savedIds);
      pool = pool.filter(q => sSet.has(q.id));
    }
    if (shift !== 'ALL') {
      pool = pool.filter(q => (q.shift || '').toLowerCase() === shift.toLowerCase());
    }
  }

  return pool;
}

// --- DYNAMIC MULTI-LEVEL EXAM EXPLORER ---
function openExamExplorer() {
  pushCurrentToStack();
  taxLevel = 1; selBoard = null; selExam = null; selStage = null;
  const inp = document.getElementById('exam-search');
  if (inp) inp.value = '';
  navigateTo('exams', { skipPush: true });
}

function renderTaxonomy() {
  const q = (document.getElementById('exam-search')?.value || '').toLowerCase().trim();
  const crumbLbl = document.getElementById('crumb-label');
  const h = document.getElementById('tax-heading');
  const sub = document.getElementById('tax-subheading');
  const box = document.getElementById('tax-list');
  if (!box) return;

  if (taxLevel === 1) {
    crumbLbl.textContent = 'Exam Boards';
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
              <div class="board-name">${escHtml(b.name)} ${b.badge ? `<span class="badge badge-${b.badgeType}">${escHtml(b.badge)}</span>` : ''}</div>
              <div class="board-sub">${escHtml(b.sub)}${countTxt}</div>
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
  } else if (taxLevel === 2 && selBoard) {
    crumbLbl.textContent = `Boards › ${selBoard.name}`;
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
              <div class="board-name">${escHtml(e.name)}</div>
              <div class="board-sub">${escHtml(e.sub)}${escHtml(stageInfo)} • <strong>${exCnt} Questions</strong></div>
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
  } else if (taxLevel === 3 && selExam) {
    crumbLbl.textContent = `${selBoard.name} › ${selExam.name}`;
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
              <div class="board-name">${escHtml(selExam.name)} — ${escHtml(st)}</div>
              <div class="board-sub">${stCnt} Questions available</div>
            </div>
          </div>
          <span style="color:var(--muted); font-size:18px;">›</span>
        </div>
      `;
    }).join('');
  } else if (taxLevel === 4 && selExam) {
    crumbLbl.textContent = selStage ? `${selExam.name} › ${selStage}` : `${selBoard.name} › ${selExam.name}`;
    h.textContent = selStage ? `${selExam.name} (${selStage})` : selExam.name;
    sub.textContent = 'Choose Subject or Full Mix';

    const examTotal = resolveQuestions({ modeType: 'exam', exam: selExam.id, stage: selStage || '' }, false).length;
    const emptyNotice = examTotal === 0
      ? `<div style="padding:12px 14px; margin-bottom:12px; border-radius:10px; background:rgba(245,158,11,0.12); border:1px solid rgba(245,158,11,0.3); font-size:13px; color:var(--text);">
           📭 <strong>${escHtml(selExam.name)}</strong> में अभी कोई प्रश्न अपलोड नहीं है (<strong>0 Questions</strong>)।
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
              <div class="board-name">${escHtml(s.name)}</div>
              <div class="board-sub">${cnt} Questions • ${escHtml(selStage ? `${selExam.name} (${selStage})` : selExam.name)}</div>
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
  pushCurrentToStack();
  selBoard = (CFG.boards || []).find(b => b.id === id);
  taxLevel = 2;
  renderTaxonomy();
  saveUiState();
}

function pickExam(id) {
  pushCurrentToStack();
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
  saveUiState();
}

function pickStage(st) {
  pushCurrentToStack();
  selStage = st;
  taxLevel = 4;
  renderTaxonomy();
  saveUiState();
}

async function quickStartTarget() {
  const targetPool = resolveQuestions({ modeType: 'exam', exam: activeTarget.exam }, false);
  if (!targetPool.length) {
    return alert(`${activeTarget.exam} में अभी कोई प्रश्न अपलोड नहीं है (0 Questions)। कृपया Exams में जाकर कोई दूसरा सेक्शन चुनें।`);
  }
  cfgCount = 10;
  currentFilter = { modeType: 'exam', exam: activeTarget.exam, title: `${activeTarget.exam} Quick 10` };
  resetModalFilters();
  await startQuiz('practice');
}

async function resumeLastActivity() {
  try {
    const savedQuiz = JSON.parse(localStorage.getItem(LIVE_QUIZ_KEY) || 'null');
    if (savedQuiz && Array.isArray(savedQuiz.activeIds) && savedQuiz.activeIds.length) {
      pushCurrentToStack();
      const ok = await restoreQuizFromSavedObject(savedQuiz);
      if (ok) return;
    }
  } catch (_) {}

  const last = JSON.parse(localStorage.getItem('sh5_last') || 'null');
  if (!last) return alert('No previous quiz found. Start any subject or chapter first!');
  openConfigModal(last.filter);
}

// --- POWER FILTER CONFIG MODAL ---
function resetModalFilters() {
  const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
  setVal('flt-exam', 'ALL');
  setVal('flt-diff', 'ALL');
  setVal('flt-year', 'ALL');
  setVal('flt-status', 'ALL');
  setVal('flt-shift', 'ALL');
}

function openConfigModal(filterObj) {
  currentFilter = filterObj;
  resetModalFilters();

  const examSel = document.getElementById('flt-exam');
  if (examSel) {
    if (filterObj.modeType === 'exam' && filterObj.exam) {
      examSel.value = 'ALL';
      examSel.disabled = true;
    } else {
      examSel.disabled = false;
      if (filterObj.exam && filterObj.exam !== 'ALL') {
        examSel.value = filterObj.exam;
      }
    }
  }

  document.getElementById('modal-title').textContent = filterObj.title || 'Configure Test';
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
  if (document.getElementById('manual-scheme-box').classList.contains('show')) updateManualScheme();
  const chosenMeta = cfgCount === 'all' ? metaPool : metaPool.slice(0, Math.min(cfgCount, metaPool.length));
  await launchQuizWithMetaList(chosenMeta, mode, null);
}

async function launchQuizWithMetaList(chosenMeta, mode, partKey = null) {
  if (isStartingQuiz) return;
  isStartingQuiz = true;
  const availBadge = document.getElementById('modal-avail');
  const prevBadgeTxt = availBadge ? availBadge.textContent : '';

  try {
    const neededShards = chosenMeta.map(m => m.shard).filter(Boolean);
    if (neededShards.length) {
      if (availBadge && document.getElementById('config-modal').classList.contains('open')) {
        availBadge.textContent = '⏳ Loading selected subject pack...';
      }
      await ensureShardsLoaded(neededShards);
    }

    const resolvedFull = chosenMeta.map(m => FULL_Q_MAP.get(m.id) || m).filter(q => q && q.q && q.options);
    if (!resolvedFull.length) {
      throw new Error('Could not load question pack. Check your internet connection and retry.');
    }

    closeModal();
    pushCurrentToStack();

    quizMode = mode;
    activePartKey = partKey;
    localStorage.setItem('sh5_last', JSON.stringify({ title: currentFilter.title, filter: currentFilter }));

    activeQs = resolvedFull;
    curIdx = 0;
    answers = new Array(activeQs.length).fill(null);
    visited = new Array(activeQs.length).fill(false);
    markedReview = new Array(activeQs.length).fill(false);
    visited[0] = true;

    document.getElementById('quiz-title').textContent = currentFilter.title;
    navigateTo('quiz', { skipPush: true });

    startQuizTimer(false);
    renderQ();
    saveActiveQuizState(true);
  } catch (err) {
    if (availBadge) availBadge.textContent = prevBadgeTxt;
    alert(err.message || 'Could not load questions.');
  } finally {
    isStartingQuiz = false;
  }
}

function startQuizTimer(isResume = false) {
  clearInterval(timerId);
  const timerEl = document.getElementById('q-timer');
  timerEl.classList.remove('danger');

  if (quizMode === 'exam') {
    if (!isResume) {
      totalTimeSec = activeQs.length * 45;
      timerSec = totalTimeSec;
    }
    updateTimerText();
    if (timerSec <= 30) timerEl.classList.add('danger');
    timerId = setInterval(() => {
      timerSec--;
      updateTimerText();
      if (timerSec <= 30) timerEl.classList.add('danger');
      if (timerSec % 2 === 0) saveActiveQuizState(true);
      if (timerSec <= 0) finishQuiz();
    }, 1000);
  } else {
    if (!isResume) {
      totalTimeSec = 0;
      timerSec = 0;
    }
    timerEl.textContent = 'Practice';
    timerId = setInterval(() => {
      timerSec++;
      if (timerSec % 5 === 0) saveActiveQuizState(true);
    }, 1000);
  }
}

function updateTimerText() {
  const safeSec = Math.max(0, timerSec);
  const m = String(Math.floor(safeSec / 60)).padStart(2, '0');
  const s = String(safeSec % 60).padStart(2, '0');
  document.getElementById('q-timer').textContent = `⏱ ${m}:${s}`;
}

function renderQ() {
  if (!activeQs.length) return;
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
    return `<button class="${cls}" onclick="jumpToQ(${i})">${i + 1}</button>`;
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

function jumpToQ(idx) {
  curIdx = idx;
  renderQ();
  saveActiveQuizState(true);
}

function pickOpt(i) {
  if (quizMode === 'practice' && answers[curIdx] !== null) return;
  const q = activeQs[curIdx];
  const isRight = (i === q.correct);

  if (answers[curIdx] === null) {
    stats.attempted++;
    if (isRight) stats.correct++;
    localStorage.setItem('sh5_stats', JSON.stringify(stats));

    const sk = (q.subject || 'General').toLowerCase();
    if (!subStats[sk]) subStats[sk] = { attempted: 0, correct: 0 };
    subStats[sk].attempted++;
    if (isRight) subStats[sk].correct++;
    localStorage.setItem('sh5_sub_stats', JSON.stringify(subStats));
  }

  if (quizMode === 'practice') {
    qStatusMap[q.id] = isRight ? 'correct' : 'wrong';
    localStorage.setItem(Q_STATUS_KEY, JSON.stringify(qStatusMap));
  }

  answers[curIdx] = i;
  markedReview[curIdx] = false;
  renderQ();
  saveActiveQuizState(true);
}

function clearResponse() {
  if (quizMode === 'practice') return;
  answers[curIdx] = null;
  markedReview[curIdx] = false;
  renderQ();
  saveActiveQuizState(true);
}

function markReviewNext() {
  markedReview[curIdx] = true;
  if (curIdx < activeQs.length - 1) curIdx++;
  renderQ();
  saveActiveQuizState(true);
}

function navQ(dir) {
  const n = curIdx + dir;
  if (n >= 0 && n < activeQs.length) {
    curIdx = n;
    renderQ();
    saveActiveQuizState(true);
  }
}

function exitQuiz(fromPopState = false) {
  if (quizMode === 'exam' && !fromPopState) {
    if (!confirm('Pause timed test and go back 1 step?\nYour answers & timer are safely saved — tap Resume anytime!')) {
      return;
    }
  }
  clearInterval(timerId);
  saveActiveQuizState(false);

  if (navStack.length > 0) {
    const prev = navStack.pop();
    isRestoringNav = true;
    applySnapshot(prev);
    isRestoringNav = false;
  } else {
    navigateTo('home', { resetStack: true });
  }
}

function goHomeFromQuiz() {
  if (quizMode === 'exam') {
    if (!confirm('Go to Dashboard? Your current exam progress is saved for Resume.')) return;
  }
  clearInterval(timerId);
  saveActiveQuizState(false);
  navigateTo('home', { resetStack: true });
}

function finishQuiz() {
  clearInterval(timerId);
  clearActiveQuizFlag();
  try { localStorage.removeItem(LIVE_QUIZ_KEY); } catch (_) {}

  let ok = 0, bad = 0, skip = 0;
  lastResultData = activeQs.map((q, i) => {
    const picked = answers[i];
    let status = 'skip';
    if (picked === null) skip++;
    else if (picked === q.correct) {
      ok++;
      status = 'correct';
      qStatusMap[q.id] = 'correct';
    } else {
      bad++;
      status = 'wrong';
      qStatusMap[q.id] = 'wrong';
    }
    return { q, picked, status };
  });
  localStorage.setItem(Q_STATUS_KEY, JSON.stringify(qStatusMap));

  activePos = quizMode === 'exam' ? cfgPos : 1;
  activeNeg = quizMode === 'exam' ? cfgNeg : 0;
  const maxScore = (activeQs.length * activePos).toFixed(0);
  const score = (ok * activePos - bad * activeNeg).toFixed(2);
  const attempted = ok + bad;
  const acc = attempted ? Math.round((ok / attempted) * 100) : 0;

  if (activePartKey) {
    partProgress[activePartKey] = {
      status: 'done',
      attempted,
      correct: ok,
      total: activeQs.length,
      acc,
      score,
      maxScore,
      updatedAt: Date.now()
    };
    localStorage.setItem(PART_PROG_KEY, JSON.stringify(partProgress));
    activePartKey = null;
  }

  testHistory.unshift({
    title: currentFilter.title,
    score: `${score}/${maxScore}`,
    acc: `${acc}%`,
    date: new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })
  });
  localStorage.setItem('sh5_history', JSON.stringify(testHistory.slice(0, 20)));

  lastShareText = `🏆 *StudyHub Pro Scorecard*\n👤 ${userName}\n📘 ${currentFilter.title}\n🎯 Score: *${score}/${maxScore}* (${acc}% Accuracy)\n🔗 ${window.location.href}`;

  document.getElementById('res-test-name').textContent = currentFilter.title;
  document.getElementById('res-score').textContent = `${score} / ${maxScore}`;
  document.getElementById('res-sub-info').textContent = `Accuracy: ${acc}% • Scheme: +${activePos} / -${activeNeg}`;
  document.getElementById('r-ok').textContent = ok;
  document.getElementById('r-bad').textContent = bad;
  document.getElementById('r-skip').textContent = skip;
  document.getElementById('r-acc').textContent = `${acc}%`;

  renderSolutions('all');
  navigateTo('result', { skipPush: true });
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

// --- SAVED & MISTAKES HUB ---
function openSavedHub(subTab = 'saved') {
  savedSubTab = subTab;
  navigateTo('saved');
}

function switchSavedSubTab(subTab) {
  savedSubTab = subTab;
  renderSaved();
  saveUiState();
}

async function renderSaved() {
  const box = document.getElementById('saved-list');
  const actionBar = document.getElementById('saved-action-bar');
  const mistakeIds = getMistakeIds();

  document.getElementById('seg-saved-cnt').textContent = savedIds.length;
  document.getElementById('seg-mistakes-cnt').textContent = mistakeIds.length;
  document.getElementById('seg-saved').classList.toggle('active', savedSubTab === 'saved');
  document.getElementById('seg-mistakes').classList.toggle('active', savedSubTab === 'mistakes');

  const isMistakes = savedSubTab === 'mistakes';
  document.getElementById('saved-heading').textContent = isMistakes ? 'Mistake Notebook' : 'Saved Questions';
  document.getElementById('saved-subheading').textContent = isMistakes
    ? 'Questions you got wrong — clear them by answering right in re-test!'
    : 'Your bookmarked revision notebook';

  const targetIds = new Set(isMistakes ? mistakeIds : savedIds);
  const targetMeta = META_ITEMS.filter(q => targetIds.has(q.id));

  if (!targetMeta.length) {
    actionBar.innerHTML = '';
    box.innerHTML = `<p style="color:var(--muted); font-size:13px;">${isMistakes ? '🎉 No mistakes yet! Any wrong answers will automatically appear here for quick revision.' : 'No saved questions yet. Tap ☆ Save during any test to bookmark.'}</p>`;
    return;
  }

  const modeKey = isMistakes ? 'mistakes' : 'saved';
  const titleTxt = isMistakes ? 'Mistake Notebook Re-Test' : 'Saved Questions Revision';
  actionBar.innerHTML = `
    <div style="display:flex; gap:8px;">
      <button class="btn btn-pri" style="flex:1;" onclick="launchNotebookQuiz('${modeKey}', 'practice', '${escJs(titleTxt)}')">📖 Practice All (${targetMeta.length})</button>
      <button class="btn btn-sec" style="flex:1;" onclick="launchNotebookQuiz('${modeKey}', 'exam', '${escJs(titleTxt)}')">⏱️ Mock Re-Test</button>
    </div>
  `;

  const neededShards = targetMeta.map(m => m.shard).filter(Boolean);
  if (neededShards.some(s => !LOADED_SHARDS.has(s))) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">⏳ Loading questions...</p>';
    try {
      await ensureShardsLoaded(neededShards);
    } catch (_) {
      box.innerHTML = '<p style="color:var(--red); font-size:13px;">Could not load questions. Please retry.</p>';
      return;
    }
  }

  const items = targetMeta.map(m => FULL_Q_MAP.get(m.id)).filter(Boolean);
  if (!items.length) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No questions found.</p>';
    return;
  }
  box.innerHTML = items.map(q => `
    <div class="sol-card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
        <span style="font-size:11px; color:var(--muted); font-weight:700;">${escHtml(q.subject || '')}${q.topic ? ` › ${escHtml(q.topic)}` : ''}</span>
        ${getSourceBadgeHtml(q)}
      </div>
      <div style="font-size:14px; font-weight:600; margin-bottom:6px;">${getDualQuestionHtml(q.q, q.options)}</div>
      <div style="font-size:12px; color:var(--green); font-weight:600;">✓ ${cleanOptionDisplayText(getOpts(q.options)[q.correct] || '')}</div>
    </div>
  `).join('');
}

async function launchNotebookQuiz(modeKey, quizRunMode, title) {
  const pool = resolveQuestions({ modeType: modeKey, title }, false);
  if (!pool.length) return;
  cfgPos = 1;
  cfgNeg = 0.33;
  currentFilter = { modeType: modeKey, title };
  await launchQuizWithMetaList(pool, quizRunMode, null);
}

// --- SMART ADMIN DATA MERGER ---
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

// --- LANGUAGE, BOOKMARKS, REPORT, ANALYTICS, BACKUP & CALCULATOR ---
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
  if (currentTab === 'quiz') renderQ();
  if (currentTab === 'result') renderSolutions(currentSolFilter);
  if (currentTab === 'saved') renderSaved();
}

function toggleBookmark() {
  const id = activeQs[curIdx].id;
  savedIds = savedIds.includes(id) ? savedIds.filter(x => x !== id) : [...savedIds, id];
  localStorage.setItem('sh5_saved', JSON.stringify(savedIds));
  renderQ();
  renderHomeDashboard();
}

function openReportModal() {
  const q = activeQs[curIdx];
  document.getElementById('rep-q-preview').innerHTML = `<strong>ID: ${escHtml(q.id)}</strong><br>${formatQuestionText(getTxt(q.q), getOpts(q.options))}`;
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
  const ds = document.getElementById('drawer-saved');
  if (ds) ds.textContent = savedIds.length;
  const dm = document.getElementById('drawer-mistakes');
  if (dm) dm.textContent = getMistakeIds().length;

  let weakSub = null, lowAcc = 101;
  const keys = Array.from(new Set(['history', 'polity', 'science', 'geography', 'economy', ...Object.keys(subStats)]));
  document.getElementById('subject-bars').innerHTML = keys.map(k => {
    const d = subStats[k] || { attempted: 0, correct: 0 };
    const sa = d.attempted ? Math.round((d.correct / d.attempted) * 100) : 0;
    const col = !d.attempted ? 'var(--muted)' : (sa >= 70 ? 'var(--green)' : (sa >= 45 ? 'var(--amber)' : 'var(--red)'));
    if (d.attempted > 0 && sa < lowAcc) { lowAcc = sa; weakSub = k; }
    return `<div class="sub-bar-card"><div class="sub-bar-top"><span>${escHtml(k)}</span><span style="color:${col};">${d.correct}/${d.attempted} (${sa}%)</span></div><div class="prog-track"><div class="prog-fill" style="width:${sa}%; background:${col};"></div></div></div>`;
  }).join('');

  const fc = document.getElementById('focus-card');
  if (weakSub) {
    fc.classList.add('show');
    document.getElementById('focus-sub-name').textContent = `${weakSub} (${lowAcc}% Accuracy)`;
    document.getElementById('focus-practice-btn').onclick = () => openConfigModal({ modeType: 'subject', subject: weakSub, title: `${weakSub.toUpperCase()} Revision` });
  } else fc.classList.remove('show');

  document.getElementById('history-list').innerHTML = testHistory.length ? testHistory.map(h =>
    `<div class="hist-item"><div><strong style="font-size:13.5px; display:block;">${escHtml(h.title)}</strong><span style="font-size:11px; color:var(--muted);">${escHtml(h.date)} • Acc: ${escHtml(h.acc)}</span></div><strong style="color:var(--primary);">${escHtml(h.score)}</strong></div>`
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

function toggleTheme() {
  const isLight = document.body.classList.toggle('light');
  localStorage.setItem('sh5_theme', isLight ? 'light' : 'dark');
  document.getElementById('theme-btn').textContent = isLight ? '🌙' : '☀️';
}
function toggleDrawer(o) { document.getElementById('drawer').classList.toggle('open', o); document.getElementById('overlay').style.display = o ? 'block' : 'none'; }
function editUserName() {
  const n = prompt('Enter your name:', userName);
  if (n && n.trim()) {
    userName = n.trim();
    localStorage.setItem('sh5_user', userName);
    document.getElementById('user-greeting').textContent = `Good Morning, ${userName}`;
  }
}
function updateStreak() {
  const t = new Date().toDateString(), l = localStorage.getItem('sh5_visit');
  let s = parseInt(localStorage.getItem('sh5_streak') || '1', 10);
  if (l && l !== t) s = (l === new Date(Date.now() - 86400000).toDateString()) ? s + 1 : 1;
  localStorage.setItem('sh5_visit', t); localStorage.setItem('sh5_streak', s);
  document.getElementById('top-streak').textContent = `🔥 ${s}d`;
}
function exportProgress() {
  const blob = new Blob([JSON.stringify({
    app: 'StudyHub5',
    userName,
    savedIds,
    stats,
    subStats,
    testHistory,
    qStatusMap,
    partProgress
  }, null, 2)], { type: 'application/json' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'StudyHub_Backup.json'; a.click();
}
function importProgress(e) {
  const f = e.target.files[0]; if (!f) return;
  const r = new FileReader();
  r.onload = (ev) => {
    try {
      const d = JSON.parse(ev.target.result);
      if (d.app !== 'StudyHub5') throw new Error();
      userName = d.userName || userName;
      savedIds = d.savedIds || [];
      stats = d.stats || stats;
      subStats = d.subStats || {};
      testHistory = d.testHistory || [];
      qStatusMap = d.qStatusMap || qStatusMap;
      partProgress = d.partProgress || partProgress;
      localStorage.setItem('sh5_user', userName);
      localStorage.setItem('sh5_saved', JSON.stringify(savedIds));
      localStorage.setItem('sh5_stats', JSON.stringify(stats));
      localStorage.setItem('sh5_sub_stats', JSON.stringify(subStats));
      localStorage.setItem('sh5_history', JSON.stringify(testHistory));
      localStorage.setItem(Q_STATUS_KEY, JSON.stringify(qStatusMap));
      localStorage.setItem(PART_PROG_KEY, JSON.stringify(partProgress));
      initApp(); alert('Backup restored!');
    } catch { alert('Invalid backup file.'); }
  };
  r.readAsText(f);
}
function resetStats() { if (confirm('Reset all local progress?')) { localStorage.clear(); location.reload(); } }

initApp();
