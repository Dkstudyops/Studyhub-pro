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

PAGES_PER_CHUNK = 2       # ~8-15 questions per chunk for deep, complete answers
REVIEW_BATCH_SIZE = 4     # Agent 2 reviews 4 questions at a time to prevent truncation
MAX_CHUNKS_PER_RUN = 15   # Safe per-run cap; auto-resumes on next run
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


# ================= STRICT OUTPUT SCHEMA =================
class BilingualText(BaseModel):
    en: str
    hi: str


class BilingualOptions(BaseModel):
    en: list[str]
    hi: list[str]


class QuestionItem(BaseModel):
    qNum: str
    subject: str
    subSubject: str
    topic: str
    difficulty: str
    stage: str
    shift: str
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
            if any(bad in low for bad in ("embedding", "tts", "audio", "image", "veo", "robotics", "computer-use", "live", "native", "banana", "omni")):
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
    year_match = re.search(r"(20\d{2})", filename)
    year = year_match.group(1) if year_match else "2026"

    if "TRE" in up:
        exam = "BPSC TRE 3.0"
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

    # Fallback: salvage every valid individual JSON object if array was slightly malformed/truncated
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


def sanitize_and_merge(master: list, new_items: list, exam_name: str, year: str, slug: str, page_tag: int) -> tuple:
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

        subj = str(item.get("subject", "History")).strip()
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

        q_num = re.sub(r"[^0-9a-zA-Z]+", "", str(item.get("qNum", seq))) or str(seq)
        q_id = f"{slug}_p{page_tag}_{q_num}"

        clean_q = {
            "id": q_id,
            "subject": subj,
            "topic": str(item.get("topic") or "General").strip(),
            "source": {
                "exam": exam_name,
                "stage": str(item.get("stage") or "").strip(),
                "date": str(item.get("date") or year).strip(),
                "shift": str(item.get("shift") or "").strip(),
            },
            "exams": [exam_name],
            "stage": str(item.get("stage") or "").strip(),
            "difficulty": item.get("difficulty") if item.get("difficulty") in ("Easy", "Moderate", "Hard") else "Moderate",
            "year": str(year),
            "shift": str(item.get("shift") or "").strip(),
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
def run_agent_1_extract(client, model_name: str, pdf_bytes: bytes, exam_name: str, year: str) -> list:
    prompt = f"""You are Agent 1 (Expert Exam Extractor & Deep Content Writer) for Indian competitive exams ({exam_name}, {year}).
Read ALL multiple-choice questions visible in these PDF pages and return them as a strict JSON array.

STRICT RULES:
1. Ignore any pencil ticks/handwritten marks by students on the scanned paper — determine the TRUE factual answer yourself!
2. If a page has no MCQs (e.g., cover page, instructions, answer key table only), return [].
3. Every question MUST be bilingual (accurate English AND natural Hindi in Devanagari).
4. "subject" MUST be strictly ONE of: {json.dumps(ALLOWED_SUBJECTS)}.
   If subject is "Science", set "subSubject" to "Physics", "Chemistry", "Biology", or "Space Tech"; otherwise set "subSubject" to "".
5. Set "stage" and "shift" to "" if not printed on the page. Set "difficulty" to "Easy", "Moderate", or "Hard".
6. Write RICH, DEEP revision-grade explanations (2-4 thorough sentences each, NOT 1-line stubs):
   - "whyCorrect": full concept, dates, articles/formulas, cause-and-effect (both en & hi).
   - "whyWrong": explain EACH wrong option specifically so the student learns extra PYQ facts (both en & hi).
   - "keyTakeaway": crisp high-yield revision capsule / exam trap / chronology (both en & hi).
   - "didYouKnow": interesting linked fact likely to be the next PYQ (both en & hi).
7. Preserve 4 options or 5 options (A-E) exactly as printed in the paper. "correct" is 0-based index (0=A, 1=B, 2=C, 3=D, 4=E).
8. Include "qNum" as the original question number printed on the paper (e.g., "1", "42")."""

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
1. FACT & ANSWER KEY AUDIT: Verify "correct" index (0=A, 1=B, 2=C, 3=D, 4=E) is 100% factually correct AND matches "whyCorrect". Fix any wrong answer key immediately.
2. SCHEMA AUDIT: Ensure "subject" is strictly one of {json.dumps(ALLOWED_SUBJECTS)}.
3. OPTION ALIGNMENT: Ensure options.en and options.hi have the exact same length and matching order.
4. DEPTH AUDIT: Ensure whyCorrect, whyWrong, keyTakeaway, and didYouKnow all have rich English ("en") and Hindi ("hi") text.
5. Keep all original "qNum" values intact.

DRAFT JSON:
{json.dumps(sub_batch, ensure_ascii=False)}"""

        try:
            reviewed_part = generate_structured_questions(client, model_name, prompt, temperature=0.1)
            if reviewed_part and len(reviewed_part) == len(sub_batch):
                final_verified.extend(reviewed_part)
            else:
                print(f"     ⚠️ Agent 2 count mismatch on mini-batch {i//REVIEW_BATCH_SIZE + 1}; keeping Agent 1 verified draft.")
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

    pdfs = sorted(RAW_DIR.glob("*.pdf"))
    if not pdfs:
        print("📭 No PDF files found in raw_pdfs/. Nothing to process.")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "")
    client, model_name = create_gemini_client(api_key)

    master = load_master_questions()
    progress = load_progress()
    chunks_done_this_run = 0
    total_added, total_updated = 0, 0

    for pdf_path in pdfs:
        fname = pdf_path.name
        exam_name, year, slug = detect_exam_meta(fname)
        total_pages = len(PdfReader(str(pdf_path)).pages)
        start_page = int(progress.get(fname, 0))

        print(f"\n📘 Processing: {fname} | Exam: {exam_name} ({year}) | Pages: {start_page + 1}..{total_pages}")

        completed_pdf = True
        page = start_page

        while page < total_pages:
            if chunks_done_this_run >= MAX_CHUNKS_PER_RUN:
                print(f"⏸️ Reached per-run chunk limit ({MAX_CHUNKS_PER_RUN}). Progress saved — will auto-resume next run!")
                completed_pdf = False
                break

            end_page = min(page + PAGES_PER_CHUNK, total_pages)
            print(f"  🤖 Agent 1 reading pages {page + 1}-{end_page}/{total_pages}...")
            chunk_bytes = extract_pdf_chunk_bytes(pdf_path, page, end_page)

            try:
                draft = run_agent_1_extract(client, model_name, chunk_bytes, exam_name, year)
                print(f"     ↳ Agent 1 extracted {len(draft)} questions.")
                time.sleep(SLEEP_BETWEEN_CALLS)

                if draft:
                    print(f"  🛡️ Agent 2 reviewing & verifying {len(draft)} questions (in batches of {REVIEW_BATCH_SIZE})...")
                    verified = run_agent_2_review(client, model_name, draft)
                    added, updated = sanitize_and_merge(master, verified, exam_name, year, slug, page + 1)
                    total_added += added
                    total_updated += updated
                    print(f"     ↳ Merged! (+{added} new, {updated} updated | Master Total: {len(master)})")
                    time.sleep(SLEEP_BETWEEN_CALLS)

                page = end_page
                progress[fname] = page
                save_master_questions(master)
                save_progress(progress)
                chunks_done_this_run += 1

            except TimeoutError:
                print("🛑 API rate/daily quota limit hit. All completed chunks are safely saved for Auto-Resume!")
                completed_pdf = False
                break
            except Exception as e:
                print(f"❌ Error on pages {page + 1}-{end_page}: {e}")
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
