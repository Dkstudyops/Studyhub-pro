# StudyHub Pro — Master Project Context & Editorial Playbook

> **Purpose of this file:** Hand this file (along with ONLY the 1–2 specific target code files you want edited) to any AI assistant or new chat session so it immediately understands the full architecture, constraints, editorial standards, and working style of `Studyhub-pro` without needing prior chat history.

---

## 1. Project Overview
- **Repository:** `Dkstudyops/Studyhub-pro`
- **Live Portal (GitHub Pages):** `https://dkstudyops.github.io/Studyhub-pro/`
- **Core Purpose:** Browser-based bilingual (English + Hindi) CBT Mock-Test & PYQ Revision Platform for Indian competitive exams — primarily **BPSC** (Combined, TRE 1.0–4.0, AEDO, ASO, CDPO, BAO), **BSSC** (Inter-Level, CGL/ASO), **SSC** (CGL, CHSL), **RRB** (NTPC, Group D, ALP), and **CDS/NDA**.
- **Automation Goal:** Fully automated, ₹0 (Free-Tier) PDF-to-360°-Enriched-Mock-Test pipeline running on GitHub Actions using **Gemini API (Free Tier)** + **Tavily Search API (Free Tier)**.

---

## 2. User Working Style & Strict AI Collaboration Rules (READ FIRST)
1. **Mobile-First GitHub Workflow (CRITICAL):** The project owner edits files directly on `github.com` from an Android mobile browser (no laptop/local IDE).
   - **ALWAYS output the COMPLETE, ready-to-paste full file** whenever modifying code (`scripts/*.py`, `.github/workflows/*.yml`, `index.html`, `js/app.js`, etc.).
   - **NEVER** give partial snippets, diff patches, or instructions like *"go to line 240 and replace these 10 lines"*.
2. **Sample / Plan Before Big Code Changes:** Before modifying explanation prompts, UI layouts, or pipeline behavior, show a brief plan or a concrete formatted sample output first and confirm before generating the full code file.
3. **Communication Language:** Reply in clear, natural Hindi (Devanagari when requested) or matching Hinglish. Direct, grounded peer tone — zero robotic intros or filler.
4. **Strict Red Lines (DO NOT BREAK):**
   - **Do NOT alter active Gemini model names** unless explicitly asked:
     - `HIGH_MODELS`: `["gemini-4-hydrogen", "gemini-helium", "gemini-3.8-flash", "gemini-3.6-flash"]`
     - `LITE_MODELS`: `["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]`
   - **Do NOT re-enable Gemini's built-in `google_search` grounding tool:** Free-Tier quota for Gemini Google Search grounding is `0` (causes 429 `RESOURCE_EXHAUSTED`). Live search MUST go through **Tavily API** (`TAVILY_API_KEY`).
   - **Do NOT remove `git pull --rebase --autostash origin main`** before `git push origin main` in workflow files (prevents `fetch first` push rejections if the user commits another file during a 20-minute workflow run).
   - **Do NOT manually edit or overwrite `data/*.js`, `raw_pdfs/`, or `done_pdfs/`** during code tasks.
   - **Never leak answer spoilers in quiz UI:** Option texts and question stems must NEVER contain tags like `[BPSC Starred (*) — Flawed Options]`, `(*)`, or `[त्रुटिपूर्ण विकल्प]`.

---

## 3. Repository Structure & File Map
- **Frontend (Static SPA):**
  - `index.html`, `css/`, `js/app.js` (and config/helper JS files)
  - Features: Multi-board exam navigation (BPSC, BSSC, SSC, RRB), Subject → Sub-Subject → Topic drill-down, EN/HI bilingual toggle, configurable negative marking, CBT mock interface, and client-side Answer Key Marks Calculator.
- **Sharded Question Bank (`data/`):**
  - Questions are stored across sharded `data/*.js` files (migrated from legacy monolithic `questions.js`).
  - Managed via `scripts/data_store.py` (`load_all_questions`, `save_all_questions`, `migrate_if_needed`, `infer_sub_subject`).
- **PDF Queues & State Tracking:**
  - `raw_pdfs/` — Drop new PDFs here (pushing a `.pdf` auto-triggers `auto_agent.yml`).
  - `done_pdfs/` — Finished PDFs are moved here automatically.
  - `scripts/progress.json` — Tracks page-by-page extraction progress & continuation context (`last_subject`, `last_sub_subject`, `last_topic`).
  - `scripts/enrich_progress.json` — Tracks `enriched_ids` and `dynamic_refreshed_ids`.
- **Core Pipeline Scripts:**
  - `scripts/agent.py` — **Agent 1:** Sliding-Window Precision PDF Extractor.
  - `scripts/enrich.py` — **Agent 2:** 360° Deep Mentor Auto-Enricher with Smart Routing & Tavily Live Search.
- **GitHub Actions Workflows:**
  - `.github/workflows/auto_agent.yml` — `StudyHub Auto-Pipeline (Agent 1 + Agent 2)` (triggers on `raw_pdfs/*.pdf` push or manual dispatch).
  - `.github/workflows/enrich.yml` — `StudyHub 360° Auto-Enricher` (manual dispatch for enriching pending or dynamic questions).
- **GitHub Secrets Required:**
  - `GEMINI_API_KEY` (Google AI Studio Free Tier)
  - `TAVILY_API_KEY` (Tavily Free Tier — 1,000 searches/month, renews monthly; 0 Gemini calls spent on search)

---

## 4. Agent 1 (`scripts/agent.py`) — Extraction Rules
- **Sliding-Window 2-Page Extraction (0 extra API calls):**
  - Page 1 is sent alone. From Page 2 onward, every call sends a 2-page mini-PDF: `[Page N-1 (Reference Only), Page N (Target)]`.
  - Any question starting near the bottom of Page N-1 and finishing at the top of Page N is stitched into one intact MCQ. Questions cut off at the bottom of Page N are left for Page N+1.
  - ID-safe text deduplication skips accidental echoes from Page N-1 while preserving original IDs and already-enriched questions.
- **100% Zero-Skip Policy:** Extract EVERY complete MCQ regardless of exam year (including 1990s/2000s/pre-2020 questions, older budgets, awards, or surveys). Never skip questions based on year.
- **Clean Formatting:**
  - Never duplicate `(a)... (b)... (c)... (d)...` options inside `q.en` / `q.hi`.
  - Separate numbered statements, Assertion-Reason, and Match List-I / List-II pairs cleanly using `<br>`.
  - Strip all starred/disputed spoiler tags from options; for `उत्तर-(*)` flawed/multi-correct questions, append a clean 5th option (`None of the above` / `More than one of the above`), set `correct = 4`, `isStarred = true`, and explain the commission dispute in `bookExplanation`.
- **Exam & Subject Taxonomy:**
  - Normalize exam names without dots (`B.P.S.C.` → `BPSC`, `TRE-1/2/3/4` → `BPSC TRE 1.0`–`4.0`).
  - Allowed `subject` values & required `subSubject` splits:
    - `Science` → `Physics`, `Chemistry`, `Biology`, `Space & Tech`
    - `History` → `Ancient`, `Medieval`, `Modern`
    - `Geography` → `Indian`, `World`, `Physical & Env`
    - Others (`subSubject = ""`): `Polity`, `Economy`, `Current Affairs`, `English Language`, `Hindi Language`
- **Model Tier & Guards:** Runs on `LITE_MODELS` by default in `smart_route` (15 pages/run, 20-min global guard) to save 100% High-Tier quota for Agent 2.

---

## 5. Agent 2 (`scripts/enrich.py`) — Smart Routing, Modes & Tavily Search
- **Zero-Call Local Smart Routing (`is_deep_analytical` + `is_dynamic_data_question`):**
  - **Deep / Analytical / Dynamic Qs** (dynamic surveys/stats, numbered statements, Assertion-Reason, Match/Chronology, negative traps, starred disputes, Hard difficulty, long stems >=165 chars, conceptual Polity/Economy terms) → **HIGH-TIER ONLY** (`4 Qs/call`, 12.5s sleep, 135s timeout; never downgraded to Lite in `smart_route` or `deep_high_only`).
  - **Standard Factual Qs** → **LITE-TIER** (`1 Q/call`, 3.2s sleep, 90s timeout, full 360° Quality Gate + 1 automatic retry with rejection feedback).
- **7 Active Modes (4 Primary + 3 Backup):**
  - `smart_route` *(default)*: Phase 1 High (capped at 8.5m or 4 busy hits if Std Qs wait) → Phase 2 Lite.
  - `deep_high_only`: Full 20-min window strictly for Deep/Dynamic Qs on High-Tier.
  - `std_lite_only`: Full 20-min window strictly for Standard Factual Qs on Lite-Tier (0 High & 0 Tavily calls).
  - `refresh_dynamic_data`: High-Tier + Tavily Live Search ONLY on time-sensitive dynamic Qs filtered by `subject_filter` (`Geography`, `Polity`, `Economy`, etc.); static Qs untouched.
  - Backup modes: `auto_hybrid` (High → Lite fallback), `full_power` (all on High), `lite_micro` (all on Lite; **Tavily Live Search IS active** on dynamic Qs).
- **Selective Live Web Search (Tavily) + Built-In Benchmarks:**
  - Triggered ONLY when `is_dynamic_data_question(q)` is true (coastline, census, ISFR forest report, mineral/crop rankings, Ramsar/tiger reserves, constitutional amendments, SC judges, Finance Commission, RBI/economy metrics). `History` always returns `False` (0 Tavily calls).
  - Paired with `VERIFIED_INDIA_BENCHMARKS` inside `enrich.py` (April 2025 NHO/SoI coastline `11,098.81 km`, final Census 2011 India & Bihar figures, 28 States + 8 UTs, 106th Amendment, 34 SC judges, 16th Finance Commission).

---

## 6. 360° Deep Mentor Editorial & Quality Gate Standards (`validate_360_quality`)
Every non-language question is upgraded into 4 bilingual HTML boxes (`en` + natural Devanagari `hi`): `whyCorrect`, `whyWrong`, `keyTakeaway`, `didYouKnow`.

- **HTML & Symbols:** Use ONLY `<b>`, `<i>`, `<br>` and clean Unicode (`×`, `÷`, `→`, `²`, `₂`, `SO₂`, `°C`). NEVER use Markdown `**` or raw LaTeX (`$`, `\frac`, `\times`).
- **Published Third-Person Editorial Voice (STRICTLY ENFORCED BY REGEX):**
  - Solutions must read like a published, authoritative mock-test solution book — **NEVER** like a chatbot replying to a user.
  - **BANNED robotic bullet labels:** `Direct Answer:`, `Direct Answer & Latest Data:`, `Then vs Now Clarity:`, `Exam Impact:`. Always use natural topic/term headings.
  - **BANNED chatbot meta-talk:** *"giving you a clean chronology chain"*, *"helps you easily remember"*, *"in a single story"*, *"इस तरह एक ही कहानी में... याद हो जाती है"*. Present facts, stories, and chains (`1739 → 1747 → 1813 → 1849`) directly.
- **Box-by-Box Contract:**
  1. **`whyCorrect`:** 2–3 clean bullets (`>=240` chars EN, `>=200` chars HI). Define core technical/statistical terms upfront in simple language so a first-time aspirant never has to leave the app to search Google. For dynamic Qs, lead with latest verified official data (without clutter) and note the earlier exam-year figure cleanly.
  2. **`whyWrong`:** **EVERY wrong option MUST get its own separate `<br>` bullet** (`• <b>Option A (Name):</b> ...` / `• <b>विकल्प A (नाम):</b> ...`), including meta-options (`None of the above`, `More than one of the above`). Never skip or merge options.
  3. **`keyTakeaway`:** Strictly 3 sections in exact order with clean plain HTML bold headings (NO flashy emojis, NO `Next Exam Twist` / `अगला संभावित सवाल`):
     - `<b>360° Revision Capsule:</b>` / `<b>360° रिवीज़न कैप्सूल:</b>`
     - `<b>Confusion Killer:</b>` / `<b>कन्फ़्यूज़न किलर:</b>`
     - `<b>Examiner's Trap Zone:</b>` / `<b>एग्ज़ामिनर ट्रैप ज़ोन:</b>` — 1–2 genuine recurring PYQ traps formatted with `<b>Trap 1: ...</b> [BPSC / relevant exams]`, `<b>Myth:</b>` (`<b>भ्रम:</b>`), and `<b>Reality:</b>` (`<b>सत्य:</b>`). Never fabricate fake exam years or shifts.
  4. **`didYouKnow`:** Exam-relevant, authentic, third-person voice (no kiddie trivia).

### Subject-Specific History Editorial Rule (`subject == "History"`)
- **`whyCorrect`:** Natural connected narrative flow — **Background / Cause → Main Event (Date, Ruler/Leader, Place) → Historical Outcome / Turning Point**.
- **`keyTakeaway`:** Include crisp chronology chains (`Event A (Year) → Event B (Year) → Event C (Year)`) and Bihar/BPSC linkages where relevant.
- **`didYouKnow` (Quality-Gate Enforced):**
  - **Minimum 2 (ideally 2–3) distinct `•` bullets separated by `<br>`** (`>=170` chars EN, `>=140` chars HI).
  - **Strict 3-Level Era Lock:** (1) Exact event/ruler/artifact → (2) Same chapter/dynasty/movement → (3) Strictly the **same period** (`Ancient` stays Ancient, `Medieval` stays Medieval, `Modern` stays Modern). Never mix eras.
  - **Pre-History / IVC / Early Ancient Rule:** Never invent folklore; use authentic **archaeological discovery stories** (e.g., 1856 Lahore–Multan railway bricks at Harappa), **ancient engineering/material insights** (e.g., gypsum + bitumen waterproofing in Great Bath), or **decipherment/myth-busting archaeological facts**.
  - **Classical Ancient / Medieval / Modern Rule:** Use 2–3 documented historical inside stories, diplomatic twists, or popular misconception-busters that naturally anchor dates, names, and chronology.

---

## 7. Quick Checklist for Updating This File
Whenever a major new feature, workflow, or editorial rule is added in any chat, ask the AI at the end of that session:
> *"Update `PROJECT_CONTEXT.md` with today's changes and give me the complete updated file."*
