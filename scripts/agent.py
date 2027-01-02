import io
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from pydantic import BaseModel
from pypdf import PdfReader, PdfWriter
from google import genai
from google.genai import types

# Ensure scripts/ is importable whether invoked from repo root or scripts/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_store import (
    infer_sub_subject,
    load_all_questions,
    load_syllabus,
    match_syllabus_topic,
    migrate_if_needed,
    save_all_questions,
)

# ================= CONFIGURATION =================
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "raw_pdfs"
DONE_DIR = ROOT / "done_pdfs"
PROGRESS_FILE = ROOT / "scripts" / "progress.json"

PAGES_PER_CHUNK = 1       # 1 target page per call + previous page reference (Sliding Window)
AGENT_MODE = os.environ.get("AGENT_MODE", "smart_route").strip().lower()
if AGENT_MODE not in ("smart_route", "auto_hybrid", "full_power", "lite_micro"):
    AGENT_MODE = "smart_route"

MAX_PAGES_PER_RUN = max(1, int(os.environ.get("MAX_PAGES", "15")))
MAX_RUN_SECONDS = 1200    # 20-min safety guard (plenty of buffer before 35-min GitHub limit)

# Tier 1: Full-Power High Models (only active buckets)
HIGH_MODELS = [
    "gemini-4-hydrogen",
    "gemini-helium",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
]
HIGH_SLEEP_SEC = 12.5
HIGH_TIMEOUT_SEC = 150

# Tier 2: High-Volume Lite Models (default extractor in smart_route -> saves 100% High calls for Agent 2!)
LITE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]
LITE_SLEEP_SEC = 3.5
LITE_TIMEOUT_SEC = 110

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


# ================= LEAN EXTRACTION SCHEMA (1 CALL / PAGE, ZERO TRUNCATION) =================
class BilingualText(BaseModel):
    en: str
    hi: str


class BilingualOptions(BaseModel):
    en: list[str]
    hi: list[str]


class ExtractedQuestion(BaseModel):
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
    isStarred: bool = False
    q: BilingualText
    options: BilingualOptions
    correct: int
    bookExplanation: BilingualText


# ================= TIMEOUT WRAPPER =================
def call_with_timeout(fn, timeout_sec: float):
    q = queue.Queue(maxsize=1)

    def _runner():
        try:
            q.put((True, fn()))
        except Exception as exc:
            q.put((False, exc))

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    try:
        ok, payload = q.get(timeout=max(5.0, float(timeout_sec)))
    except queue.Empty:
        raise RuntimeError(f"deadline exceeded: API call timed out after {int(timeout_sec)}s")
    if ok:
        return payload
    raise payload


# ================= STICKY HEALTHY TIERED MODEL SWITCHER =================
class CleanModelSwitcher:
    def __init__(self, api_key: str, models: list[str], tier_label: str, call_timeout_sec: int):
        key = api_key.strip()
        if not key:
            raise ValueError("GEMINI_API_KEY secret is empty!")

        self.client = genai.Client(api_key=key)
        self.tier_label = tier_label
        self.call_timeout_sec = call_timeout_sec
        self.models = list(models)
        self.dead_models = set()
        self.exhausted_models = set()
        self.cooldown_until = {}
        self.quota_hits = {}
        self.active_model = self.models[0]
        print(
            f"🚀 Tier: [{tier_label}] | Call Timeout: {call_timeout_sec}s | Models: {self.models}",
            flush=True,
        )

    def has_remaining_models(self) -> bool:
        return any(m not in self.dead_models and m not in self.exhausted_models for m in self.models)

    def _pick_next_model(self, prefer_alternate: bool = False):
        now = time.time()
        candidates = [
            m for m in self.models
            if m not in self.dead_models and m not in self.exhausted_models
        ]
        if not candidates:
            return None, 0

        if (
            not prefer_alternate
            and self.active_model in candidates
            and self.cooldown_until.get(self.active_model, 0) <= now
        ):
            return self.active_model, 0

        if prefer_alternate:
            for m in candidates:
                if m != self.active_model and self.cooldown_until.get(m, 0) <= now:
                    return m, 0

        for m in candidates:
            if self.cooldown_until.get(m, 0) <= now:
                return m, 0

        soonest = min(candidates, key=lambda m: self.cooldown_until.get(m, 0))
        wait_sec = max(1, int(self.cooldown_until.get(soonest, now) - now) + 1)
        return soonest, wait_sec

    def generate_extracted(
        self,
        contents,
        deadline_ts: float,
        temperature: float = 0.15,
        prefer_alternate: bool = False,
    ) -> tuple[list, str]:
        attempts = 0
        busy_streak = 0
        max_attempts = max(16, len(self.models) * 5)

        while attempts < max_attempts:
            remaining = deadline_ts - time.time()
            if remaining <= 15:
                raise TimeoutError("TIME_GUARD_REACHED")

            model_name, wait_sec = self._pick_next_model(prefer_alternate=(prefer_alternate and attempts == 0))
            if not model_name:
                raise TimeoutError("ALL_MODELS_QUOTA_REACHED")

            if wait_sec > 0:
                if wait_sec + 15 >= remaining:
                    raise TimeoutError("TIME_GUARD_REACHED")
                wait_sec = min(wait_sec, 65)
                print(f"⏳ [{self.tier_label}] Models cooling down. Waiting {wait_sec}s for {model_name}...", flush=True)
                time.sleep(wait_sec)

            if model_name != self.active_model:
                print(f"🔄 [{self.tier_label}] Switching model: {self.active_model} → {model_name}", flush=True)
                self.active_model = model_name

            call_budget = min(self.call_timeout_sec, max(10, int(deadline_ts - time.time()) - 10))
            attempts += 1
            try:
                def _do_call():
                    return self.client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=list[ExtractedQuestion],
                            temperature=temperature,
                            max_output_tokens=32768,
                        ),
                    )

                resp = call_with_timeout(_do_call, call_budget)
                self.quota_hits[model_name] = 0
                busy_streak = 0
                if resp.parsed:
                    return [item.model_dump() for item in resp.parsed], model_name
                return parse_json_array(resp.text or ""), model_name

            except Exception as e:
                msg = str(e).lower()
                short_err = str(e).replace("\n", " ")[:180]

                if any(k in msg for k in ("404", "not_found", "no longer available", "403", "permission_denied", "not supported")):
                    print(f"🚫 [{self.tier_label}] Dropping unavailable model {model_name}: {short_err}", flush=True)
                    self.dead_models.add(model_name)
                elif any(k in msg for k in ("429", "quota", "resource_exhausted", "rate limit")):
                    is_daily = any(k in msg for k in ("per day", "per_day", "perday", "daily"))
                    hits = self.quota_hits.get(model_name, 0) + 1
                    self.quota_hits[model_name] = hits
                    if is_daily or hits >= 3:
                        print(f"🛑 [{self.tier_label}] Daily quota exhausted on {model_name}; switching to next model.", flush=True)
                        self.exhausted_models.add(model_name)
                    else:
                        print(f"⏳ [{self.tier_label}] Rate limit (429 #{hits}) on {model_name}; cooling 65s & switching...", flush=True)
                        self.cooldown_until[model_name] = time.time() + 65
                elif any(k in msg for k in ("503", "unavailable", "overloaded", "500", "internal", "deadline", "timed out")):
                    busy_streak += 1
                    cool = 180 if self.tier_label == "HIGH-TIER" else 45
                    print(f"⚠️ [{self.tier_label}] Server busy/slow ({model_name}) [#{busy_streak}]: {short_err} — cooling {cool}s & switching...", flush=True)
                    self.cooldown_until[model_name] = time.time() + cool
                    if busy_streak >= 10:
                        raise TimeoutError("SERVER_OVERLOADED_503")
                else:
                    print(f"⚠️ [{self.tier_label}] Unexpected error on {model_name}: {short_err}", flush=True)
                    self.cooldown_until[model_name] = time.time() + 45
                    if attempts >= 6:
                        raise

        if not self.has_remaining_models():
            raise TimeoutError("ALL_MODELS_QUOTA_REACHED")
        raise TimeoutError("SERVER_OVERLOADED_503")


# ================= HELPERS =================
def detect_exam_meta(filename: str):
    """
    Detects default exam, year, clean slug, and whether this PDF is a SINGLE-SUBJECT book
    (strict subject lock) OR a MIXED / SHUFFLED QUESTION PAPER (autonomous per-question detection).
    """
    up = filename.upper()
    year_match = re.search(r"(19\d{2}|20\d{2})", filename)
    year = year_match.group(1) if year_match else ""

    if any(k in up for k in ("TRE", "TEACHER", "HEADMASTER")):
        exam = "BPSC TRE"
    elif "AEDO" in up:
        exam = "BPSC AEDO"
    elif "ASO" in up:
        exam = "BPSC ASO"
    elif "BSSC" in up:
        exam = "BSSC"
    elif "BPSC" in up or "GHATNA" in up or "GC_" in up:
        exam = "BPSC"
    elif "CHSL" in up:
        exam = "SSC CHSL"
    elif "MTS" in up:
        exam = "SSC MTS"
    elif "CPO" in up:
        exam = "SSC CPO"
    elif "CGL" in up or "SSC" in up:
        exam = "SSC CGL"
    elif "GROUP" in up:
        exam = "RRB Group D"
    elif "ALP" in up:
        exam = "RRB ALP"
    elif "NTPC" in up or "RRB" in up or "RAILWAY" in up:
        exam = "RRB NTPC"
    else:
        exam = "BPSC"

    low = filename.lower()
    mixed_markers = ("mix", "shuffled", "full_paper", "question_paper", "paper", "mock", "practice_set", "all_subject", "gs_all", "combined_pre", "shift")
    is_explicit_mixed = any(m in low for m in mixed_markers)

    locked_subject = ""
    if not is_explicit_mixed:
        if "hist" in low:
            locked_subject = "History"
        elif "pol" in low or "constit" in low:
            locked_subject = "Polity"
        elif "geo" in low:
            locked_subject = "Geography"
        elif "eco" in low:
            locked_subject = "Economy"
        elif any(k in low for k in ("sci", "phys", "chem", "bio")):
            locked_subject = "Science"
        elif "curr" in low:
            locked_subject = "Current Affairs"
        elif "english" in low:
            locked_subject = "English Language"
        elif "hindi" in low:
            locked_subject = "Hindi Language"

    slug = re.sub(r"[^a-z0-9]+", "_", Path(filename).stem.lower()).strip("_")
    return exam, year, slug, locked_subject


def normalize_exam_name(raw_exam: str, fallback_exam: str, raw_date: str = "", raw_year: str = "") -> str:
    txt = re.sub(r"\s+", " ", (raw_exam or "")).strip()
    if not txt:
        txt = fallback_exam

    txt = re.sub(r"\bB\.?\s*P\.?\s*S\.?\s*C\.?(?=\s|$|[(),\-:])", "BPSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bB\.?\s*S\.?\s*S\.?\s*C\.?(?=\s|$|[(),\-:])", "BSSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bB\.?\s*A\.?\s*O\.?(?=\s|$|[(),\-:])", "BAO", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bC\.?\s*D\.?\s*P\.?\s*O\.?(?=\s|$|[(),\-:])", "CDPO", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bS\.?\s*S\.?\s*C\.?(?=\s|$|[(),\-:])", "SSC", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bR\.?\s*R\.?\s*B\.?(?=\s|$|[(),\-:])", "RRB", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s+", " ", txt).strip()

    low = txt.lower()
    date_ctx = f"{low} {(raw_date or '').lower()} {(raw_year or '').lower()}"

    teacher_keywords = (
        "tre",
        "teacher",
        "headmaster",
        "head master",
        "head teacher",
        "school teacher",
        "shikshak",
        "adhyapak",
        "pradhan shikshak",
        "pradhanadhyapak",
        "शिक्षक",
        "अध्यापक",
        "प्रधानाध्यापक",
        "प्रधान शिक्षक",
    )
    if any(k in low for k in teacher_keywords):
        if any(k in low for k in ("tre-4", "tre 4", "4.0")):
            return "BPSC TRE 4.0"
        if any(k in low for k in ("tre-3", "tre 3", "3.0")) or "2024" in date_ctx:
            return "BPSC TRE 3.0"
        if any(k in low for k in ("tre-2", "tre 2", "2.0")) or ".12.2023" in date_ctx or "dec 2023" in date_ctx or "december 2023" in date_ctx:
            return "BPSC TRE 2.0"
        if any(k in low for k in ("tre-1", "tre 1", "1.0")) or ".08.2023" in date_ctx or "aug 2023" in date_ctx or "august 2023" in date_ctx:
            return "BPSC TRE 1.0"
        return "BPSC TRE"

    if "group" in low and "d" in low and ("rrb" in low or "rrc" in low or "rail" in low):
        return "RRB Group D"
    if "alp" in low and ("rrb" in low or "rail" in low):
        return "RRB ALP"
    if "ntpc" in low:
        return "RRB NTPC"
    if "chsl" in low:
        return "SSC CHSL"
    if "cgl" in low:
        return "SSC CGL"
    if "mts" in low and "ssc" in low:
        return "SSC MTS"

    txt = re.sub(r"\(\s*Pre\s*\)", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bPre\b", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\b(19\d{2}|20\d{2})(-\d{2})?\b", "", txt)
    txt = re.sub(r"[()]+", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" -,:;.")
    return txt or fallback_exam


def extract_clean_year(raw_year: str, raw_date: str, raw_exam: str, fallback_year: str) -> str:
    for candidate in (raw_year, raw_date, raw_exam, fallback_year):
        m = re.search(r"(19\d{2}|20\d{2})", str(candidate or ""))
        if m:
            return m.group(1)
    return ""


def clean_option_text(text: str) -> tuple[str, bool]:
    """Strips spoiler tags ([BPSC Starred (*) — Flawed Options]) from options and returns (clean_text, had_spoiler)."""
    if not text:
        return "", False
    orig = str(text).strip()
    s = re.sub(
        r"\s*\[[^\]]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित|\(\*\))[^\]]*\]",
        "",
        orig,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\s*\([^\)]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित)[^\)]*\)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\s*\(\*\)\s*", " ", s)
    s = re.sub(r"\s*[—–\-:]\s*(?:BPSC\s*Starred|Starred|Flawed\s*Options?|त्रुटिपूर्ण\s*विकल्प).*$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s, (s != orig)


def strip_duplicate_options_from_stem(text: str, opt_list: list[str] | None) -> str:
    if not text or not opt_list or len(opt_list) < 2:
        return text
    s = str(text)
    opt0 = clean_option_text(opt_list[0])[0].lower()[:20].strip()
    opt1 = clean_option_text(opt_list[1])[0].lower()[:20].strip()
    if not opt0 or not opt1:
        return s

    m = re.search(r"(?:^|\n|<br\s*/?>|\s)\(?[aAकअ]\)[\.\)]?\s+", s)
    if not m:
        return s
    tail = s[m.start():]
    tail_low = clean_option_text(re.sub(r"<[^>]+>", " ", tail))[0].lower()
    if opt0 in tail_low and opt1 in tail_low and re.search(r"\(?[bBखब]\)[\.\)]?\s+", tail):
        return s[:m.start()].strip()
    return s


def format_rich_html(text: str) -> str:
    if not text:
        return ""
    s = str(text).strip()
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = s.replace("$$", "").replace("$", "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"\n{2,}", "<br>", s)
    s = s.replace("\n", "<br>")
    s = re.sub(r"(<br>\s*){3,}", "<br><br>", s)
    return s.strip()


def format_question_html(text: str, opt_list: list[str] | None = None) -> str:
    """Formats statement-based, Assertion-Reason, and Match-the-Following questions cleanly with <br>."""
    if not text:
        return ""
    s = strip_duplicate_options_from_stem(str(text).strip(), opt_list)
    s = s.replace("$$", "").replace("$", "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(
        r"\s*\[[^\]]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित|\(\*\))[^\]]*\]",
        "",
        s,
        flags=re.IGNORECASE,
    )

    has_numbered_stmts = bool(re.search(r"(?:^|[\s:।.;\n])1\.\s+", s) and re.search(r"[\s:।.;\n]2\.\s+", s))
    has_paren_stmts = bool(re.search(r"(?:^|[\s:।.;\n])\(1\)\s+", s) and re.search(r"[\s:।.;\n]\(2\)\s+", s))
    has_roman_stmts = bool(re.search(r"(?:^|[\s:।.;\n])(?:I|1)\.\s+", s) and re.search(r"[\s:।.;\n]II\.\s+", s))

    if has_numbered_stmts:
        s = re.sub(r"(?<=[:।.;?!])\s+([1-6]\.\s+)", r"\n\1", s)
        s = re.sub(r"(?<=[^\n\d])\s+([2-6]\.\s+)(?=[A-Za-z\u0900-\u097F\"'‘“(])", r"\n\1", s)
    if has_paren_stmts:
        s = re.sub(r"(?<=[^\n])\s+(\([1-6]\)\s+)", r"\n\1", s)
    if has_roman_stmts:
        s = re.sub(r"(?<=[:।.;?!])\s+((?:I|II|III|IV|V)\.\s+)", r"\n\1", s)

    s = re.sub(
        r"(?<=[^\n])\s+((?:Assertion\s*\(A\)|Reason\s*\(R\)|कथन\s*\([Aअ]\)|अभिकथन\s*\([Aअ]\)|कारण\s*\([Rकब]\)|List[\s\-]*I\b|List[\s\-]*II\b|सूची[\s\-]*(?:I|II|1|2)\b)\s*[:\-]?)",
        r"\n\1",
        s,
        flags=re.IGNORECASE,
    )

    if has_numbered_stmts or has_paren_stmts or has_roman_stmts or "\n" in s:
        s = re.sub(
            r"(?<=[\.।?!:])\s+((?:Which\s+of\s+the\s+(?:above|following|statements)|Select\s+the\s+correct|Choose\s+the\s+correct|Find\s+the\s+correct|Codes?\s*:|इनमें\s+से|उपर्युक्त\s+में\s+से|उपरोक्त\s+में\s+से|निम्नलिखित\s+में\s+से\s+कौन|नीचे\s+दिए\s+गए\s+कूट|कूट\s*:|सही\s+उत्तर\s+चुनिए))",
            r"\n\1",
            s,
            flags=re.IGNORECASE,
        )

    lines = [ln.strip() for ln in s.split("\n") if ln.strip()]
    return "<br>".join(lines)


def format_bilingual_rich(obj) -> dict:
    if isinstance(obj, dict):
        return {
            "en": format_rich_html(obj.get("en") or obj.get("hi") or ""),
            "hi": format_rich_html(obj.get("hi") or obj.get("en") or ""),
        }
    cleaned = format_rich_html(str(obj or ""))
    return {"en": cleaned, "hi": cleaned}


def extract_sliding_window_bytes(pdf_path: Path, target_page: int) -> tuple[bytes, bool]:
    """
    Sliding Window PDF builder (0 extra API calls!):
      - For Page 1 (target_page == 0): sends [Page 1] only -> has_prev_context = False
      - For Page N (target_page > 0): sends [Page N-1 (Reference), Page N (Target)] -> has_prev_context = True
    Ensures any question split across two pages is stitched seamlessly!
    """
    reader = PdfReader(str(pdf_path))
    total = len(reader.pages)
    writer = PdfWriter()
    has_prev_context = target_page > 0
    if has_prev_context and (target_page - 1) < total:
        writer.add_page(reader.pages[target_page - 1])
    if target_page < total:
        writer.add_page(reader.pages[target_page])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue(), has_prev_context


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


def _is_already_enriched(q: dict) -> bool:
    kt = q.get("keyTakeaway")
    if isinstance(kt, dict):
        return len(str(kt.get("en") or "").strip()) > 120
    return len(str(kt or "").strip()) > 120


def _plain_dedupe_key(q_val) -> str:
    txt = q_val if isinstance(q_val, str) else (q_val.get("en") or q_val.get("hi") or "")
    txt = re.sub(r"<[^>]+>", " ", str(txt or ""))
    return re.sub(r"\s+", " ", txt).strip().lower()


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
        save_all_questions(master)
        print(f"🧹 Cleaned {removed} trial questions. Master Bank: {len(master)} Questions", flush=True)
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
    locked_subject: str = "",
) -> tuple[int, int, int]:
    id_to_idx = {q.get("id"): i for i, q in enumerate(master) if q.get("id")}
    text_to_idx = {}
    for i, q in enumerate(master):
        key = _plain_dedupe_key(q.get("q", {}))
        if key:
            text_to_idx[key] = i

    added, updated, skipped_dup = 0, 0, 0
    for seq, item in enumerate(new_items, start=1):
        if not isinstance(item, dict):
            continue
        q_obj = item.get("q")
        opts = item.get("options")
        if not q_obj or not opts:
            continue

        raw_en_opts = opts.get("en", []) if isinstance(opts, dict) else (opts if isinstance(opts, list) else [])
        raw_hi_opts = opts.get("hi", []) if isinstance(opts, dict) else raw_en_opts
        if len(raw_en_opts) < 4:
            continue
        if len(raw_hi_opts) != len(raw_en_opts):
            raw_hi_opts = raw_en_opts

        en_opts, hi_opts = [], []
        had_spoiler = bool(item.get("isStarred", False))
        for eo, ho in zip(raw_en_opts, raw_hi_opts):
            c_eo, s1 = clean_option_text(str(eo))
            c_ho, s2 = clean_option_text(str(ho))
            en_opts.append(c_eo or str(eo).strip())
            hi_opts.append(c_ho or str(ho).strip())
            if s1 or s2:
                had_spoiler = True

        correct = item.get("correct", 0)
        if not isinstance(correct, int) or correct < 0 or correct >= len(en_opts):
            continue

        # Single-subject PDFs STAY STRICTLY LOCKED inside their subject;
        # Shuffled / full question papers (locked_subject == "") use autonomous per-question detection.
        if locked_subject:
            subj = locked_subject
        else:
            subj = str(item.get("subject") or "Science").strip()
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

        raw_sub = str(item.get("subSubject") or "").strip() if subj in ("Science", "History", "Geography") else ""
        raw_topic = str(item.get("topic") or "General").strip() or "General"

        # Canonicalize topic & subSubject strictly against scripts/syllabus.json
        canon_sub, canon_topic = match_syllabus_topic(subj, raw_sub, raw_topic)
        final_topic = canon_topic or raw_topic
        final_sub = canon_sub if subj in ("Science", "History", "Geography") else ""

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
            "topic": final_topic,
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
                "en": format_question_html(q_obj.get("en") or q_obj.get("hi") or "", en_opts),
                "hi": format_question_html(q_obj.get("hi") or q_obj.get("en") or "", hi_opts),
            },
            "options": {"en": en_opts, "hi": hi_opts},
            "correct": correct,
            "whyCorrect": format_bilingual_rich(item.get("bookExplanation")),
            "whyWrong": {"en": "", "hi": ""},
            "keyTakeaway": {"en": "", "hi": ""},
            "didYouKnow": {"en": "", "hi": ""},
        }

        if had_spoiler:
            clean_q["isStarred"] = True

        if subj in ("Science", "History", "Geography"):
            clean_q["subSubject"] = final_sub
            clean_q["subSubject"] = infer_sub_subject(clean_q)

        dedupe_key = _plain_dedupe_key(clean_q["q"])
        existing_by_id = id_to_idx.get(q_id)
        existing_by_text = text_to_idx.get(dedupe_key) if dedupe_key else None

        if existing_by_id is None and existing_by_text is not None:
            skipped_dup += 1
            continue

        if existing_by_id is not None:
            if _is_already_enriched(master[existing_by_id]):
                skipped_dup += 1
                continue
            master[existing_by_id] = clean_q
            updated += 1
        else:
            id_to_idx[q_id] = len(master)
            if dedupe_key:
                text_to_idx[dedupe_key] = len(master)
            master.append(clean_q)
            added += 1

    return added, updated, skipped_dup


# ================= AGENT 1: SLIDING-WINDOW PRECISION PDF EXTRACTOR =================
def _build_syllabus_prompt_block(locked_subject: str) -> str:
    syl = load_syllabus()
    if not syl:
        return ""
    if locked_subject and locked_subject in syl:
        scoped = {locked_subject: syl[locked_subject]}
        return (
            f"\nSTRICT LOCKED MASTER SYLLABUS FOR '{locked_subject}' "
            f"(MANDATORY: `subject` MUST be '{locked_subject}' for EVERY question on this page, "
            f"and `topic` MUST be copied VERBATIM from the exact list below — NEVER invent new topic names or switch subjects!):\n"
            f"{json.dumps(scoped, ensure_ascii=False)}\n"
        )
    return (
        "\nSTRICT LOCKED MASTER SYLLABUS (SHUFFLED / FULL QUESTION PAPER MODE):\n"
        "This PDF may contain MIXED subjects (History, Polity, Geography, Economy, Science, Current Affairs, Languages) in ANY order.\n"
        "Classify EVERY SINGLE QUESTION independently from its own content (do NOT blindly copy the previous question's subject!).\n"
        "You MUST pick `subject`, `subSubject`, and `topic` VERBATIM from this exact Master Syllabus (NEVER invent synonyms, NEVER write 'Chemistry (Sound)' or 'General'):\n"
        f"{json.dumps(syl, ensure_ascii=False)}\n"
    )


def run_precision_extract(
    switcher: CleanModelSwitcher,
    pdf_bytes: bytes,
    has_prev_context: bool,
    deadline_ts: float,
    fallback_exam: str,
    fallback_year: str,
    locked_subject: str = "",
    last_subject: str = "",
    last_sub_subject: str = "",
    last_topic: str = "",
    prefer_alternate: bool = False,
) -> tuple[list, str]:
    carry_note = ""
    # Only pass chapter continuation hint for single-subject books (NEVER bleed subject across questions on shuffled/full papers!)
    if locked_subject and (last_sub_subject or last_topic):
        carry_note = (
            f"\nCONTINUATION CONTEXT FROM PREVIOUS PAGE (Single-Subject Book: {locked_subject}): "
            f"Previous subSubject = '{last_sub_subject}', topic = '{last_topic}'. "
            f"Switch immediately whenever a new chapter/section starts, staying strictly inside the locked syllabus list.\n"
        )

    syllabus_note = _build_syllabus_prompt_block(locked_subject)

    if has_prev_context:
        window_rule = """SLIDING-WINDOW 2-PAGE EXTRACTION RULE (CRITICAL — ZERO SPLIT-QUESTION LOSS):
This attached mini-PDF contains 2 pages:
- **PDF PAGE 1 = PREVIOUS PAGE (CONTEXT / REFERENCE ONLY):** Already processed earlier. DO NOT re-extract MCQs whose question, options, AND answer were already complete on PDF Page 1!
- **PDF PAGE 2 = TARGET PAGE (EXTRACT THIS PAGE):** Read left column top-to-bottom, then right column top-to-bottom, and extract:
  (a) **SPLIT / CARRY-OVER QUESTION FIRST:** If a question started near the bottom of PDF Page 1 (e.g., first line(s) of stem or partial options on Page 1) and its remaining stem, options, or answer key finishes at the top of PDF Page 2, **STITCH BOTH PARTS TOGETHER** into ONE complete, intact MCQ! (If the top of PDF Page 2 contains ONLY leftover explanation lines of a question whose stem + options + answer were already complete on Page 1, ignore those leftover explanation lines.)
  (b) **ALL COMPLETE MCQs ON PDF PAGE 2:** Extract every complete MCQ that starts and finishes on PDF Page 2.
  (c) **BOTTOM CUT-OFF:** If the very last question at the bottom of PDF Page 2 is cut off onto the next page (missing options or answer key), DO NOT guess or fabricate — leave it for the next step where it will be stitched automatically."""
    else:
        window_rule = """SINGLE-PAGE EXTRACTION RULE (FIRST PAGE OF PDF):
Read left column top-to-bottom, then right column top-to-bottom, and extract EVERY complete MCQ on this page.
If the very last question at the bottom of the page is cut off onto page 2 (missing options or answer key), DO NOT guess or fabricate — leave it for page 2 where it will be stitched automatically."""

    prompt = f"""You are Agent 1 (Precision PYQ PDF Extractor & Classifier) for StudyHub Pro (Default commission: {fallback_exam}).
Your ONLY job is 100% accurate extraction, clean bilingual formatting (`en` + natural Devanagari `hi`), answer-key verification, and EXACT Master Syllabus classification.
(Deep 360° explanations & Examiner's Trap Zone will be added separately by Agent 2 — do NOT write long essays here!)

{window_rule}
{carry_note}{syllabus_note}
STRICT EXTRACTION RULES:
1. STRICT 100% ZERO-SKIP RULE (EXTRACT EVERY COMPLETE MCQ):
   - Extract EVERY SINGLE complete MCQ (including stitched carry-over questions) — keep ALL History, Polity, Geography, Economy, Science, and Current Affairs PYQs regardless of year (even older 1990s/2000s/pre-2020 questions, awards, budgets, surveys, or dated facts MUST be extracted completely — NEVER skip any question based on year!).
2. CLEAN QUESTION STEM — NEVER DUPLICATE OPTIONS INSIDE `q`:
   - Put ONLY the question stem (and numbered statements / Assertion-Reason / Match List-I & List-II) inside `q.en` and `q.hi`. NEVER copy `(a)... (b)... (c)... (d)...` answer choices into `q`!
   - NEVER merge numbered statements, Assertion-Reason, or Match-the-Following into a single cramped paragraph. Separate with `<br>`:
     * Statement questions: `Consider the following statements:<br>1. First statement...<br>2. Second statement...<br>Which of the above statements is/are correct?`
     * Assertion-Reason: `Assertion (A): ...<br>Reason (R): ...<br>Select the correct answer using the code given below:`
     * Match-the-Following: Put `List-I` / `List-II` (`सूची-I` / `सूची-II`) pairs cleanly on separate `<br>` lines.
3. STARRED (*) & DISPUTED QUESTIONS — ZERO SPOILER TAGS IN OPTIONS:
   - NEVER write `[BPSC Starred (*) — Flawed Options]`, `(*)`, or `[BPSC स्टार-चिह्नित]` inside `q` or inside ANY option! Options must look completely clean during a mock test.
   - If marked `उत्तर-(*)` because all 4 printed options are wrong/incomplete: keep the 4 printed options as-is, append a clean 5th option:
     en: `"None of the above"`, hi: `"उपर्युक्त में से कोई नहीं"`
     Set `correct = 4`, set `isStarred = true`, and explain the true answer & why the commission starred the question inside `bookExplanation`.
   - If marked `उत्तर-(*)` because multiple printed options are right (and no "More than one" option exists): append a clean 5th option:
     en: `"More than one of the above"`, hi: `"उपर्युक्त में से एक से अधिक"`
     Set `correct = 4`, set `isStarred = true`, and note both valid options inside `bookExplanation`.
   - If marked with dual answers like `(b) & (d)`, set `correct` to the commission's official accepted option, set `isStarred = true`, and note both valid options inside `bookExplanation`.
   - For all normal non-starred questions, set `isStarred = false`.
4. EXACT EXAM & YEAR TAGGING (NO DOTS):
   - Always write `BPSC` (never `B.P.S.C.`), `64th BPSC`, `71st BPSC`, `BPSC CDPO`, `BPSC BAO`, `BSSC`, `RRB NTPC`, `RRB Group D`, `RRB ALP`, `SSC CGL`, `SSC CHSL`.
   - Normalize ALL Bihar Teacher / Headmaster / Shikshak exams cleanly into the TRE series:
     * `TRE-3` / July 2024 / Headmaster 2024 -> `BPSC TRE 3.0`, year `2024`
     * `TRE-4` -> `BPSC TRE 4.0`
     * `Teacher` / `School Teacher` / `Headmaster` / `प्रधानाध्यापक` / `प्रधान शिक्षक` in Aug 2023 -> `BPSC TRE 1.0`, year `2023`
     * `Teacher` / `School Teacher` / `Headmaster` in Dec 2023 -> `BPSC TRE 2.0`, year `2023`
     * Any other BPSC Teacher / Headmaster / Head Teacher exam -> `BPSC TRE`
   - Put exact stage/shift if printed in `stage` / `shift`, exact date in `date`, and 4-digit year in `year` (fallback: "{fallback_year}").
5. CONCISE `bookExplanation` (2-3 crisp sentences in BOTH `en` and `hi`):
   - Summarize the book's exact answer justification and key facts cleanly (NEVER copy "उपर्युक्त प्रश्न की व्याख्या देखें" — write the standalone fact directly).
   - Use ONLY clean Unicode math/chemistry (`×`, `÷`, `→`, `²`, `₂`, `H₂SO₄`, `SO₂`, `°C`), NEVER LaTeX (`$`, `\\frac`).
6. STRICT MASTER SYLLABUS CLASSIFICATION:
   - `subject`: strictly one of {json.dumps(ALLOWED_SUBJECTS)}.
   - `subSubject` (REQUIRED for large subjects):
     * If `subject == "Science"` -> strictly one of `"Physics"`, `"Chemistry"`, `"Biology"`, `"Space & Tech"`.
     * If `subject == "History"` -> strictly one of `"Ancient"`, `"Medieval"`, `"Modern"`.
     * If `subject == "Geography"` -> strictly one of `"Indian"`, `"World"`, `"Physical & Env"`.
     * For all other subjects (`Polity`, `Economy`, `Current Affairs`, `English Language`, `Hindi Language`) -> `""`.
   - `topic`: MUST be copied **EXACTLY VERBATIM** from the STRICT LOCKED MASTER SYLLABUS list above! Never combine two subjects (like `Chemistry (Sound)`) and never invent custom chapter names.
   - `difficulty`: `"Easy"`, `"Moderate"`, or `"Hard"`.
   - `correct`: 0-based index (0=A, 1=B, 2=C, 3=D, 4=E). Preserve original `qNum`. Double-check that `options.en` and `options.hi` have the exact same number of items and exact same option order!"""

    return switcher.generate_extracted(
        [types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"), prompt],
        deadline_ts=deadline_ts,
        temperature=0.15,
        prefer_alternate=prefer_alternate,
    )


# ================= MAIN PIPELINE =================
def main():
    run_start = time.time()
    deadline_ts = run_start + MAX_RUN_SECONDS
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    DONE_DIR.mkdir(parents=True, exist_ok=True)

    migrated = migrate_if_needed()

    master = load_all_questions()
    progress = load_progress()
    clean_trial_entries(master, progress)

    pdfs = sorted(RAW_DIR.glob("*.pdf"))
    if not pdfs:
        msg = "Migration complete! " if migrated else ""
        print(f"📭 {msg}No PDF files found in raw_pdfs/. Master Bank: {len(master)} Questions across sharded data/*.js.", flush=True)
        return

    api_key = os.environ.get("GEMINI_API_KEY", "")

    if AGENT_MODE in ("smart_route", "lite_micro"):
        current_tier = "lite"
        switcher = CleanModelSwitcher(api_key, LITE_MODELS, "LITE-TIER", LITE_TIMEOUT_SEC)
        cur_sleep = LITE_SLEEP_SEC
    else:
        current_tier = "high"
        switcher = CleanModelSwitcher(api_key, HIGH_MODELS, "HIGH-TIER", HIGH_TIMEOUT_SEC)
        cur_sleep = HIGH_SLEEP_SEC

    print(
        f"📊 Master Bank: {len(master)} Qs | Queued PDFs: {len(pdfs)} | "
        f"Mode: [{AGENT_MODE}] (Syllabus-Locked Sliding-Window Extractor on {switcher.tier_label}) | Max Pages This Run: {MAX_PAGES_PER_RUN}",
        flush=True,
    )

    pages_done_this_run = 0
    total_added, total_updated, total_dups = 0, 0, 0
    page_logs = []
    stop_all = False

    try:
        for pdf_path in pdfs:
            if stop_all:
                break

            fname = pdf_path.name
            fallback_exam, fallback_year, slug, locked_subject = detect_exam_meta(fname)
            total_pages = len(PdfReader(str(pdf_path)).pages)
            state = get_pdf_state(progress, fname)
            page = state["page"]
            last_subject = locked_subject or state["last_subject"]
            last_sub_subject = state["last_sub_subject"]
            last_topic = state["last_topic"]

            mode_lbl = f"STRICT LOCK -> {locked_subject}" if locked_subject else "AUTONOMOUS MIXED / PAPER MODE"
            print(
                f"\n📘 Processing: {fname} | Default Exam: {fallback_exam} | "
                f"Subject Mode: [{mode_lbl}] | Pages: {page + 1}..{total_pages}",
                flush=True,
            )

            completed_pdf = True

            while page < total_pages:
                elapsed = time.time() - run_start
                if pages_done_this_run >= MAX_PAGES_PER_RUN or elapsed >= MAX_RUN_SECONDS - 15:
                    reason = f"time guard ({int(elapsed)}s)" if elapsed >= MAX_RUN_SECONDS - 15 else f"page limit ({MAX_PAGES_PER_RUN})"
                    print(f"⏸️ Reached {reason}. Progress safely saved — click Run workflow to auto-resume!", flush=True)
                    completed_pdf = False
                    stop_all = True
                    break

                end_page = min(page + PAGES_PER_CHUNK, total_pages)
                chunk_bytes, has_prev_context = extract_sliding_window_bytes(pdf_path, page)
                win_lbl = f"Ref p.{page} + Target p.{page + 1}" if has_prev_context else f"Target p.{page + 1}"
                print(
                    f"  🤖 [{switcher.tier_label}] Reading {fname} [{win_lbl}/{total_pages}] [{switcher.active_model}]...",
                    flush=True,
                )

                try:
                    extracted, used_model = run_precision_extract(
                        switcher,
                        chunk_bytes,
                        has_prev_context,
                        deadline_ts,
                        fallback_exam,
                        fallback_year,
                        locked_subject,
                        last_subject,
                        last_sub_subject,
                        last_topic,
                    )

                    if not extracted and current_tier == "lite" and (deadline_ts - time.time()) > 30:
                        print("     🔁 Got 0 Qs on first pass — retrying once on alternate Lite model...", flush=True)
                        time.sleep(cur_sleep)
                        extracted, used_model = run_precision_extract(
                            switcher,
                            chunk_bytes,
                            has_prev_context,
                            deadline_ts,
                            fallback_exam,
                            fallback_year,
                            locked_subject,
                            last_subject,
                            last_sub_subject,
                            last_topic,
                            prefer_alternate=True,
                        )

                    print(f"     ↳ Extracted {len(extracted)} Qs via [{used_model}]", flush=True)

                    added, updated, dups = 0, 0, 0
                    if extracted:
                        added, updated, dups = sanitize_and_merge(
                            master,
                            extracted,
                            fallback_exam,
                            fallback_year,
                            slug,
                            page + 1,
                            locked_subject,
                        )
                        total_added += added
                        total_updated += updated
                        total_dups += dups
                        print(
                            f"     ↳ Saved to sharded data/! (+{added} new, {updated} updated, {dups} protected dups | Total: {len(master)})",
                            flush=True,
                        )

                        last_item = extracted[-1]
                        if isinstance(last_item, dict):
                            last_subject = locked_subject or str(last_item.get("subject") or last_subject).strip()
                            if last_subject in ("Science", "History", "Geography"):
                                last_sub_subject = infer_sub_subject({
                                    "subject": last_subject,
                                    "subSubject": last_item.get("subSubject", ""),
                                    "topic": last_item.get("topic", ""),
                                    "q": last_item.get("q", {}),
                                })
                            else:
                                last_sub_subject = ""
                            if last_item.get("topic"):
                                _, canon_t = match_syllabus_topic(last_subject, last_sub_subject, str(last_item["topic"]))
                                last_topic = canon_t or str(last_item["topic"]).strip()

                    page_logs.append(f"{fname} p.{page + 1} [{used_model}] -> +{added} new ({last_subject}{f' › {last_sub_subject}' if last_sub_subject else ''})")
                    page = end_page
                    progress[fname] = {
                        "page": page,
                        "last_subject": last_subject,
                        "last_sub_subject": last_sub_subject,
                        "last_topic": last_topic,
                    }
                    save_all_questions(master)
                    save_progress(progress)
                    pages_done_this_run += 1
                    time.sleep(cur_sleep)

                except TimeoutError as te:
                    code = str(te)
                    if code == "TIME_GUARD_REACHED":
                        print("⏸️ Reached 20-minute safety guard. Completed pages safely saved!", flush=True)
                        completed_pdf = False
                        stop_all = True
                        break
                    if code == "SERVER_OVERLOADED_503":
                        print(f"⚠️ [{switcher.tier_label}] Servers busy (503). Safely saved — retry after a few mins!", flush=True)
                        completed_pdf = False
                        stop_all = True
                        break
                    if current_tier == "high" and AGENT_MODE == "auto_hybrid":
                        print("\n" + "!" * 68, flush=True)
                        print("🔓 ALL HIGH MODELS HIT DAILY QUOTA! Switching Extractor to Tier 2: Lite.", flush=True)
                        print("!" * 68 + "\n", flush=True)
                        current_tier = "lite"
                        switcher = CleanModelSwitcher(api_key, LITE_MODELS, "LITE-TIER", LITE_TIMEOUT_SEC)
                        cur_sleep = LITE_SLEEP_SEC
                        continue
                    print(f"🛑 All [{switcher.tier_label}] buckets hit daily quota. Completed pages safely saved!", flush=True)
                    completed_pdf = False
                    stop_all = True
                    break

                except Exception as e:
                    print(f"❌ Error on {fname} page {page + 1}: {e}", flush=True)
                    completed_pdf = False
                    stop_all = True
                    break

            if completed_pdf and page >= total_pages:
                dest = DONE_DIR / fname
                shutil.move(str(pdf_path), str(dest))
                progress.pop(fname, None)
                save_progress(progress)
                print(f"🎉 Finished {fname} completely! Moved to done_pdfs/{fname}", flush=True)
    finally:
        if page_logs:
            print("\n" + "=" * 68, flush=True)
            print(f"📋 EXTRACTED PAGES SUMMARY ({len(page_logs)} pages):", flush=True)
            print("=" * 68, flush=True)
            for idx, ln in enumerate(page_logs, start=1):
                print(f"{idx}. {ln}", flush=True)
            print("=" * 68, flush=True)

        print(
            f"\n✅ Extractor Run Summary: {pages_done_this_run} Pages | +{total_added} New | "
            f"{total_updated} Updated | {total_dups} Enriched Dups Protected | "
            f"Master Bank: {len(master)} Qs | Elapsed: {int(time.time() - run_start)}s",
            flush=True,
        )


if __name__ == "__main__":
    main()
