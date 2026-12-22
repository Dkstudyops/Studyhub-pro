import io
import json
import os
import re
import shutil
import time
from pathlib import Path
from pydantic import BaseModel
from pypdf import PdfReader, PdfWriter
from google import genai
from google.genai import types

# ================= CONFIGURATION =================
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "raw_pdfs"
DONE_DIR = ROOT / "done_pdfs"
QUESTIONS_FILE = ROOT / "data" / "questions.js"
PROGRESS_FILE = ROOT / "scripts" / "progress.json"

PAGES_PER_CHUNK = 1       # 1 page per chunk (best accuracy for 2-column Question Banks)
MAX_CHUNKS_PER_RUN = 18   # Up to ~18 pages (~140 Qs) per run; auto-resumes smoothly
MAX_RUN_SECONDS = 1380    # 23-min safety guard so GitHub's 30-min timeout never kills a commit
SLEEP_BETWEEN_CALLS = 4   # Short polite gap between calls

ALLOWED_SUBJECTS = [
    "History",
    "Polity",
    "Science",
    "Geography",
    "Economy",
    "Current Affairs",
    "English Language",
    "Hindi Language",
]

TRIAL_PREFIXES_TO_CLEAN = ("bssc_trial_",)


# ================= STRICT OUTPUT SCHEMA =================
class BilingualText(BaseModel):
    en: str
    hi: str


class BilingualOptions(BaseModel):
    en: list[str]
    hi: list[str]


class QuestionItem(BaseModel):
    qNum: str
    examName: str
    year: str
    date: str
    stage: str
    shift: str
    subject: str
    subSubject: str
    topic: str
    difficulty: str
    q: BilingualText
    options: BilingualOptions
    correct: int
    whyCorrect: BilingualText
    whyWrong: BilingualText
    keyTakeaway: BilingualText
    didYouKnow: BilingualText


# ================= AUTO-MODEL QUOTA SWITCHER =================
class ModelSwitcher:
    def __init__(self, api_key: str):
        key = api_key.strip()
        if not key:
            raise ValueError("GEMINI_API_KEY secret is empty!")

        self.client = genai.Client(api_key=key)
        self.models = self._discover_models()
        self.dead_models = set()
        self.exhausted_models = set()
        self.cooldown_until = {}
        self.quota_hits = {}
        self.active_model = self.models[0]
        print(f"🚀 Model Switcher Pool ({len(self.models)} models): {self.models}")

    def _discover_models(self) -> list[str]:
        discovered = []
        skip_keywords = (
            "embedding", "tts", "audio", "image", "veo", "robotics",
            "computer-use", "live", "native", "banana", "omni",
            "argon", "carbon", "hydrogen", "neon", "helium", "gemma", "learnlm",
        )
        try:
            for m in self.client.models.list():
                name = (getattr(m, "name", "") or "").replace("models/", "").strip()
                actions = [str(a).lower() for a in (getattr(m, "supported_actions", None) or [])]
                if actions and not any("generatecontent" in a for a in actions):
                    continue
                low = name.lower()
                if not low.startswith("gemini-"):
                    continue
                if any(bad in low for bad in skip_keywords):
                    continue
                discovered.append(name)
        except Exception as e:
            print(f"⚠️ Could not list models dynamically: {str(e)[:160]}")

        def model_rank(m_name: str):
            low = m_name.lower()
            ver_match = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
            ver = float(ver_match.group(1)) if ver_match else 0.0
            is_preview = 1 if ("preview" in low or "exp" in low) else 0
            if "flash" in low and "lite" not in low:
                tier = 0
            elif "flash-lite" in low:
                tier = 1
            elif "pro" in low:
                tier = 2
            else:
                tier = 3
            return (tier, is_preview, -ver)

        discovered.sort(key=model_rank)

        fallback_models = [
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-2.5-pro",
        ]
        pool = []
        for m in discovered + fallback_models:
            if m not in pool:
                pool.append(m)
        return pool

    def _pick_next_model(self):
        now = time.time()
        candidates = [
            m for m in self.models
            if m not in self.dead_models and m not in self.exhausted_models
        ]
        if not candidates:
            return None, 0

        if self.active_model in candidates and self.cooldown_until.get(self.active_model, 0) <= now:
            return self.active_model, 0

        for m in candidates:
            if self.cooldown_until.get(m, 0) <= now:
                return m, 0

        soonest = min(candidates, key=lambda m: self.cooldown_until.get(m, 0))
        wait_sec = max(1, int(self.cooldown_until.get(soonest, now) - now) + 1)
        return soonest, wait_sec

    def generate_structured(self, contents, temperature: float) -> list:
        attempts = 0
        max_attempts = max(12, len(self.models) * 2)

        while attempts < max_attempts:
            model_name, wait_sec = self._pick_next_model()
            if not model_name:
                raise TimeoutError("ALL_MODELS_QUOTA_REACHED")

            if wait_sec > 0:
                if wait_sec > 75:
                    raise TimeoutError("ALL_MODELS_QUOTA_REACHED")
                print(f"⏳ All active models cooling down. Waiting {wait_sec}s for {model_name}...")
                time.sleep(wait_sec)

            if model_name != self.active_model:
                print(f"🔄 Switching model: {self.active_model} → {model_name}")
                self.active_model = model_name

            attempts += 1
            try:
                resp = self.client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=list[QuestionItem],
                        temperature=temperature,
                        max_output_tokens=65536,
                    ),
                )
                self.quota_hits[model_name] = 0
                if resp.parsed:
                    return [item.model_dump() for item in resp.parsed]
                return parse_json_array(resp.text or "")

            except Exception as e:
                msg = str(e).lower()
                short_err = str(e).replace("\n", " ")[:180]

                if any(k in msg for k in ("404", "not_found", "no longer available", "403", "permission_denied", "not supported")):
                    print(f"🚫 Dropping unavailable model {model_name}: {short_err}")
                    self.dead_models.add(model_name)
                elif any(k in msg for k in ("429", "quota", "resource_exhausted", "rate limit")):
                    hits = self.quota_hits.get(model_name, 0) + 1
                    self.quota_hits[model_name] = hits
                    if hits >= 2 or "per day" in msg or "daily" in msg:
                        print(f"🛑 Quota exhausted on {model_name}; switching to next bucket.")
                        self.exhausted_models.add(model_name)
                    else:
                        print(f"⏳ Rate limit (429) on {model_name}; cooling 65s & switching...")
                        self.cooldown_until[model_name] = time.time() + 65
                elif any(k in msg for k in ("503", "unavailable", "overloaded", "500", "internal", "deadline")):
                    print(f"⚠️ Server busy ({model_name}): {short_err} — switching model...")
                    self.cooldown_until[model_name] = time.time() + 45
                else:
                    print(f"⚠️ Unexpected error on {model_name}: {short_err}")
                    self.cooldown_until[model_name] = time.time() + 30
                    if attempts >= 4:
                        raise

        raise TimeoutError("ALL_MODELS_QUOTA_REACHED")


# ================= HELPERS =================
def detect_exam_meta(filename: str):
    up = filename.upper()
    year_match = re.search(r"(19\d{2}|20\d{2})", filename)
    year = year_match.group(1) if year_match else ""

    if "TRE" in up:
        exam = "BPSC TRE"
    elif "AEDO" in up:
        exam = "BPSC AEDO"
    elif "ASO" in up:
        exam = "BPSC ASO"
    elif "BSSC" in up:
        exam = "BSSC"
    elif "BPSC" in up:
        exam = "BPSC"
    elif "CHSL" in up:
        exam = "SSC CHSL"
    elif "CGL" in up or "SSC" in up:
        exam = "SSC CGL"
    elif "GROUP" in up:
        exam = "RRB Group D"
    elif "NTPC" in up or "RRB" in up:
        exam = "RRB NTPC"
    else:
        exam = "BPSC"

    slug = re.sub(r"[^a-z0-9]+", "_", Path(filename).stem.lower()).strip("_")
    return exam, year, slug


def normalize_exam_name(raw_exam: str, fallback_exam: str, raw_date: str = "", raw_year: str = "") -> str:
    txt = re.sub(r"\s+", " ", (raw_exam or "")).strip()
    if not txt:
        txt = fallback_exam

    txt = re.sub(r"\bB\.?\s*P\.?\s*S\.?\s*C\.?\b", "BPSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bB\.?\s*S\.?\s*S\.?\s*C\.?\b", "BSSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bB\.?\s*A\.?\s*O\.?\b", "BAO", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bC\.?\s*D\.?\s*P\.?\s*O\.?\b", "CDPO", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bS\.?\s*S\.?\s*C\.?\b", "SSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bR\.?\s*R\.?\s*B\.?\b", "RRB", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s+", " ", txt).strip()

    low = txt.lower()
    date_ctx = f"{low} {(raw_date or '').lower()} {(raw_year or '').lower()}"

    if any(k in low for k in ("tre", "teacher", "headmaster")):
        if any(k in low for k in ("tre-4", "tre 4", "4.0")):
            return "BPSC TRE 4.0"
        if any(k in low for k in ("tre-3", "tre 3", "3.0")) or "2024" in date_ctx:
            return "BPSC TRE 3.0"
        if any(k in low for k in ("tre-2", "tre 2", "2.0")) or ".12.2023" in date_ctx or "dec 2023" in date_ctx or "december 2023" in date_ctx:
            return "BPSC TRE 2.0"
        if any(k in low for k in ("tre-1", "tre 1", "1.0")) or ".08.2023" in date_ctx or "aug 2023" in date_ctx or "august 2023" in date_ctx:
            return "BPSC TRE 1.0"
        return "BPSC TRE"

    txt = re.sub(r"\(\s*Pre\s*\)", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bPre\b", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\b(19\d{2}|20\d{2})(-\d{2})?\b", "", txt)
    txt = re.sub(r"[()]+", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" -,:;")
    return txt or fallback_exam


def extract_clean_year(raw_year: str, raw_date: str, raw_exam: str, fallback_year: str) -> str:
    for candidate in (raw_year, raw_date, raw_exam, fallback_year):
        m = re.search(r"(19\d{2}|20\d{2})", str(candidate or ""))
        if m:
            return m.group(1)
    return ""


def format_rich_html(text: str) -> str:
    if not text:
        return ""
    s = str(text).strip()
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"\n{2,}", "<br>", s)
    s = s.replace("\n", "<br>")
    s = re.sub(r"(<br>\s*){3,}", "<br><br>", s)
    return s.strip()


def format_bilingual_rich(obj) -> dict:
    if isinstance(obj, dict):
        return {
            "en": format_rich_html(obj.get("en") or obj.get("hi") or ""),
            "hi": format_rich_html(obj.get("hi") or obj.get("en") or ""),
        }
    cleaned = format_rich_html(str(obj or ""))
    return {"en": cleaned, "hi": cleaned}


def extract_pdf_chunk_bytes(pdf_path: Path, start_page: int, end_page: int) -> bytes:
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    for p in range(start_page, min(end_page, len(reader.pages))):
        writer.add_page(reader.pages[p])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def parse_json_array(raw_text: str) -> list:
    txt = (raw_text or "").strip()
    txt = re.sub(r"^```(?:json|javascript)?\s*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s*```$", "", txt)

    start = txt.find("[")
    end = txt.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(txt[start : end + 1])
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass

    decoder = json.JSONDecoder()
    salvaged = []
    idx = 0
    while idx < len(txt):
        brace = txt.find("{", idx)
        if brace == -1:
            break
        try:
            obj, next_idx = decoder.raw_decode(txt, brace)
            if isinstance(obj, dict) and "q" in obj and "options" in obj:
                salvaged.append(obj)
            idx = next_idx
        except json.JSONDecodeError:
            idx = brace + 1
    return salvaged


def load_master_questions() -> list:
    if not QUESTIONS_FILE.exists():
        return []
    raw = QUESTIONS_FILE.read_text(encoding="utf-8").strip()
    raw = re.sub(r"^[\s\S]*?window\.MASTER_QUESTIONS\s*=\s*", "", raw)
    raw = re.sub(r";\s*$", "", raw).strip()
    if not raw:
        return []
    return json.loads(raw)


def save_master_questions(questions: list):
    QUESTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    output = f"window.MASTER_QUESTIONS = {json.dumps(questions, ensure_ascii=False, indent=2)};\n"
    QUESTIONS_FILE.write_text(output, encoding="utf-8")


def load_progress() -> dict:
    if not PROGRESS_FILE.exists():
        return {}
    try:
        return json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_progress(prog: dict):
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(json.dumps(prog, ensure_ascii=False, indent=2), encoding="utf-8")


def get_pdf_state(progress: dict, fname: str) -> dict:
    val = progress.get(fname, 0)
    if isinstance(val, dict):
        return {
            "page": int(val.get("page", 0)),
            "last_subject": str(val.get("last_subject", "")),
            "last_sub_subject": str(val.get("last_sub_subject", "")),
            "last_topic": str(val.get("last_topic", "")),
        }
    return {"page": int(val or 0), "last_subject": "", "last_sub_subject": "", "last_topic": ""}


def get_existing_topics_by_subject(master: list) -> dict:
    by_sub = {}
    for q in master:
        sub = str(q.get("subject") or "").strip()
        top = str(q.get("topic") or "").strip()
        if sub and top and top.lower() != "general":
            by_sub.setdefault(sub, set()).add(top)
    return {k: sorted(v)[:45] for k, v in by_sub.items()}


def clean_trial_entries(master: list, progress: dict) -> bool:
    changed = False
    before = len(master)
    cleaned = [
        q
        for q in master
        if not any(str(q.get("id", "")).lower().startswith(p) for p in TRIAL_PREFIXES_TO_CLEAN)
    ]
    removed = before - len(cleaned)
    if removed > 0:
        master[:] = cleaned
        save_master_questions(master)
        print(f"🧹 Cleaned {removed} trial questions. Master Bank: {len(master)} Questions")
        changed = True

    stale_keys = [k for k in list(progress.keys()) if "trial" in k.lower()]
    if stale_keys:
        for k in stale_keys:
            progress.pop(k, None)
        save_progress(progress)
        changed = True

    return changed


def sanitize_and_merge(
    master: list,
    new_items: list,
    fallback_exam: str,
    fallback_year: str,
    slug: str,
    page_tag: int,
) -> tuple:
    id_to_idx = {q.get("id"): i for i, q in enumerate(master) if q.get("id")}
    text_to_idx = {}
    for i, q in enumerate(master):
        q_txt = q.get("q", {})
        key = (q_txt if isinstance(q_txt, str) else (q_txt.get("en") or q_txt.get("hi") or "")).strip().lower()
        if key:
            text_to_idx[key] = i

    added, updated = 0, 0
    for seq, item in enumerate(new_items, start=1):
        if not isinstance(item, dict):
            continue
        q_obj = item.get("q")
        opts = item.get("options")
        if not q_obj or not opts:
            continue

        en_opts = opts.get("en", []) if isinstance(opts, dict) else (opts if isinstance(opts, list) else [])
        hi_opts = opts.get("hi", []) if isinstance(opts, dict) else en_opts
        if len(en_opts) < 4:
            continue
        if len(hi_opts) != len(en_opts):
            hi_opts = en_opts

        correct = item.get("correct", 0)
        if not isinstance(correct, int) or correct < 0 or correct >= len(en_opts):
            continue

        subj = str(item.get("subject", "Science")).strip()
        if subj not in ALLOWED_SUBJECTS:
            low = subj.lower()
            if "hist" in low:
                subj = "History"
            elif "pol" in low or "const" in low:
                subj = "Polity"
            elif "geo" in low or "env" in low:
                subj = "Geography"
            elif "eco" in low:
                subj = "Economy"
            elif "curr" in low or "gk" in low:
                subj = "Current Affairs"
            elif "eng" in low:
                subj = "English Language"
            elif "hin" in low:
                subj = "Hindi Language"
            else:
                subj = "Science"

        raw_exam = str(item.get("examName") or fallback_exam).strip()
        raw_date = str(item.get("date") or "").strip()
        raw_year = str(item.get("year") or "").strip()

        clean_exam = normalize_exam_name(raw_exam, fallback_exam, raw_date, raw_year)
        clean_year = extract_clean_year(raw_year, raw_date, raw_exam, fallback_year)
        clean_date = raw_date or clean_year
        clean_stage = str(item.get("stage") or "").strip()
        clean_shift = str(item.get("shift") or "").strip()

        q_num = re.sub(r"[^0-9a-zA-Z]+", "", str(item.get("qNum", seq))) or str(seq)
        q_id = f"{slug}_p{page_tag}_{seq}_{q_num}"

        clean_q = {
            "id": q_id,
            "subject": subj,
            "topic": str(item.get("topic") or "General").strip(),
            "source": {
                "exam": clean_exam,
                "stage": clean_stage,
                "date": clean_date,
                "shift": clean_shift,
            },
            "exams": [clean_exam],
            "stage": clean_stage,
            "difficulty": item.get("difficulty") if item.get("difficulty") in ("Easy", "Moderate", "Hard") else "Moderate",
            "year": clean_year,
            "shift": clean_shift,
            "q": {
                "en": str(q_obj.get("en") or q_obj.get("hi") or "").strip(),
                "hi": str(q_obj.get("hi") or q_obj.get("en") or "").strip(),
            },
            "options": {"en": [str(x).strip() for x in en_opts], "hi": [str(x).strip() for x in hi_opts]},
            "correct": correct,
            "whyCorrect": format_bilingual_rich(item.get("whyCorrect")),
            "whyWrong": format_bilingual_rich(item.get("whyWrong")),
            "keyTakeaway": format_bilingual_rich(item.get("keyTakeaway")),
            "didYouKnow": format_bilingual_rich(item.get("didYouKnow")),
        }
        if subj == "Science" and item.get("subSubject"):
            clean_q["subSubject"] = str(item["subSubject"]).strip()

        dedupe_key = clean_q["q"]["en"].strip().lower()
        if q_id in id_to_idx:
            master[id_to_idx[q_id]] = clean_q
            updated += 1
        elif dedupe_key in text_to_idx:
            master[text_to_idx[dedupe_key]] = clean_q
            updated += 1
        else:
            id_to_idx[q_id] = len(master)
            text_to_idx[dedupe_key] = len(master)
            master.append(clean_q)
            added += 1

    return added, updated


# ================= AGENT 1: AUTONOMOUS READER + SUBJECT-ADAPTIVE TOPPER WRITER =================
def run_agent_1_extract(
    switcher: ModelSwitcher,
    pdf_bytes: bytes,
    fallback_exam: str,
    fallback_year: str,
    last_subject: str = "",
    last_sub_subject: str = "",
    last_topic: str = "",
    existing_topics: dict | None = None,
) -> list:
    carry_note = ""
    if last_subject or last_sub_subject or last_topic:
        carry_note = (
            f"\nCONTINUATION CONTEXT FROM PREVIOUS PAGE: "
            f"Previous subject = '{last_subject}', subSubject = '{last_sub_subject}', topic = '{last_topic}'. "
            f"Use this ONLY as a hint if this page continues the exact same chapter without a new heading. "
            f"ALWAYS verify from each question's actual content and switch immediately whenever a new subject, subSubject (e.g., Physics -> Chemistry -> Biology), or chapter starts!\n"
        )

    topics_note = ""
    if existing_topics:
        topics_note = (
            f"\nEXISTING MASTER TOPIC NAMES IN DATABASE (REUSE EXACTLY WHENEVER A QUESTION FITS — DO NOT INVENT SYNONYMS like 'Laws of Motion' if 'Mechanics' already exists):\n"
            f"{json.dumps(existing_topics, ensure_ascii=False)}\n"
        )

    prompt = f"""You are Agent 1 (Autonomous Senior Competitive Exam Mentor & PYQ Strategist) for BPSC, SSC, RRB, CDS, NDA & State PCS (Default commission: {fallback_exam}).
Read ALL complete MCQs on this PDF page (2-column layout: read left column top-to-bottom, then right column top-to-bottom).
The PDF may contain MIXED subjects (e.g., History, Polity, Physics, Chemistry, Biology, Geography, Economy) and may start mid-chapter without a heading. You MUST autonomously classify every single question accurately from its content!
{carry_note}{topics_note}
STRICT EXTRACTION & TOPPER-GRADE QUALITY RULES:
1. ZERO-SKIP RULE: Extract EVERY complete MCQ on this page. Ignore ONLY orphan explanation text at the top of a column left over from the previous page.
2. STARRED (*) & DISPUTED QUESTIONS — NEVER SKIP:
   - If marked `उत्तर-(*)` because all 4 printed options are wrong/incomplete, keep the 4 options and append a 5th option:
     en: "None of the above [BPSC Starred (*) — Flawed Options]"
     hi: "उपर्युक्त में से कोई नहीं [BPSC स्टार-चिह्नित (*) — त्रुटिपूर्ण विकल्प]"
     Set `correct = 4`, and clearly state the true answer AND why the commission's options were flawed.
   - If marked `उत्तर-(*)` because multiple printed options are right (and no "More than one" option exists), append a 5th option:
     en: "More than one of the above [BPSC Starred (*)]"
     hi: "उपर्युक्त में से एक से अधिक [BPSC स्टार-चिह्नित (*)]"
     Set `correct = 4`.
   - If marked with dual answers like `(b) & (d)` where the official key accepted one, set `correct` to the commission's official answer and explain both valid options clearly.
3. EXACT EXAM & YEAR TAGGING (NO DOTS):
   - Always write `BPSC` (never `B.P.S.C.`), `64th BPSC`, `71st BPSC`, `BPSC CDPO`, `BPSC BAO`, etc.
   - Normalize Teacher exams cleanly:
     * `TRE-3` / July 2024 -> `BPSC TRE 3.0`, year `2024`
     * `TRE-4` -> `BPSC TRE 4.0`
     * `Teacher`/`Headmaster` in Aug 2023 -> `BPSC TRE 1.0`, year `2023`
     * `Teacher`/`Headmaster` in Dec 2023 -> `BPSC TRE 2.0`, year `2023`
   - Put exact stage/class in `stage`, exact date (if printed) in `date`, and 4-digit year in `year` (fallback: "{fallback_year}").
4. SUBJECT-ADAPTIVE TOPPER 4-BOX FORMAT (STRICTLY EXAM-LEVEL & PYQ-DRIVEN):
   Use ONLY clean HTML `<b>...</b>` and `<br>` (NEVER markdown `**`, NEVER copy "उपर्युक्त प्रश्न की व्याख्या देखें"). Every box must be standalone and bilingual (`en` & `hi`). Zero childish/irrelevant GK trivia — every extra fact must be a genuine competitive-exam PYQ fact!
   Adapt your depth to each question's subject naturally:
   - **Science:** Define any core technical term first (e.g., Enthalpy, Entropy, Dispersion, Osmosis) in 1 crisp exam-level line -> exact principle/formula/order -> exam application.
   - **History:** Exact chronology/year -> cause-effect, key personalities/treaties/sessions/books -> authentic historical backstory in `didYouKnow`.
   - **Polity:** Exact Article/Schedule/Amendment/Committee/SC judgment -> Constitutional Assembly/political backstory in `didYouKnow`.
   - **Geography:** Location/map anchor -> physical process/climate/resource mechanism -> India/Bihar PYQ linkage.
   - **Economy:** Crisp definition of any economic term (e.g., Fiscal Deficit, Stagflation, Repo Rate) -> RBI/Budget/Committee PYQ linkage -> real Indian economy context.

   BOX-BY-BOX BLUEPRINT:
   - `whyCorrect`: 2-3 crisp `•` bullets (`• ...<br>• ...`).
     * Bullet 1: If the question involves a technical/academic term, define it crisply in 1 line (`• <b>Concept:</b> ...` / `• <b>अवधारणा:</b> ...`) and state why the correct option wins.
     * Bullet 2-3: Exact formula, order/trend, Article/year, or numerical derivation (zero repetitive prose).
   - `whyWrong`: Option-to-PYQ Mining! For EACH wrong option, explain why it is wrong AND state the exact PYQ fact/identity associated with that option so 1 question builds 4 PYQs.
   - `keyTakeaway`: High-yield competitive micro-cards (use EXACT labels below so the app renders colored callout cards!):
     * `• <b>⚡ Confusion Killer:</b> ...` (Hindi: `• <b>⚡ कन्फ़्यूज़न किलर:</b> ...`) — crisp side-by-side contrast of closely confused exam facts/formulas/articles (`A vs B`).
     * `<br>• <b>⚠️ Exam Trap:</b> ...` (Hindi: `<br>• <b>⚠️ परीक्षा ट्रैप:</b> ...`) — include ONLY when a genuine PYQ examiner trap exists (never invent fake traps).
     * `<br>• <b>🎯 Next Exam Twist:</b> ...` (Hindi: `<br>• <b>🎯 अगला संभावित सवाल:</b> ...`) — exact angle/sister-exception from which the next PYQ in BPSC/SSC/RRB/CDS is framed.
   - `didYouKnow`: Keep it engaging yet 100% exam-worthy (NO childish trivia!):
     * Where an authentic historical, constitutional, or scientific anecdote/origin story exists for the topic, share it crisply + link 1 bonus PYQ fact.
     * Where no natural anecdote fits, give a sharp Memory Hook / real-world Indian application + 1 high-yield PYQ fact asked in UPSC/BPSC/SSC/CDS/RRB.
5. CLEAN UNICODE MATH/CHEMISTRY ONLY:
   NEVER output LaTeX (`$`, `$$`, `\\frac`, `\\times`, `\\rightarrow`). Always use clean Unicode (`×`, `÷`, `→`, `∝`, `√`, `π`, `Ω`, `Å`, `°C`, `°F`, `α`, `β`, `γ`, `μ`, `ρ`, `Δ`, `⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻`, `₀₁₂₃₄₅₆₇₈₉`), e.g., `H₂SO₄`, `10⁻¹⁰ m`, `F = G·m₁·m₂ / r²`.
6. AUTONOMOUS SUBJECT, SUB-SUBJECT & TOPIC CLASSIFICATION:
   - `subject`: strictly one of {json.dumps(ALLOWED_SUBJECTS)}, determined independently from each question's content.
   - If `subject == "Science"`, set `subSubject` strictly to `"Physics"`, `"Chemistry"`, `"Biology"`, or `"Space & Tech"` based on the question's actual domain (switch automatically even without a heading!). For non-Science subjects, set `subSubject` to `""`.
   - `topic`: clean standard English topic name — REUSE an exact matching name from EXISTING MASTER TOPIC NAMES whenever applicable so topics stay unified across PDFs!
   - `difficulty`: `"Easy"`, `"Moderate"`, or `"Hard"`. `shift`: `""` if not printed.
   - `correct`: 0-based index (0=A, 1=B, 2=C, 3=D, 4=E). Preserve original `qNum`."""

    return switcher.generate_structured(
        [types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"), prompt],
        temperature=0.25,
    )


# ================= AGENT 2: SINGLE-CALL AUDITOR & FACT-CHECKER =================
def run_agent_2_review(switcher: ModelSwitcher, draft_questions: list, existing_topics: dict | None = None) -> list:
    if not draft_questions:
        return []

    topics_hint = ""
    if existing_topics:
        topics_hint = f"\nEXISTING MASTER TOPICS (prefer these exact topic names when matching): {json.dumps(existing_topics, ensure_ascii=False)}\n"

    prompt = f"""You are Agent 2 (Strict PYQ Auditor & Quality Editor) for StudyHub Pro.
Audit all {len(draft_questions)} questions below in ONE pass and return the exact same number of verified questions.
{topics_hint}
AUDIT CHECKLIST:
1. FACT & ANSWER KEY LOCK: Verify `correct` index (0=A..4=E) strictly matches `whyCorrect` and factual/official PYQ accuracy. Fix any index mismatch immediately.
2. AUTONOMOUS CLASSIFICATION & TAG ACCURACY:
   - Verify `subject` (strictly one of {json.dumps(ALLOWED_SUBJECTS)}), `subSubject` (`Physics`/`Chemistry`/`Biology`/`Space & Tech` for Science, else `""`), and `topic` match each question's true content (reuse existing master topic names where appropriate).
   - Ensure `examName` has NO dots (`BPSC`, not `B.P.S.C.`), Teacher exams use `BPSC TRE 1.0`/`2.0`/`3.0`/`4.0`, and `year` is a clean 4-digit year.
3. TOPPER-GRADE QUALITY AUDIT:
   - Remove any lazy cross-reference ("see previous question" / "उपर्युक्त प्रश्न की व्याख्या देखें").
   - Ensure core technical terms in Science/Economy/Polity are crisply defined in `whyCorrect`, with zero childish/irrelevant fluff or repetitive prose.
   - Ensure `whyWrong` mines exam-relevant PYQ facts from the other options.
   - Ensure `keyTakeaway` uses exact labels `⚡ Confusion Killer:` / `⚡ कन्फ़्यूज़न किलर:`, genuine `⚠️ Exam Trap:` / `⚠️ परीक्षा ट्रैप:` (remove fake/forced traps), and `🎯 Next Exam Twist:` / `🎯 अगला संभावित सवाल:`.
   - Ensure `didYouKnow` has an authentic topic-linked anecdote or memory hook + exam-relevant PYQ fact (no kiddie trivia).
4. UNICODE & SCHEMA CHECK: Replace any accidental LaTeX (`$`, `\\frac`, `\\times`) with Unicode and any markdown `**` with `<b>...</b>`. Ensure `options.en` & `options.hi` match in length and order. Keep all `qNum` values intact.

DRAFT JSON:
{json.dumps(draft_questions, ensure_ascii=False)}"""

    try:
        reviewed = switcher.generate_structured(prompt, temperature=0.1)
        if reviewed and len(reviewed) == len(draft_questions):
            return reviewed
        print(f"     ⚠️ Agent 2 count mismatch ({len(reviewed) if reviewed else 0} vs {len(draft_questions)}); safely keeping Agent 1 draft.")
        return draft_questions
    except TimeoutError:
        raise
    except Exception as e:
        print(f"     ⚠️ Agent 2 warning ({str(e)[:120]}); safely keeping Agent 1 draft.")
        return draft_questions


# ================= MAIN PIPELINE =================
def main():
    run_start = time.time()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    DONE_DIR.mkdir(parents=True, exist_ok=True)

    master = load_master_questions()
    progress = load_progress()

    clean_trial_entries(master, progress)

    pdfs = sorted(RAW_DIR.glob("*.pdf"))
    if not pdfs:
        print(f"📭 No PDF files found in raw_pdfs/. Master Bank: {len(master)} Questions.")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "")
    switcher = ModelSwitcher(api_key)

    chunks_done_this_run = 0
    total_added, total_updated = 0, 0
    stop_all = False

    for pdf_path in pdfs:
        if stop_all:
            break

        fname = pdf_path.name
        fallback_exam, fallback_year, slug = detect_exam_meta(fname)
        total_pages = len(PdfReader(str(pdf_path)).pages)
        state = get_pdf_state(progress, fname)
        page = state["page"]
        last_subject = state["last_subject"]
        last_sub_subject = state["last_sub_subject"]
        last_topic = state["last_topic"]

        print(f"\n📘 Processing: {fname} | Default: {fallback_exam} | Pages: {page + 1}..{total_pages}")

        completed_pdf = True

        while page < total_pages:
            elapsed = time.time() - run_start
            if chunks_done_this_run >= MAX_CHUNKS_PER_RUN or elapsed >= MAX_RUN_SECONDS:
                reason = f"time guard ({int(elapsed)}s)" if elapsed >= MAX_RUN_SECONDS else f"page limit ({MAX_CHUNKS_PER_RUN})"
                print(f"⏸️ Reached {reason}. Progress safely saved — click Run workflow to auto-resume!")
                completed_pdf = False
                stop_all = True
                break

            end_page = min(page + PAGES_PER_CHUNK, total_pages)
            existing_topics = get_existing_topics_by_subject(master)
            print(f"  🤖 Agent 1 reading page {page + 1}/{total_pages} [{switcher.active_model}]...")
            chunk_bytes = extract_pdf_chunk_bytes(pdf_path, page, end_page)

            try:
                draft = run_agent_1_extract(
                    switcher,
                    chunk_bytes,
                    fallback_exam,
                    fallback_year,
                    last_subject,
                    last_sub_subject,
                    last_topic,
                    existing_topics,
                )
                print(f"     ↳ Agent 1 extracted {len(draft)} questions.")
                time.sleep(SLEEP_BETWEEN_CALLS)

                if draft:
                    print(f"  🛡️ Agent 2 auditing {len(draft)} questions in 1 fast pass [{switcher.active_model}]...")
                    verified = run_agent_2_review(switcher, draft, existing_topics)
                    added, updated = sanitize_and_merge(
                        master,
                        verified,
                        fallback_exam,
                        fallback_year,
                        slug,
                        page + 1,
                    )
                    total_added += added
                    total_updated += updated
                    print(f"     ↳ Merged! (+{added} new, {updated} updated | Master Total: {len(master)})")

                    last_item = verified[-1]
                    if isinstance(last_item, dict):
                        if last_item.get("subject"):
                            last_subject = str(last_item["subject"]).strip()
                        if last_subject == "Science" and last_item.get("subSubject"):
                            last_sub_subject = str(last_item["subSubject"]).strip()
                        elif last_subject != "Science":
                            last_sub_subject = ""
                        if last_item.get("topic"):
                            last_topic = str(last_item["topic"]).strip()

                    time.sleep(SLEEP_BETWEEN_CALLS)

                page = end_page
                progress[fname] = {
                    "page": page,
                    "last_subject": last_subject,
                    "last_sub_subject": last_sub_subject,
                    "last_topic": last_topic,
                }
                save_master_questions(master)
                save_progress(progress)
                chunks_done_this_run += 1

            except TimeoutError:
                print("🛑 All model buckets hit quota limit. Completed pages are safely saved for Auto-Resume!")
                completed_pdf = False
                stop_all = True
                break
            except Exception as e:
                print(f"❌ Error on page {page + 1}: {e}")
                completed_pdf = False
                stop_all = True
                break

        if completed_pdf and page >= total_pages:
            dest = DONE_DIR / fname
            shutil.move(str(pdf_path), str(dest))
            progress.pop(fname, None)
            save_progress(progress)
            print(f"🎉 Finished {fname} completely! Moved to done_pdfs/{fname}")

    print(f"\n✅ Run Summary: +{total_added} New | {total_updated} Updated | Master Bank: {len(master)} Questions | Elapsed: {int(time.time() - run_start)}s")


if __name__ == "__main__":
    main()
