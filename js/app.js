const QUESTIONS = window.MASTER_QUESTIONS || [];
const CFG = window.APP_CONFIG || {};

let appLang = localStorage.getItem('sh5_lang') || 'both';
let userName = localStorage.getItem('sh5_user') || 'Aspirant';
let savedIds = JSON.parse(localStorage.getItem('sh5_saved') || '[]');
let stats = JSON.parse(localStorage.getItem('sh5_stats') || '{"attempted":0,"correct":0}');
let subStats = JSON.parse(localStorage.getItem('sh5_sub_stats') || '{}');
let testHistory = JSON.parse(localStorage.getItem('sh5_history') || '[]');
let activeTarget = JSON.parse(localStorage.getItem('sh5_target') || '{"exam":"SSC CGL","sub":"Tier-1 & Tier-2 • Subject-wise","icon":"🏛️"}');

let taxLevel = 1, selBoard = null, selExam = null, selStage = null;
let selectedTopicSubject = null;
let currentFilter = { modeType: 'all', title: 'Daily Mixed Booster' };
let quizMode = 'practice', cfgCount = 'all', cfgPos = 1, cfgNeg = 0.33;
let activePos = 1, activeNeg = 0.33, lastShareText = '';
let calcPos = 2, calcNeg = 0.5;
let activeQs = [], curIdx = 0, answers = [], visited = [], markedReview = [];
let totalTimeSec = 0, timerSec = 0, timerId = null, lastResultData = [], currentSolFilter = 'all';
let selectedReportIssue = 'Wrong Answer Key';

const getTxt = (v) => !v ? '' : (typeof v === 'string' ? v : (v[appLang] || v.en || v.hi || ''));
const getOpts = (v) => !v ? [] : (Array.isArray(v) ? v : (v[appLang] || v.en || v.hi || []));

function getDualHtml(v) {
  if (!v) return '';
  if (typeof v === 'string') return v;
  if (appLang === 'both') {
    if (v.en && v.hi) return `<div class="lang-en">${v.en}</div><div class="lang-hi">${v.hi}</div>`;
    return v.en || v.hi || '';
  }
  return v[appLang] || v.en || v.hi || '';
}

function getDualBlockHtml(v) {
  if (!v) return '';
  if (typeof v === 'string') return `<div>${v}</div>`;
  if (appLang === 'both') {
    if (v.en && v.hi) return `<div>${v.en}</div><div class="sol-hi-sub">${v.hi}</div>`;
    return `<div>${v.en || v.hi || ''}</div>`;
  }
  return `<div>${v[appLang] || v.en || v.hi || ''}</div>`;
}

function getDualOptHtml(optsObj, idx) {
  if (!optsObj) return '';
  if (Array.isArray(optsObj)) return `<span>${optsObj[idx] || ''}</span>`;
  if (appLang === 'both' && optsObj.en && optsObj.hi) {
    return `<span><span class="opt-en">${optsObj.en[idx] || ''}</span><span class="opt-hi">${optsObj.hi[idx] || ''}</span></span>`;
  }
  const arr = optsObj[appLang] || optsObj.en || optsObj.hi || [];
  return `<span>${arr[idx] || ''}</span>`;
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
    const specific = q.exams.find(e => e.toLowerCase().includes('aedo') || e.toLowerCase().includes('tre') || e.toLowerCase().includes('aso'));
    primaryExam = specific || q.exams[0];
  }
  return {
    exam: primaryExam,
    stage: q.stage || '',
    date: q.year || '',
    shift: q.shift || ''
  };
}

function getSourceBadgeHtml(q) {
  const s = getPrimarySource(q);
  const shortLabel = [s.exam, q.year || s.date].filter(Boolean).join(' ');
  const safeId = String(q.id || '').replace(/'/g, "\\'");
  return `<button type="button" class="src-pill" onclick="openSourceModal('${safeId}')"><span>${shortLabel || 'PYQ'}</span><span class="src-pill-ico">ⓘ</span></button>`;
}

function openSourceModal(qId) {
  const q = activeQs.find(x => x.id === qId) || QUESTIONS.find(x => x.id === qId);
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
      <div class="src-row"><span>Subject</span><strong>${q.subject || 'General'}</strong></div>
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

function initApp() {
  document.getElementById('app-version').textContent = CFG.version || 'v5.4 • Clean Source & Smart Merger';
  document.getElementById('user-greeting').textContent = `Good Morning, ${userName}`;
  document.getElementById('total-bank-stat').textContent = `${QUESTIONS.length} Master Questions • Multi-Dimensional Tagging`;
  document.getElementById('merger-cur-cnt').textContent = `${QUESTIONS.length} Questions`;
  document.getElementById('ticker-content').innerHTML = (CFG.announcements || []).map(a =>
    `<span class="ticker-item"><span class="ticker-new">[${a.tag}]</span>${a.text}</span>`
  ).join('');

  populateDynamicFilterDropdowns();
  updateStreak();
  updateLangButtons();
  renderHomeDashboard();
  renderTaxonomy();
  updateStatsUI();
}

function populateDynamicFilterDropdowns() {
  const years = Array.from(new Set(QUESTIONS.map(q => q.year).filter(Boolean))).sort().reverse();
  const shifts = Array.from(new Set(QUESTIONS.map(q => q.shift).filter(Boolean))).sort();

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
    const cnt = QUESTIONS.filter(q => (q.subject || '').toLowerCase() === s.id.toLowerCase()).length;
    return `
      <div class="sub-card" onclick="openConfigModal({ modeType: 'subject', subject: '${s.id}', title: '${s.name} — All Exams' })">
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
      const sQs = QUESTIONS.filter(item => (item.subject || '').toLowerCase() === s.id.toLowerCase());
      const topicCount = new Set(sQs.map(item => (item.topic || 'General').trim()).filter(Boolean)).size;
      return `
        <div class="board-card" onclick="selectTopicSubject('${s.id}', '${s.name}')">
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

  const subQs = QUESTIONS.filter(item => (item.subject || '').toLowerCase() === selectedTopicSubject.id.toLowerCase());
  const topicMap = new Map();
  subQs.forEach(item => {
    const tName = (item.topic || 'General').trim() || 'General';
    topicMap.set(tName, (topicMap.get(tName) || 0) + 1);
  });

  const topics = Array.from(topicMap.entries())
    .filter(([tName]) => tName.toLowerCase().includes(q))
    .sort((a, b) => b[1] - a[1]);

  if (!topics.length) {
    box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No topics found for this filter.</p>';
    return;
  }

  box.innerHTML = topics.map(([tName, cnt]) => {
    const safeTitle = `${selectedTopicSubject.name}: ${tName}`.replace(/'/g, "\\'");
    const safeTopic = tName.replace(/'/g, "\\'");
    return `
      <div class="board-card" onclick="openConfigModal({ modeType: 'topic', subject: '${selectedTopicSubject.id}', topic: '${safeTopic}', title: '${safeTitle}' })">
        <div class="board-left">
          <div class="board-ico">📌</div>
          <div>
            <div class="board-name">${tName}</div>
            <div class="board-sub">${selectedTopicSubject.name} • ${cnt} Questions</div>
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
    const cnt = QUESTIONS.filter(q => (q.subject || '').toLowerCase() === s.id.toLowerCase()).length;
    return `
      <div class="board-card" onclick="openConfigModal({ modeType: 'subject', subject: '${s.id}', title: 'Custom ${s.name} Quiz' })">
        <div class="board-left">
          <div class="board-ico" style="background:${s.bg}; color:${s.color};">${s.icon}</div>
          <div>
            <div class="board-name">${s.name}</div>
            <div class="board-sub">${cnt} Questions available • Filter by level, year & shift</div>
          </div>
        </div>
        <span style="color:var(--primary); font-weight:700; font-size:13px;">Customize ›</span>
      </div>
    `;
  }).join('');
  switchTab('customize');
}

function resolveQuestions(filter, applyModalFilters = true) {
  let pool = [...QUESTIONS];

  if (filter && filter.modeType === 'subject') {
    pool = pool.filter(q => (q.subject || '').toLowerCase() === filter.subject.toLowerCase());
  } else if (filter && filter.modeType === 'topic') {
    pool = pool.filter(q =>
      (q.subject || '').toLowerCase() === (filter.subject || '').toLowerCase() &&
      ((q.topic || 'General').trim().toLowerCase() === (filter.topic || '').trim().toLowerCase())
    );
  } else if (filter && filter.modeType === 'exam') {
    let examPool = pool.filter(q => (q.exams || []).some(e => e.toLowerCase().includes(filter.exam.toLowerCase())));
    if (filter.stage) {
      const stagePool = examPool.filter(q => (q.stage || '').toLowerCase() === filter.stage.toLowerCase());
      if (stagePool.length) examPool = stagePool;
    }
    if (filter.subject && filter.subject !== 'ALL') {
      const subPool = examPool.filter(q => (q.subject || '').toLowerCase() === filter.subject.toLowerCase());
      if (subPool.length) examPool = subPool;
    }
    pool = examPool.length ? examPool : [...QUESTIONS];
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

// 4-Level Dynamic Taxonomy
function openExamExplorer() {
  taxLevel = 1; selBoard = null; selExam = null; selStage = null;
  document.getElementById('exam-search').value = '';
  switchTab('exams');
  renderTaxonomy();
}

function taxGoBack() {
  document.getElementById('exam-search').value = '';
  if (taxLevel === 4) { taxLevel = 3; selStage = null; }
  else if (taxLevel === 3) { taxLevel = 2; selExam = null; }
  else if (taxLevel === 2) { taxLevel = 1; selBoard = null; }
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
    sub.textContent = 'Step 1 of 4 • Select board';
    box.innerHTML = (CFG.boards || []).filter(b => b.name.toLowerCase().includes(q) || b.sub.toLowerCase().includes(q)).map(b => `
      <div class="board-card ${b.comingSoon ? 'disabled' : ''}" onclick="${b.comingSoon ? "alert('Coming Soon!')" : `pickBoard('${b.id}')`}">
        <div class="board-left">
          <div class="board-ico">${b.icon}</div>
          <div>
            <div class="board-name">${b.name} ${b.badge ? `<span class="badge badge-${b.badgeType}">${b.badge}</span>` : ''}</div>
            <div class="board-sub">${b.sub}</div>
          </div>
        </div>
        <span style="color:var(--muted); font-size:18px;">›</span>
      </div>
    `).join('');
  } else if (taxLevel === 2 && selBoard) {
    crumbs.style.display = 'flex';
    document.getElementById('crumb-label').textContent = `Boards › ${selBoard.name}`;
    h.textContent = selBoard.name;
    sub.textContent = 'Step 2 of 4 • Select target exam';
    box.innerHTML = selBoard.exams.filter(e => e.name.toLowerCase().includes(q)).map(e => `
      <div class="board-card" onclick="pickExam('${e.id}')">
        <div class="board-left">
          <div class="board-ico">${e.icon}</div>
          <div>
            <div class="board-name">${e.name}</div>
            <div class="board-sub">${e.sub} • ${(e.stages || []).join(', ')}</div>
          </div>
        </div>
        <span style="color:var(--muted); font-size:18px;">›</span>
      </div>
    `).join('');
  } else if (taxLevel === 3 && selExam) {
    crumbs.style.display = 'flex';
    document.getElementById('crumb-label').textContent = `${selBoard.id} › ${selExam.name}`;
    h.textContent = `${selExam.name} — Select Stage`;
    sub.textContent = 'Step 3 of 4 • Choose Tier / Stage';
    box.innerHTML = (selExam.stages || ['Tier-1']).map(st => `
      <div class="board-card" onclick="pickStage('${st}')">
        <div class="board-left">
          <div class="board-ico">🎯</div>
          <div>
            <div class="board-name">${selExam.name} — ${st}</div>
            <div class="board-sub">Subject-wise & Full Mixed Practice</div>
          </div>
        </div>
        <span style="color:var(--muted); font-size:18px;">›</span>
      </div>
    `).join('');
  } else if (taxLevel === 4 && selExam && selStage) {
    crumbs.style.display = 'flex';
    document.getElementById('crumb-label').textContent = `${selExam.name} › ${selStage}`;
    h.textContent = `${selExam.name} (${selStage})`;
    sub.textContent = 'Step 4 of 4 • Choose Subject or Full Mix';
    const items = [{ id: 'ALL', name: 'All Subjects Combined', icon: '⚡' }, ...(CFG.subjects || [])];
    box.innerHTML = items.filter(s => s.name.toLowerCase().includes(q)).map(s => `
      <div class="board-card" onclick="openConfigModal({ modeType: 'exam', exam: '${selExam.id}', stage: '${selStage}', subject: '${s.id}', title: '${selExam.name} ${selStage} — ${s.name}' })">
        <div class="board-left">
          <div class="board-ico">${s.icon}</div>
          <div>
            <div class="board-name">${s.name}</div>
            <div class="board-sub">Filtered for ${selExam.name} (${selStage})</div>
          </div>
        </div>
        <span style="color:var(--primary); font-weight:700; font-size:13px;">Start ›</span>
      </div>
    `).join('');
  }
}

function pickBoard(id) { selBoard = (CFG.boards || []).find(b => b.id === id); taxLevel = 2; renderTaxonomy(); }
function pickExam(id) {
  selExam = selBoard.exams.find(e => e.id === id);
  activeTarget = { exam: selExam.name, sub: `${selExam.sub} • ${(selExam.stages || []).join(' & ')}`, icon: selExam.icon };
  localStorage.setItem('sh5_target', JSON.stringify(activeTarget));
  taxLevel = 3;
  renderTaxonomy();
}
function pickStage(st) { selStage = st; taxLevel = 4; renderTaxonomy(); }

function quickStartTarget() {
  cfgCount = 10;
  currentFilter = { modeType: 'exam', exam: activeTarget.exam, title: `${activeTarget.exam} Quick 10` };
  document.getElementById('flt-diff').value = 'ALL';
  document.getElementById('flt-year').value = 'ALL';
  document.getElementById('flt-shift').value = 'ALL';
  startQuiz('practice');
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

function startQuiz(mode) {
  const pool = resolveQuestions(currentFilter, true).sort(() => Math.random() - 0.5);
  if (!pool.length) return alert('No questions match your selected Difficulty/Year/Shift filter. Try setting filters back to "All".');

  if (document.getElementById('manual-scheme-box').classList.contains('show')) updateManualScheme();
  closeModal();
  quizMode = mode;
  localStorage.setItem('sh5_last', JSON.stringify({ title: currentFilter.title, filter: currentFilter }));

  activeQs = cfgCount === 'all' ? pool : pool.slice(0, Math.min(cfgCount, pool.length));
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
  document.getElementById('q-text').innerHTML = getDualHtml(q.q);
  document.getElementById('bookmark-btn').textContent = savedIds.includes(q.id) ? '★ Saved' : '☆ Save';

  document.getElementById('q-palette').innerHTML = activeQs.map((_, i) => {
    let cls = 'p-dot';
    if (markedReview[i]) cls += ' rev';
    else if (answers[i] !== null) cls += ' ans';
    else if (visited[i]) cls += ' visited';
    if (i === curIdx) cls += ' cur';
    return `<button class="${cls}" onclick="curIdx=${i};renderQ()">${i + 1}</button>`;
  }).join('');

  const tags = ['A', 'B', 'C', 'D'];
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
    return `<button class="${cls}" onclick="pickOpt(${i})"><span class="opt-badge">${tags[i]}</span>${getDualOptHtml(q.options, i)}</button>`;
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
  const tags = ['A', 'B', 'C', 'D'];
  const enOpts = Array.isArray(q.options) ? q.options : (q.options?.en || []);
  const hiOpts = Array.isArray(q.options) ? [] : (q.options?.hi || []);
  const rightEn = enOpts[q.correct] ? `${tags[q.correct]}) ${enOpts[q.correct]}` : '';
  const rightHi = hiOpts[q.correct] ? `${tags[q.correct]}) ${hiOpts[q.correct]}` : '';

  let ansHtml = `<div class="sol-ans-box">`;
  if (showYourAns) {
    const curOpts = getOpts(q.options);
    const yourTxt = picked !== null ? `${tags[picked]}) ${curOpts[picked]}` : 'Skipped';
    ansHtml += `<div style="margin-bottom:4px; color:var(--muted);">Your Answer: <strong style="color:var(--text);">${yourTxt}</strong></div>`;
  }
  if (appLang === 'both' && rightEn && rightHi) {
    ansHtml += `<div><strong style="color:var(--primary);">Correct Answer:</strong> ${rightEn}</div><div style="margin-top:2px; color:var(--green);"><strong>सही उत्तर:</strong> ${rightHi}</div>`;
  } else {
    const curOpts = getOpts(q.options);
    ansHtml += `<div><strong style="color:var(--green);">Correct Answer:</strong> ${tags[q.correct]}) ${curOpts[q.correct] || ''}</div>`;
  }
  ansHtml += `</div>`;

  const whyOk = q.whyCorrect || q.explanation;
  let html = ansHtml + `
    <div class="sol-sec sol-why-ok">
      <span class="sol-sec-title">✓ Why This Is Correct</span>
      ${getDualBlockHtml(whyOk || 'N/A')}
    </div>
  `;

  if (q.whyWrong) {
    html += `
      <div class="sol-sec sol-why-bad">
        <span class="sol-sec-title">✕ Why Other Options Are Incorrect</span>
        ${getDualBlockHtml(q.whyWrong)}
      </div>
    `;
  }

  if (q.keyTakeaway) {
    html += `
      <div class="sol-sec sol-takeaway">
        <span class="sol-sec-title">📌 Key Takeaway</span>
        ${getDualBlockHtml(q.keyTakeaway)}
      </div>
    `;
  }

  if (q.didYouKnow) {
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
        <div class="sol-q-text" style="font-size:14px; font-weight:600; margin-bottom:10px;">${getDualHtml(item.q.q)}</div>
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

// --- SMART ADMIN DATA MERGER + AUTO-CLEAN LOGIC ---
function processAndDownloadMerge() {
  const raw = document.getElementById('merger-input').value.trim();
  const statusBox = document.getElementById('merger-status');
  statusBox.className = 'merge-status';

  if (!raw) {
    statusBox.className = 'merge-status err';
    statusBox.textContent = 'Please paste the new questions code first (or type CLEAN to remove old shallow duplicates).';
    return;
  }

  // --- AUTO-CLEAN MODE: Removes ONLY old shallow AEDO duplicates, keeps ALL Deep Explanation questions safe ---
  if (raw.toUpperCase() === 'CLEAN') {
    const beforeCount = QUESTIONS.length;
    const isDeep = (q) => Boolean(q && (q.whyCorrect || q.whyWrong || q.keyTakeaway));

    // Step 1: Drop ONLY old shallow Phase-I AEDO entries (ID starts with bpsc_aedo_2026_ AND no deep explanation)
    let cleaned = QUESTIONS.filter(q => {
      const idStr = String(q.id || '');
      if (idStr.startsWith('bpsc_aedo_2026_') && !isDeep(q)) {
        return false;
      }
      return true;
    });

    // Step 2: Safety dedupe by exact question text (always preserves Deep Explanation version)
    const seenMap = new Map();
    const finalMerged = [];
    cleaned.forEach(q => {
      const key = (typeof q.q === 'string' ? q.q : (q.q?.en || q.q?.hi || '')).trim().toLowerCase();
      if (!key) {
        finalMerged.push(q);
        return;
      }
      if (!seenMap.has(key)) {
        seenMap.set(key, finalMerged.length);
        finalMerged.push(q);
      } else {
        const existingIdx = seenMap.get(key);
        if (isDeep(q) && !isDeep(finalMerged[existingIdx])) {
          finalMerged[existingIdx] = q;
        }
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
    statusBox.innerHTML = `✅ <strong>Auto-Clean Done!</strong> Removed <strong>${removedCount}</strong> old shallow duplicates.<br>🛡️ Deep Explanation Questions Safe: <strong>${deepCount}</strong> | New Total: <strong>${finalMerged.length} Questions</strong>.<br>Upload the downloaded <code>questions.js</code> to GitHub <code>data/</code> folder.`;
    return;
  }

  try {
    let cleaned = raw.replace(/^[\s\S]*?window\.MASTER_QUESTIONS\s*=\s*/, '').replace(/;\s*$/, '').trim();
    const parsedNew = (new Function('return (' + cleaned + ')'))();

    if (!Array.isArray(parsedNew) || !parsedNew.length) {
      throw new Error('Input must be a valid non-empty array of question objects.');
    }

    const existingIds = new Set(QUESTIONS.map(q => q.id));
    let addedCount = 0;
    let updatedCount = 0;
    const merged = [...QUESTIONS];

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
    statusBox.innerHTML = `✅ <strong>Success!</strong> Updated: <strong>${updatedCount}</strong> | New Added: <strong>${addedCount}</strong><br>New Total: <strong>${merged.length} Questions</strong>. Upload the downloaded <code>questions.js</code> to GitHub <code>data/</code> folder.`;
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

function renderSaved() {
  const items = QUESTIONS.filter(q => savedIds.includes(q.id));
  const box = document.getElementById('saved-list');
  if (!items.length) { box.innerHTML = '<p style="color:var(--muted); font-size:13px;">No saved questions yet.</p>'; return; }
  box.innerHTML = items.map(q => `<div class="sol-card"><div style="font-size:14px; font-weight:600; margin-bottom:6px;">${getDualHtml(q.q)}</div><div style="font-size:12px; color:var(--green);">Answer: ${getOpts(q.options)[q.correct]}</div></div>`).join('');
}

function openReportModal() {
  const q = activeQs[curIdx];
  document.getElementById('rep-q-preview').innerHTML = `<strong>ID: ${q.id}</strong><br>${getTxt(q.q)}`;
  document.getElementById('report-modal').classList.add('open');
}
function closeReportModal() { document.getElementById('report-modal').classList.remove('open'); }
function selectRepType(t, btn) { selectedReportIssue = t; document.querySelectorAll('#rep-type-group .cfg-pill').forEach(p => p.classList.remove('active')); btn.classList.add('active'); }
function submitReport(m) {
  const q = activeQs[curIdx];
  const note = document.getElementById('rep-custom-note').value.trim();
  const msg = `🚩 StudyHub Report\nID: ${q.id}\nIssue: ${selectedReportIssue}\nQ: ${getTxt(q.q)}${note ? `\nNote: ${note}` : ''}`;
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
