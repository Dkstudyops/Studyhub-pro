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

PAGES_PER_CHUNK = 1       # 1 page per chunk (ideal for dense 2-column Question Banks)
REVIEW_BATCH_SIZE = 4     # Agent 2 reviews 4 questions at a time to prevent truncation
MAX_CHUNKS_PER_RUN = 15   # Safe per-run cap (~90-120 Qs/run); auto-resumes on next run
SLEEP_BETWEEN_CALLS = 6   # Friendly pause for free-tier rate limits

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


# ================= GEMINI CLIENT (AUTO-DISCOVER LIVE MODELS) =================
def create_gemini_client(api_key: str):
    key = api_key.strip()
    if not key:
        raise ValueError("GEMINI_API_KEY secret is empty!")

    client = genai.Client(api_key=key)

    discovered = []
    try:
        for m in client.models.list():
            name = (getattr(m, "name", "") or "").replace("models/", "").strip()
            actions = [str(a).lower() for a in (getattr(m, "supported_actions", None) or [])]
            if actions and not any("generatecontent" in a for a in actions):
                continue
            low = name.lower()
            if not low.startswith("gemini-"):
                continue
            if any(
                bad in low
                for bad in (
                    "embedding",
                    "tts",
                    "audio",
                    "image",
                    "veo",
                    "robotics",
                    "computer-use",
                    "live",
                    "native",
                    "banana",
                    "omni",
                )
            ):
                continue
            discovered.append(name)
        print(f"🔎 Live models available on your key: {discovered}")
    except Exception as e:
        print(f"⚠️ Could not list models dynamically: {str(e)[:180]}")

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
        "gemini-3.5-flash",
        "gemini-2.5-flash",
    ]
    models_to_try = []
    for m in discovered + fallback_models:
        if m not in models_to_try:
            models_to_try.append(m)

    last_error = None
    for model_name in models_to_try[:10]:
        try:
            client.models.generate_content(
                model=model_name,
                contents="Reply with single word: OK",
            )
            print(f"✅ Connected to Google AI Studio using model: {model_name}")
            return client, model_name
        except Exception as e:
            print(f"⚠️ Model ({model_name}) failed: {str(e)[:200]}")
            last_error = e

    raise RuntimeError(f"❌ Could not connect to Gemini API. Last error: {last_error}")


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

    # Remove dots from abbreviations so app.js strict filters always match
    txt = re.sub(r"\bB\.?\s*P\.?\s*S\.?\s*C\.?\b", "BPSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bB\.?\s*S\.?\s*S\.?\s*C\.?\b", "BSSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bB\.?\s*A\.?\s*O\.?\b", "BAO", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bC\.?\s*D\.?\s*P\.?\s*O\.?\b", "CDPO", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bS\.?\s*S\.?\s*C\.?\b", "SSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bR\.?\s*R\.?\s*B\.?\b", "RRB", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s+", " ", txt).strip()

    low = txt.lower()
    date_ctx = f"{low} {(raw_date or '').lower()} {(raw_year or '').lower()}"

    # Standardize all BPSC Teacher exams into clean TRE versions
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

    # Strip trailing stage/year duplicates from examName (stage & year have dedicated fields)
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
            "last_sub_subject": str(val.get("last_sub_subject", "")),
            "last_topic": str(val.get("last_topic", "")),
        }
    return {"page": int(val or 0), "last_sub_subject": "", "last_topic": ""}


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
        print(f"🧹 Cleaned {removed} trial questions ({', '.join(TRIAL_PREFIXES_TO_CLEAN)}). Master Bank: {len(master)} Questions")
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
            "whyCorrect": item.get("whyCorrect") or {"en": "", "hi": ""},
            "whyWrong": item.get("whyWrong") or {"en": "", "hi": ""},
            "keyTakeaway": item.get("keyTakeaway") or {"en": "", "hi": ""},
            "didYouKnow": item.get("didYouKnow") or {"en": "", "hi": ""},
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


def call_with_retry(fn, max_retries=3):
    for attempt in range(1, max_retries + 1):
        try:
            return fn()
        except Exception as e:
            msg = str(e).lower()
            if "quota" in msg or "resource_exhausted" in msg or "429" in msg:
                if attempt < max_retries:
                    wait = 25 * attempt
                    print(f"⏳ Rate limit hit. Waiting {wait}s before retry {attempt}/{max_retries}...")
                    time.sleep(wait)
                else:
                    raise TimeoutError("DAILY_QUOTA_REACHED") from e
            else:
                if attempt < max_retries:
                    time.sleep(8)
                else:
                    raise


def generate_structured_questions(client, model_name: str, contents, temperature: float) -> list:
    def _req():
        resp = client.models.generate_content(
            model=model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=list[QuestionItem],
                temperature=temperature,
                max_output_tokens=65536,
            ),
        )
        if resp.parsed:
            return [item.model_dump() for item in resp.parsed]
        return parse_json_array(resp.text or "")

    return call_with_retry(_req)


# ================= AGENT 1: READER + DEEP WRITER =================
def run_agent_1_extract(
    client,
    model_name: str,
    pdf_bytes: bytes,
    fallback_exam: str,
    fallback_year: str,
    last_sub_subject: str = "",
    last_topic: str = "",
) -> list:
    carry_note = ""
    if last_sub_subject or last_topic:
        carry_note = (
            f"\nCONTINUATION CONTEXT FROM PREVIOUS PAGE: "
            f"Active subSubject = '{last_sub_subject}', Active topic = '{last_topic}'. "
            f"Continue using these if no new subject/chapter heading appears at the top of this page; "
            f"switch immediately whenever a new chapter/subject heading is printed.\n"
        )

    prompt = f"""You are Agent 1 (Expert Exam Extractor & Deep Content Writer) for Indian competitive exam Question Banks (Default commission: {fallback_exam}).
Read ALL complete multiple-choice questions visible on this PDF page (note: pages may have a 2-column layout — read left column top-to-bottom, then right column top-to-bottom).
{carry_note}
STRICT RULES:
1. ZERO-SKIP RULE: Extract EVERY complete MCQ printed on this page. Ignore ONLY orphan leftover explanation paragraphs at the very top of a column that belong to a question from the previous page (having no question stem/options on this page).
2. STARRED (*) OR DISPUTED QUESTIONS — NEVER SKIP:
   - If a question is marked `उत्तर-(*)` because ALL 4 printed options are factually wrong/incomplete (e.g., Aqua Regia missing from options), keep the 4 printed options AND append a 5th option:
     en: "None of the above [BPSC Starred (*) — Flawed Options]"
     hi: "उपर्युक्त में से कोई नहीं [BPSC स्टार-चिह्नित (*) — त्रुटिपूर्ण विकल्प]"
     Set `correct` to index 4, and clearly explain in `whyCorrect` what the true factual answer is AND why the commission's printed options were flawed/starred.
   - If marked `उत्तर-(*)` because MORE than one printed option is correct (and no "More than one" option is printed), append a 5th option:
     en: "More than one of the above [BPSC Starred (*)]"
     hi: "उपर्युक्त में से एक से अधिक [BPSC स्टार-चिह्नित (*)]"
     Set `correct` to index 4, and explain which options are right and why it was starred.
   - If marked with dual answers like `उत्तर-(b) & (d)` where the official commission key accepted one (e.g. `b`), set `correct` to the commission's official accepted option and clearly explain both valid points in `whyCorrect`.
3. EXACT EXAM & YEAR TAGGING (FROM THE PRINTED TAG BELOW EACH QUESTION):
   - Never use dots in exam names: write `BPSC` (not `B.P.S.C.`), `BPSC CDPO`, `BPSC BAO`, `64th BPSC`, `71st BPSC`, `70th BPSC Re-Exam`, etc.
   - For Teacher exams, normalize precisely by exam/date:
     * `TRE-3` / July 2024 -> examName: "BPSC TRE 3.0", year: "2024"
     * `TRE-4` -> examName: "BPSC TRE 4.0"
     * `Teacher` / `School Teacher` / `Headmaster` held in Aug 2023 (e.g. 24-26.08.2023) -> examName: "BPSC TRE 1.0", year: "2023"
     * `Teacher` / `School Teacher` / `Headmaster` held in Dec 2023 (e.g. 07-15.12.2023) -> examName: "BPSC TRE 2.0", year: "2023"
   - Put exact stage/class in `stage` (e.g. "Prelims", "Re-Exam Prelims", "Class 9-10", "Class 11-12", "Headmaster"). Put exact date if printed (e.g. "26.08.2023" or "July 2024"), else the 4-digit year. Put 4-digit year in `year` (fallback: "{fallback_year}").
4. BILINGUAL ACCURACY: Every question, option, and explanation box MUST have both natural, accurate English (`en`) and clean Devanagari Hindi (`hi`). If the source book is Hindi-only, translate into crisp exam-standard English accurately (preserving exact scientific/technical terms).
5. STANDALONE DEEP EXPLANATIONS — NEVER COPY "उपर्युक्त प्रश्न की व्याख्या देखें":
   Write rich, independent, revision-grade explanations (2-4 thorough sentences each) for EVERY question:
   - `whyCorrect`: full scientific/conceptual explanation, formula/reaction, and note on any official key/star dispute (en & hi).
   - `whyWrong`: specifically explain why the other options are incorrect so the student learns extra PYQ facts (en & hi).
   - `keyTakeaway`: crisp high-yield revision capsule / formula / exam trap (en & hi).
   - `didYouKnow`: interesting linked exam fact likely to appear in future PYQs (en & hi).
6. NO LATEX — CLEAN UNICODE ONLY:
   NEVER output `$`, `$$`, `\\frac`, `\\times`, `\\rightarrow`, or raw LaTeX. Always use clean Unicode symbols (`×`, `÷`, `→`, `∝`, `√`, `π`, `Ω`, `Å`, `°C`, `°F`, `α`, `β`, `γ`, `μ`, `ρ`, `Δ`, superscripts `⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻`, subscripts `₀₁₂₃₄₅₆₇₈₉`), e.g. `H₂SO₄`, `CuSO₄·5H₂O`, `10⁻¹⁰ m`, `F = G·m₁·m₂ / r²`.
7. SUBJECT & TOPIC:
   - `subject` MUST be strictly ONE of: {json.dumps(ALLOWED_SUBJECTS)}.
   - If `subject` is "Science", set `subSubject` to "Physics", "Chemistry", "Biology", or "Space & Tech"; otherwise "".
   - Set `topic` to the clean English chapter/topic name (e.g. "Units & Measurements", "Optics", "Atomic Structure", "Metals & Ores").
   - Set `difficulty` to "Easy", "Moderate", or "Hard", and `shift` to "" if not printed.
8. Preserve 4 or 5 options exactly as printed (unless appending the Starred explanation option in Rule 2). `correct` is 0-based index (0=A, 1=B, 2=C, 3=D, 4=E). Include printed `qNum`."""

    return generate_structured_questions(
        client,
        model_name,
        [types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"), prompt],
        temperature=0.2,
    )


# ================= AGENT 2: MINI-BATCH REVIEWER & FACT-CHECKER =================
def run_agent_2_review(client, model_name: str, draft_questions: list) -> list:
    if not draft_questions:
        return []

    final_verified = []
    for i in range(0, len(draft_questions), REVIEW_BATCH_SIZE):
        sub_batch = draft_questions[i : i + REVIEW_BATCH_SIZE]
        prompt = f"""You are Agent 2 (Strict Quality Auditor & Fact-Checker) for StudyHub Pro.
Review the following {len(sub_batch)} questions produced by Agent 1.

YOUR CHECKLIST:
1. FACT & ANSWER KEY AUDIT: Verify `correct` index (0=A, 1=B, 2=C, 3=D, 4=E) is 100% factually consistent with `whyCorrect`. If a question was marked starred/disputed, ensure the explanation clearly explains why the commission starred it and what the true scientific fact is.
2. EXAM & YEAR TAG AUDIT: Ensure `examName` has NO dots (`BPSC`, not `B.P.S.C.`), Teacher exams are cleanly labeled `BPSC TRE 1.0` / `2.0` / `3.0` / `4.0`, and `year` is a clean 4-digit year.
3. NO LAZY REFERENCES: Ensure NO explanation says "see previous question" or "उपर्युक्त प्रश्न की व्याख्या देखें". Every question must have full standalone bilingual `whyCorrect`, `whyWrong`, `keyTakeaway`, and `didYouKnow`.
4. CLEAN UNICODE MATH/CHEMISTRY: Replace any accidental LaTeX (`$`, `\\frac`, `\\times`, `\\rightarrow`) with clean Unicode (`×`, `→`, `²`, `₂`, `°C`, `Ω`, `Å`, `π`).
5. SCHEMA & OPTION ALIGNMENT: Ensure `subject` is strictly one of {json.dumps(ALLOWED_SUBJECTS)}, and `options.en` and `options.hi` have identical length and matching order. Keep all `qNum` values intact.

DRAFT JSON:
{json.dumps(sub_batch, ensure_ascii=False)}"""

        try:
            reviewed_part = generate_structured_questions(client, model_name, prompt, temperature=0.1)
            if reviewed_part and len(reviewed_part) == len(sub_batch):
                final_verified.extend(reviewed_part)
            else:
                print(f"     ⚠️ Agent 2 count mismatch on mini-batch {i // REVIEW_BATCH_SIZE + 1}; keeping Agent 1 draft.")
                final_verified.extend(sub_batch)
        except TimeoutError:
            raise
        except Exception as e:
            print(f"     ⚠️ Agent 2 mini-batch warning ({str(e)[:120]}); safely keeping Agent 1 draft.")
            final_verified.extend(sub_batch)

        if i + REVIEW_BATCH_SIZE < len(draft_questions):
            time.sleep(SLEEP_BETWEEN_CALLS)

    return final_verified


# ================= MAIN PIPELINE =================
def main():
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    DONE_DIR.mkdir(parents=True, exist_ok=True)

    master = load_master_questions()
    progress = load_progress()

    # Step 0: Auto-clean any old trial questions even if raw_pdfs/ is empty
    clean_trial_entries(master, progress)

    pdfs = sorted(RAW_DIR.glob("*.pdf"))
    if not pdfs:
        print(f"📭 No PDF files found in raw_pdfs/. Master Bank: {len(master)} Questions.")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "")
    client, model_name = create_gemini_client(api_key)

    chunks_done_this_run = 0
    total_added, total_updated = 0, 0

    for pdf_path in pdfs:
        fname = pdf_path.name
        fallback_exam, fallback_year, slug = detect_exam_meta(fname)
        total_pages = len(PdfReader(str(pdf_path)).pages)
        state = get_pdf_state(progress, fname)
        page = state["page"]
        last_sub_subject = state["last_sub_subject"]
        last_topic = state["last_topic"]

        print(f"\n📘 Processing: {fname} | Default: {fallback_exam} | Pages: {page + 1}..{total_pages}")

        completed_pdf = True

        while page < total_pages:
            if chunks_done_this_run >= MAX_CHUNKS_PER_RUN:
                print(f"⏸️ Reached per-run page limit ({MAX_CHUNKS_PER_RUN}). Progress saved — will auto-resume next run!")
                completed_pdf = False
                break

            end_page = min(page + PAGES_PER_CHUNK, total_pages)
            print(f"  🤖 Agent 1 reading page {page + 1}/{total_pages}...")
            chunk_bytes = extract_pdf_chunk_bytes(pdf_path, page, end_page)

            try:
                draft = run_agent_1_extract(
                    client,
                    model_name,
                    chunk_bytes,
                    fallback_exam,
                    fallback_year,
                    last_sub_subject,
                    last_topic,
                )
                print(f"     ↳ Agent 1 extracted {len(draft)} questions.")
                time.sleep(SLEEP_BETWEEN_CALLS)

                if draft:
                    print(f"  🛡️ Agent 2 reviewing & verifying {len(draft)} questions (in batches of {REVIEW_BATCH_SIZE})...")
                    verified = run_agent_2_review(client, model_name, draft)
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

                    # Update carry-over chapter context for the next page
                    last_item = verified[-1]
                    if isinstance(last_item, dict):
                        if last_item.get("subSubject"):
                            last_sub_subject = str(last_item["subSubject"]).strip()
                        if last_item.get("topic"):
                            last_topic = str(last_item["topic"]).strip()

                    time.sleep(SLEEP_BETWEEN_CALLS)

                page = end_page
                progress[fname] = {
                    "page": page,
                    "last_sub_subject": last_sub_subject,
                    "last_topic": last_topic,
                }
                save_master_questions(master)
                save_progress(progress)
                chunks_done_this_run += 1

            except TimeoutError:
                print("🛑 API rate/daily quota limit hit. All completed pages are safely saved for Auto-Resume!")
                completed_pdf = False
                break
            except Exception as e:
                print(f"❌ Error on page {page + 1}: {e}")
                completed_pdf = False
                break

        if completed_pdf and page >= total_pages:
            dest = DONE_DIR / fname
            shutil.move(str(pdf_path), str(dest))
            progress.pop(fname, None)
            save_progress(progress)
            print(f"🎉 Finished {fname} completely! Moved to done_pdfs/{fname}")

        if chunks_done_this_run >= MAX_CHUNKS_PER_RUN:
            break

    print(f"\n✅ Run Summary: +{total_added} New | {total_updated} Updated | Master Bank: {len(master)} Questions")


if __name__ == "__main__":
    main()
