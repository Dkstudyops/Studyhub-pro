import json
import os
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from pydantic import BaseModel
from google import genai
from google.genai import types

# Ensure scripts/ is importable whether invoked from repo root or scripts/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_store import load_all_questions, migrate_if_needed, save_all_questions

# ================= CONFIGURATION =================
ROOT = Path(__file__).resolve().parent.parent
PROGRESS_FILE = ROOT / "scripts" / "enrich_progress.json"

SKIP_SUBJECTS = {"english language", "hindi language"}

# Auto-detect & re-upgrade earlier enriched questions missing Examiner's Trap Zone
UPGRADE_LEGACY_TRAP = os.environ.get("UPGRADE_LEGACY_TRAP", "true").strip().lower() != "false"

ENRICH_MODE = os.environ.get("ENRICH_MODE", "smart_route").strip().lower()
ENRICH_ORDER = os.environ.get("ENRICH_ORDER", "newest_first").strip().lower()
SUBJECT_FILTER = os.environ.get("SUBJECT_FILTER", "all").strip().lower()
ENABLE_LIVE_SEARCH = os.environ.get("ENABLE_LIVE_SEARCH", "true").strip().lower() != "false"

if ENRICH_MODE not in (
    "smart_route",
    "deep_high_only",
    "std_lite_only",
    "refresh_dynamic_data",
    "auto_hybrid",
    "full_power",
    "lite_micro",
):
    ENRICH_MODE = "smart_route"

# Tier 1: Full-Power High Models (only active buckets)
HIGH_MODELS = [
    "gemini-4-hydrogen",
    "gemini-helium",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
]
HIGH_BATCH_SIZE = 4         # 4 Qs/call saves calls while keeping full 360° depth
HIGH_SLEEP_SEC = 12.5       # Gentle spacing for 5 RPM free-tier limit
HIGH_TIMEOUT_SEC = 135      # Per-call timeout for 4-Q bilingual JSON output

# Tier 2: High-Volume Lite Models (1 Q/call for full 360° depth & zero fatigue)
LITE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]
LITE_BATCH_SIZE = 1
LITE_SLEEP_SEC = 3.2
LITE_TIMEOUT_SEC = 90

# Tavily Search API (1,000 free searches/month; 0 Gemini API calls spent on search!)
TAVILY_ENDPOINT = "https://api.tavily.com/search"
TAVILY_TIMEOUT_SEC = 20

if os.environ.get("MAX_QUESTIONS"):
    MAX_QUESTIONS_PER_RUN = max(1, int(os.environ["MAX_QUESTIONS"]))
elif os.environ.get("MAX_BATCHES"):
    default_bs = LITE_BATCH_SIZE if ENRICH_MODE in ("lite_micro", "std_lite_only") else HIGH_BATCH_SIZE
    MAX_QUESTIONS_PER_RUN = max(1, int(os.environ["MAX_BATCHES"]) * default_bs)
else:
    MAX_QUESTIONS_PER_RUN = 100

MAX_RUN_SECONDS = 1200      # 20-min global clean stop guard (big buffer before 35-min GitHub limit)
PHASE1_MAX_SECONDS = 510    # 8.5-min cap for Phase 1 (High) in smart_route when Standard Qs are waiting

OPT_TAGS = ["A", "B", "C", "D", "E"]
HI_TAGS = ["क", "ख", "ग", "घ", "ङ"]
HI_ALT_TAGS = ["अ", "ब", "स", "द", "इ"]

EN_CONF_KEYS = ("confusion killer",)
EN_TRAP_KEYS = ("examiner's trap zone", "examiner’s trap zone", "examiner trap zone", "trap zone")
HI_CONF_KEYS = ("कन्फ़्यूज़न किलर", "कन्फ्यूजन किलर", "confusion killer")
HI_TRAP_KEYS = ("एग्ज़ामिनर ट्रैप ज़ोन", "एग्जामिनर ट्रैप जोन", "ट्रैप ज़ोन", "ट्रैप जोन", "trap zone")

ROBOTIC_BULLET_PREFIX_RX = re.compile(
    r"(?:^|<br>)\s*[•\-\*]?\s*(?:<b>)?\s*(?:Direct\s+Answer(?:\s*(?:&|and)\s*Latest\s*(?:Data|Update))?|Then\s+vs\.?\s+Now(?:\s+Clarity)?|Exam\s+Impact|सीधा\s+उत्तर(?:\s*(?:और|एवं)\s*ताज़ा\s*(?:आँकड़ा|अपडेट))?|तब\s+बनाम\s+अब)\s*:?",
    re.IGNORECASE,
)

CHATBOT_META_RX = re.compile(
    r"(?:giving\s+you\s+a\s+clean|helps?\s+you\s+(?:remember|memorize)|you\s+can\s+easily\s+remember|in\s+a\s+single\s+story|इस\s+तरह\s+एक\s+ही\s+कहानी\s+में|आसानी\s+से\s+याद\s+हो\s+जाती\s+है|याद\s+रखने\s+में\s+आसानी\s+होती\s+है|आपको\s+आसानी\s+से\s+याद)",
    re.IGNORECASE,
)

# Compact built-in verified India reference sheet (used alongside Tavily or as safety net)
VERIFIED_INDIA_BENCHMARKS = (
    "• India Coastline (April 2025 official NHO / Survey of India GIS revision): Total = 11,098.81 km "
    "(revised up from 1970s benchmark 7,516.6 km; traditional NCERT mainland-only approx = 6,100 km). "
    "Longest overall (UT): Andaman & Nicobar Islands = 3,083.50 km; Longest among States: Gujarat = 2,340.62 km. "
    "Coastal coverage: 9 States + 4 UTs. Land frontier: 15,200 km.\n"
    "• Census 2011 (Final — latest completed decennial census in India): India Sex Ratio = 943, Child Sex Ratio (0–6) = 919; "
    "Bihar Sex Ratio = 918 (down from 919 in 2001), Bihar Child Sex Ratio = 935 (down from 942 in 2001); "
    "Bihar Highest Sex Ratio = Gopalganj (1,021), Lowest = Munger (876). Second largest spoken language in India after Hindi = Bengali.\n"
    "• States & UTs: 28 States and 8 Union Territories (since Jan 2020 merger of Dadra & Nagar Haveli and Daman & Diu).\n"
    "• Polity & Economy Benchmarks: 106th Constitutional Amendment Act, 2023 (Nari Shakti Vandan Adhiniyam — 33% women's reservation in Lok Sabha & State Assemblies); "
    "Supreme Court sanctioned strength = 34 judges (1 CJI + 33 judges); 16th Finance Commission chaired by Dr. Arvind Panagariya (award period 2026–31); "
    "RBI Monetary Policy inflation target = 4% (±2% tolerance band, 2%–6%) measured on CPI-Combined (published by NSO, MoSPI; WPI is published by DPIIT, Ministry of Commerce & Industry); "
    "GST Council established under Article 279A (101st Amendment Act, 2016) chaired by the Union Finance Minister."
)


# ================= DYNAMIC CURRENT FINANCIAL YEAR WINDOW =================
def get_latest_fy_window() -> dict:
    """Computes current calendar year & latest Indian Union Budget / Financial Year window dynamically."""
    now = datetime.utcnow()
    yr = now.year
    mo = now.month
    if mo >= 2:
        prev_fy = f"{yr - 1}-{str(yr)[-2:]}"
        curr_fy = f"{yr}-{str(yr + 1)[-2:]}"
    else:
        prev_fy = f"{yr - 2}-{str(yr - 1)[-2:]}"
        curr_fy = f"{yr - 1}-{str(yr)[-2:]}"
    fresh_years = sorted({str(yr - 1), str(yr), str(yr + 1), "2025", "2026", "2027"})
    return {
        "year": yr,
        "prev_fy": prev_fy,
        "curr_fy": curr_fy,
        "fy_label": f"FY {prev_fy} / {curr_fy}",
        "fresh_years": fresh_years,
    }


def strip_old_years_for_search(text: str, cur_year: int) -> str:
    """
    Removes historical/past PYQ years (e.g., '2017-18', 'in the financial year 2021-22', '1994')
    so Tavily searches for the CURRENT financial year / latest official data instead of old articles!
    """
    s = str(text or "")
    cutoff = cur_year - 1  # Keep only cur_year-1, cur_year, cur_year+1

    def _replace_year_span(m):
        y = int(m.group("y"))
        return m.group(0) if y >= cutoff else " "

    # Strip phrases like "in the financial year 2021-22" or "during 2017-18"
    s = re.sub(
        r"\b(?:in|for|during|of|as\s+per)?\s*(?:the\s+)?(?:financial\s+year|fiscal\s+year|FY|F\.Y\.|year)?\s*(?P<y>(?:19\d{2}|20\d{2}))(?:\s*[-–/]\s*\d{2,4})?\b",
        _replace_year_span,
        s,
        flags=re.IGNORECASE,
    )
    # Also strip Hindi past year markers like "वित्तीय वर्ष 2021-22 में"
    s = re.sub(
        r"(?:वित्तीय\s+वर्ष|वित्त\s+वर्ष|वर्ष)\s*(?P<y>(?:19\d{2}|20\d{2}))(?:\s*[-–/]\s*\d{2,4})?\s*(?:में|के|का|की)?",
        _replace_year_span,
        s,
    )
    # Strip MCQ boilerplate phrases that pollute search results
    s = re.sub(
        r"\b(?:which\s+of\s+the\s+following\s+(?:was|were|is|are)\s+(?:not\s+)?(?:included\s+in|true|correct)?|what\s+was|what\s+were|consider\s+the\s+following\s+statements?)\b",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"[?؟]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" ,;:-")


# ================= STRICT OUTPUT SCHEMA =================
class BilingualText(BaseModel):
    en: str
    hi: str


class EnrichedItem(BaseModel):
    id: str
    whyCorrect: BilingualText
    whyWrong: BilingualText
    keyTakeaway: BilingualText
    didYouKnow: BilingualText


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


# ================= TAVILY LIVE WEB SEARCH HELPER (0 GEMINI CALLS!) =================
class TavilySearchHelper:
    """
    Runs ONLY for questions flagged as time-sensitive dynamic data (coastline, census, ISFR forest
    report, mineral/crop production, constitutional amendments, current RBI/budget/survey stats).
    Automatically strips old PYQ years ('2017-18', '2021-22') before searching so Tavily returns
    CURRENT FY / latest official data instead of old articles! (0 Gemini API calls!)
    """
    def __init__(self, api_key: str):
        self.api_key = (api_key or "").strip()
        self.disabled = False
        self.search_calls_made = 0
        if not self.api_key:
            self.disabled = True
            print("ℹ️ [TAVILY] TAVILY_API_KEY secret not set — dynamic Qs will use built-in benchmarks & model knowledge.", flush=True)
        else:
            print("🌐 [TAVILY] Live Web Search enabled for dynamic data questions (0 Gemini calls used for search).", flush=True)

    def _build_query(self, q: dict, fy_win: dict) -> str:
        q_pair = extract_text_pair(q.get("q"))
        q_text = _plain_text(q_pair["en"]) or _plain_text(q_pair["hi"])
        q_text = re.sub(r"\s*\([aA]\)\s+.*$", "", q_text).strip()
        cleaned_core = strip_old_years_for_search(q_text, fy_win["year"])
        cleaned_core = cleaned_core[:190] or q_text[:190]

        subj = str(q.get("subject") or "").strip().lower()
        yr = fy_win["year"]
        fy_pair = f"FY {fy_win['prev_fy']} {fy_win['curr_fy']}"
        q_low = q_text.lower()

        if "bihar" in q_low or "बिहार" in q_low:
            if subj == "economy":
                suffix = f"Bihar India latest official data {fy_pair} Bihar Budget Economic Survey"
            else:
                suffix = f"Bihar India latest official data {yr - 1} {yr}"
        elif subj == "economy":
            suffix = f"India latest official data {fy_pair} Union Budget Economic Survey RBI PIB"
        elif subj == "polity":
            suffix = f"India Constitution latest official update {yr - 1} {yr}"
        else:
            suffix = f"India latest official data {yr - 1} {yr}"

        return f"{cleaned_core} {suffix}".strip()[:360]

    def _search_one(self, query: str) -> dict | None:
        payload = json.dumps({
            "api_key": self.api_key,
            "query": query,
            "search_depth": "basic",
            "include_answer": True,
            "max_results": 3,
        }).encode("utf-8")

        req = urllib.request.Request(
            TAVILY_ENDPOINT,
            data=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=TAVILY_TIMEOUT_SEC) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)

    def fetch_updates_for_questions(self, dynamic_qs: list[dict], deadline_ts: float) -> str:
        if not ENABLE_LIVE_SEARCH or self.disabled or not dynamic_qs:
            return ""
        if deadline_ts - time.time() <= 45:
            return ""

        fy_win = get_latest_fy_window()
        brief_blocks = []

        for q in dynamic_qs:
            if self.disabled or (deadline_ts - time.time()) <= 35:
                break

            qid = str(q.get("id") or "")
            query = self._build_query(q, fy_win)
            try:
                data = self._search_one(query)
                if not isinstance(data, dict):
                    continue
                self.search_calls_made += 1

                lines = [f"ID: {qid} (Live Query: {query[:110]})"]
                ans = str(data.get("answer") or "").strip()
                if ans:
                    lines.append(f"  Summary: {ans[:520]}")

                for res in (data.get("results") or [])[:2]:
                    title = str(res.get("title") or "").strip()
                    snippet = re.sub(r"\s+", " ", str(res.get("content") or "")).strip()[:280]
                    if snippet:
                        lines.append(f"  Source ({title[:70]}): {snippet}")

                if len(lines) > 1:
                    brief_blocks.append("\n".join(lines))

                time.sleep(0.35)

            except urllib.error.HTTPError as he:
                code = he.code
                if code in (401, 403):
                    print(f"🚫 [TAVILY] Invalid API key (HTTP {code}) — disabling Tavily for this run.", flush=True)
                    self.disabled = True
                    break
                if code in (429, 432, 433):
                    print(f"🛑 [TAVILY] Monthly quota/rate limit reached (HTTP {code}) — disabling Tavily for rest of run.", flush=True)
                    self.disabled = True
                    break
                print(f"   ⚠️ [TAVILY] HTTP {code} on {qid}; skipping web search for this item.", flush=True)
            except Exception as e:
                short_err = str(e).replace("\n", " ")[:140]
                print(f"   ⚠️ [TAVILY] Search error on {qid} ({short_err}); skipping item.", flush=True)

        if brief_blocks:
            print(
                f"   🌐 [TAVILY] Verified latest web data for {len(brief_blocks)}/{len(dynamic_qs)} dynamic Q(s) "
                f"(Total Tavily calls this run: {self.search_calls_made})",
                flush=True,
            )
            return "\n\n".join(brief_blocks)[:4400]
        return ""


# ================= STICKY HEALTHY TIERED MODEL SWITCHER =================
class CleanModelSwitcher:
    def __init__(
        self,
        api_key: str,
        models: list[str],
        tier_label: str,
        batch_size: int,
        call_timeout_sec: int,
        max_busy_streak: int = 8,
    ):
        key = api_key.strip()
        if not key:
            raise ValueError("GEMINI_API_KEY secret is empty!")

        self.client = genai.Client(api_key=key)
        self.tier_label = tier_label
        self.batch_size = batch_size
        self.call_timeout_sec = call_timeout_sec
        self.max_busy_streak = max_busy_streak
        self.models = list(models)
        self.dead_models = set()
        self.exhausted_models = set()
        self.cooldown_until = {}
        self.quota_hits = {}
        self.active_model = self.models[0]
        print(
            f"🚀 Tier: [{tier_label}] | Batch Size: {batch_size} Q/call | "
            f"Call Timeout: {call_timeout_sec}s | Busy Cutoff: {max_busy_streak} | Models: {self.models}",
            flush=True,
        )

    def has_remaining_models(self) -> bool:
        return any(m not in self.dead_models and m not in self.exhausted_models for m in self.models)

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

    def generate_enriched(
        self,
        prompt: str,
        phase_deadline_ts: float,
        global_deadline_ts: float,
        single_item: bool,
    ) -> tuple[list, str]:
        attempts = 0
        busy_streak = 0
        max_attempts = max(16, len(self.models) * 5)
        schema = EnrichedItem if single_item else list[EnrichedItem]
        is_capped_phase = phase_deadline_ts < global_deadline_ts - 5

        while attempts < max_attempts:
            now = time.time()
            global_rem = global_deadline_ts - now
            phase_rem = phase_deadline_ts - now
            if global_rem <= 15:
                raise TimeoutError("TIME_GUARD_REACHED")
            if is_capped_phase and phase_rem <= 15:
                raise TimeoutError("PHASE_CAP_REACHED")

            model_name, wait_sec = self._pick_next_model()
            if not model_name:
                raise TimeoutError("ALL_MODELS_QUOTA_REACHED")

            if wait_sec > 0:
                if wait_sec + 15 >= global_rem:
                    raise TimeoutError("TIME_GUARD_REACHED")
                if is_capped_phase and wait_sec + 15 >= phase_rem:
                    raise TimeoutError("PHASE_CAP_REACHED")
                if wait_sec > 70 and self.tier_label == "HIGH-TIER":
                    raise TimeoutError("SERVER_OVERLOADED_503")
                wait_sec = min(wait_sec, 65)
                print(f"⏳ [{self.tier_label}] Models cooling down. Waiting {wait_sec}s for {model_name}...", flush=True)
                time.sleep(wait_sec)

            if model_name != self.active_model:
                print(f"🔄 [{self.tier_label}] Switching model: {self.active_model} → {model_name}", flush=True)
                self.active_model = model_name

            eff_rem = min(global_deadline_ts, phase_deadline_ts) - time.time()
            call_budget = min(self.call_timeout_sec, max(10, int(eff_rem) - 10))
            attempts += 1
            try:
                def _do_call():
                    return self.client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=schema,
                            temperature=0.25,
                            max_output_tokens=16384 if single_item else 65536,
                        ),
                    )

                resp = call_with_timeout(_do_call, call_budget)
                self.quota_hits[model_name] = 0
                busy_streak = 0
                if resp.parsed:
                    if single_item:
                        return [resp.parsed.model_dump()], model_name
                    return [item.model_dump() for item in resp.parsed], model_name
                return parse_json_items(resp.text or "", single_item), model_name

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
                        print(f"🛑 [{self.tier_label}] Daily quota exhausted on {model_name}; switching to next model in this tier.", flush=True)
                        self.exhausted_models.add(model_name)
                    else:
                        print(f"⏳ [{self.tier_label}] Rate limit (429 #{hits}) on {model_name}; cooling 65s & staying in {self.tier_label}...", flush=True)
                        self.cooldown_until[model_name] = time.time() + 65
                elif any(k in msg for k in ("503", "unavailable", "overloaded", "500", "internal", "deadline", "timed out")):
                    busy_streak += 1
                    cool = 180 if self.tier_label == "HIGH-TIER" else 40
                    print(f"⚠️ [{self.tier_label}] Server busy/slow ({model_name}) [#{busy_streak}/{self.max_busy_streak}]: {short_err} — cooling {cool}s & switching...", flush=True)
                    self.cooldown_until[model_name] = time.time() + cool
                    if busy_streak >= self.max_busy_streak:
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
def parse_json_items(raw_text: str, single_item: bool) -> list:
    txt = (raw_text or "").strip()
    txt = re.sub(r"^```(?:json|javascript)?\s*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s*```$", "", txt)
    try:
        data = json.loads(txt)
        if isinstance(data, dict):
            return [data]
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        pass
    start = txt.find("{" if single_item else "[")
    end = txt.rfind("}" if single_item else "]")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(txt[start : end + 1])
            return [data] if isinstance(data, dict) else (data if isinstance(data, list) else [])
        except json.JSONDecodeError:
            pass
    return []


def load_master_questions() -> list:
    migrate_if_needed()
    return load_all_questions()


def save_master_questions(questions: list):
    save_all_questions(questions)


def load_enrich_progress() -> tuple[set, set]:
    if not PROGRESS_FILE.exists():
        return set(), set()
    try:
        data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        return set(data.get("enriched_ids", [])), set(data.get("dynamic_refreshed_ids", []))
    except Exception:
        return set(), set()


def save_enrich_progress(done_ids: set, dynamic_refreshed_ids: set):
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "360_deep_mentor_v6.1_fresh_dynamic_all_subjects",
        "enriched_count": len(done_ids),
        "enriched_ids": sorted(done_ids),
        "dynamic_refreshed_count": len(dynamic_refreshed_ids),
        "dynamic_refreshed_ids": sorted(dynamic_refreshed_ids),
    }
    PROGRESS_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def clean_option_display(text: str) -> str:
    if not text:
        return ""
    s = str(text)
    s = re.sub(
        r"\s*\[[^\]]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित|\(\*\))[^\]]*\]",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\s*\([^\)]*(?:BPSC\s*Starred|Starred|स्टार[\s\-]*चिह्नित|Flawed|त्रुटिपूर्ण|Disputed|विवादित)[^\)]*\)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\s*\(\*\)\s*", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def format_rich_html(text: str) -> str:
    if not text:
        return ""
    s = str(text).strip()
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = s.replace("$$", "").replace("$", "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+•\s+", "\n• ", s)

    # Split ONLY true Option headers (ending with ':'), NEVER mid-sentence references like "Incorrect. Option B (11.7%) is exact..."
    s = re.sub(
        r"([.।;])\s+((?:<b>\s*)?(?:Options?\s+\(?[A-E]\)?(?:\s*\([^)\n]{1,70}\))?\s*(?:</b>)?\s*:|विकल्प\s*\(?[a-eA-Eक-ङअ-इ]\)?(?:\s*\([^)\n]{1,70}\))?\s*(?:</b>)?\s*:))",
        r"\1\n• \2",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"([^\n•>])\s+(<b>\s*(?:Options?\s+\(?[A-E]\)?|विकल्प\s*\(?[a-eA-Eक-ङअ-इ]\)?)(?:\s*\([^)\n]{1,70}\))?\s*:)",
        r"\1\n• \2",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"([^\n•>])\s+((?:<b>\s*)?(?:360°?\s*(?:Revision|रिवीज़न|रिवीजन)|Confusion\s*Killer|कन्फ़्यूज़न\s*किलर|कन्फ्यूजन\s*किलर|Examiner'?s?\s*Trap\s*Zone|एग्ज़ामिनर(?:'स| का)?\s*ट्रैप\s*ज़ोन|एग्जामिनर\s*ट्रैप\s*जोन|Trap\s+\d+\s*:|ट्रैप\s+\d+\s*:))",
        r"\1\n\2",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"([^\n•>])\s+(<b>\s*(?:Myth|Common\s*Mistake|Reality|Truth|भ्रम|सबसे\s*आम\s*गलती|आम\s*गलती|सत्य)\s*:)",
        r"\1\n\2",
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


def extract_text_pair(val) -> dict:
    if isinstance(val, dict):
        return {"en": str(val.get("en") or ""), "hi": str(val.get("hi") or "")}
    s = str(val or "")
    return {"en": s, "hi": s}


def _plain_text(html_s: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", str(html_s or ""))
    return re.sub(r"\s+", " ", txt).strip()


def _find_first(low: str, keys: tuple[str, ...]) -> int:
    hits = [low.find(k) for k in keys if low.find(k) != -1]
    return min(hits) if hits else -1


# ================= LOCAL ZERO-CALL DYNAMIC DATA DETECTOR (SMART QUOTA SAVER) =================
def is_dynamic_data_question(q: dict) -> tuple[bool, str]:
    """
    Detects ONLY questions whose figures, rankings, surveys, counts, or rules change over time.
    Static History, Physics/Chemistry/Biology concepts, and pure conceptual/definitional Economy
    questions return (False, "") so Tavily quota is NEVER wasted! (0 API calls!)
    """
    subj = str(q.get("subject") or "").strip().lower()
    if subj == "history":
        return False, ""

    q_pair = extract_text_pair(q.get("q"))
    q_en = _plain_text(q_pair["en"])
    q_hi = _plain_text(q_pair["hi"])
    q_comb = f"{q_en} {q_hi}".lower()
    topic_low = str(q.get("topic") or "").lower()
    full_ctx = f"{q_comb} {topic_low}"

    geo_dynamic = (
        "coastline", "coastal length", "तटरेखा", "तटीय लंबाई", "समुद्र तट की लंबाई",
        "census", "जनगणना", "population", "जनसंख्या", "literacy", "साक्षरता",
        "sex ratio", "लिंगानुपात", "urbanization", "नगरीकरण", "density of population", "जनसंख्या घनत्व",
        "forest cover", "forest report", "isfr", "वन क्षेत्र", "वनावरण", "वन रिपोर्ट",
        "largest producer", "leading producer", "top producer", "highest producer", "reserves of",
        "सबसे बड़ा उत्पादक", "प्रमुख उत्पादक", "अग्रणी उत्पादक", "सर्वाधिक उत्पादन", "भंडार",
        "ramsar", "रामसर", "tiger reserve", "टाइगर रिज़र्व", "बाघ अभयारण्य", "tiger population",
        "national park", "राष्ट्रीय उद्यान", "biosphere reserve", "जैवमंडल", "world heritage", "विश्व धरोहर",
        "number of states", "how many states", "union territories", "कितने राज्य", "केंद्र शासित प्रदेश",
        "installed capacity", "renewable energy", "solar capacity", "nuclear power plant",
        "second largest language", "largest language", "spoken by", "सर्वाधिक बोली जाने वाली",
        "railways zone", "railway zone", "रेलवे जोन", "major ports", "प्रमुख बंदरगाह",
    )
    if subj != "economy" and any(k in full_ctx for k in geo_dynamic):
        return True, "Dynamic-Geo/Survey"

    # Economy: Smart split so pure definitions / committees / static theory NEVER burn Tavily calls!
    eco_always_dynamic = (
        "economic survey", "आर्थिक सर्वेक्षण",
        "union budget", "केंद्रीय बजट", "bihar budget", "बिहार बजट",
        "human development index", "hdi", "global hunger", "happiness index",
        "ease of doing", "rank of india", "india's rank", "भारत की रैंक", "भारत का स्थान", "सूचकांक",
        "maharatna", "navratna", "महारत्न", "नवरत्न",
        "public sector bank", "सार्वजनिक क्षेत्र के बैंक", "nationalized bank",
        "largest trading partner", "सबसे बड़ा व्यापारिक भागीदार", "top export", "top import",
        "highest fdi", "largest source of fdi", "foreign exchange reserve", "विदेशी मुद्रा भंडार",
        "present chairman", "present governor", "वर्तमान अध्यक्ष", "वर्तमान गवर्नर",
        "16th finance commission", "15th finance commission", "latest finance commission", "नवीनतम वित्त आयोग",
    )
    if any(k in q_comb for k in eco_always_dynamic):
        return True, "Dynamic-Economy"

    # Contextual Economy metrics: trigger Tavily ONLY when asking for actual numbers/rates/years/targets/rankings
    eco_metric_topics = (
        "gdp", "gnp", "gsdp", "per capita income", "प्रति व्यक्ति आय", "growth rate", "विकास दर",
        "tax-gdp", "tax-to-gdp", "tax to gdp", "कर-जीडीपी",
        "fiscal deficit", "राजकोषीय घाटा", "revenue deficit", "राजस्व घाटा",
        "inflation", "मुद्रास्फीति", "repo rate", "रेपो दर", "reverse repo", "crr", "slr",
        "budget", "बजट", "poverty", "गरीबी", "unemployment", "बेरोजगारी",
        "export", "import", "निर्यात", "आयात", "fdi", "msp", "न्यूनतम समर्थन मूल्य",
        "finance commission", "वित्त आयोग", "gst", "tax collection", "कर संग्रह",
        "agriculture share", "service sector share", "कृषि का योगदान", "सेवा क्षेत्र का योगदान",
    )
    eco_data_triggers = (
        "how much", "how many", "what is the percentage", "percentage of", "percent", "%",
        "कितना प्रतिशत", "कितने प्रतिशत", "कितनी है", "कितना है", "कितने हैं",
        "current", "present", "latest", "at present", "वर्तमान", "नवीनतम", "ताज़ा",
        "highest", "lowest", "largest", "top", "leading", "maximum", "minimum",
        "सर्वाधिक", "सबसे अधिक", "सबसे कम", "अग्रणी", "शीर्ष", "न्यूनतम", "अधिकतम",
        "target", "लक्ष्य", "rank", "रैंक", "share of", "हिस्सा", "योगदान",
        "billion", "trillion", "lakh crore", "करोड़", "अरब",
    )
    has_recent_year = bool(re.search(r"\b20(?:1\d|2\d)\b", q_comb))
    eco_static_concept_markers = (
        "committee", "समिति", "commission was set up", "who coined", "who gave", "किसने दिया",
        "what is meant by", "refers to", "is defined as", "का अर्थ है", "किसे कहते हैं", "से तात्पर्य",
        "five year plan", "पंचवर्षीय योजना", "curve", "वक्र", "law of", "नियम",
        "if rbi increases", "if rbi decreases", "when rbi", "यदि आरबीआई", "जब आरबीआई",
    )
    if subj == "economy":
        if any(k in q_comb for k in ("census", "जनगणना", "sex ratio", "लिंगानुपात", "literacy", "साक्षरता", "population", "जनसंख्या")):
            return True, "Dynamic-Economy/Census"
        if any(k in q_comb for k in eco_metric_topics):
            is_static_concept = any(m in q_comb for m in eco_static_concept_markers) and not has_recent_year
            if not is_static_concept and (has_recent_year or any(t in q_comb for t in eco_data_triggers)):
                return True, "Dynamic-Economy"

    pol_dynamic = (
        "how many amendments", "total amendments", "latest amendment", "constitutional amendment",
        "कुल संविधान संशोधन", "संविधान संशोधन", "नवीनतम संशोधन",
        "how many schedules", "अनुसूचियाँ", "eighth schedule", "आठवीं अनुसूची", "official languages",
        "number of judges", "strength of supreme court", "उच्चतम न्यायालय में न्यायाधीश", "न्यायाधीशों की संख्या",
        "how many high courts", "उच्च न्यायालयों की संख्या",
        "maximum strength", "total seats", "लोकसभा की सीट", "राज्यसभा की सीट", "seats in lok sabha", "seats in rajya sabha",
        "article 370", "अनुच्छेद 370", "jammu and kashmir", "जम्मू और कश्मीर",
        "women's reservation", "महिला आरक्षण", "nari shakti", "electoral bond", "इलेक्टोरल बॉन्ड",
        "national party", "राष्ट्रीय दल", "recognized national parties",
        "present chairman", "present chief", "वर्तमान अध्यक्ष", "वर्तमान मुख्य",
        "planning commission", "योजना आयोग", "bharatiya nyaya sanhita", "ipc", "crpc",
    )
    if subj == "polity" and any(k in full_ctx for k in pol_dynamic):
        return True, "Dynamic-Polity"

    if subj == "current affairs":
        return True, "Dynamic-CurrentAffairs"
    if subj == "science" and any(k in q_comb for k in ("chandrayaan", "gaganyaan", "aditya-l1", "isro", "चंद्रयान", "गगनयान", "आदित्य-एल1", "supercomputer", "सुपरकंप्यूटर")):
        return True, "Dynamic-Space/Tech"

    return False, ""


# ================= FRESHNESS DETECTOR FOR DYNAMIC QUESTIONS =================
def has_fresh_dynamic_update(wc_obj, orig_q: dict | None = None) -> bool:
    """
    Checks whether a dynamic question's `whyCorrect` box actually includes a current/latest
    official update (e.g., 2025 / 2026 / 2027 / FY 2025-26 / FY 2026-27 — or explicitly notes
    Census 2011 as the latest completed decennial census for census-only questions).
    Used BOTH in validate_360_quality AND as an auto stale-detector in refresh_dynamic_data!
    """
    wc_pair = extract_text_pair(wc_obj)
    en_txt = _plain_text(wc_pair["en"])
    hi_txt = _plain_text(wc_pair["hi"])
    if not en_txt or not hi_txt:
        return False

    fy_win = get_latest_fy_window()
    fresh_pat = re.compile(
        r"(?:\b(?:" + "|".join(re.escape(y) for y in fy_win["fresh_years"]) + r")\b|2024\s*[-–/]\s*25|2025\s*[-–/]\s*26|2026\s*[-–/]\s*27)"
    )
    if fresh_pat.search(en_txt) and fresh_pat.search(hi_txt):
        return True

    # Census-only exception: Census 2011 is still India's latest completed decennial census
    if orig_q:
        q_pair = extract_text_pair(orig_q.get("q"))
        q_low = f"{_plain_text(q_pair['en'])} {_plain_text(q_pair['hi'])}".lower()
        is_census_q = any(k in q_low for k in ("census", "जनगणना", "sex ratio", "लिंगानुपात", "literacy", "साक्षरता", "second largest language", "density of population", "जनसंख्या घनत्व"))
        if is_census_q:
            en_low, hi_low = en_txt.lower(), hi_txt.lower()
            en_ok = any(p in en_low for p in ("latest published", "latest completed", "latest decennial", "remains the latest", "still the latest"))
            hi_ok = any(p in hi_low for p in ("अंतिम प्रकाशित", "नवीनतम प्रकाशित", "अंतिम जनगणना", "अब तक की अंतिम", "नवीनतम जनगणना"))
            if en_ok and hi_ok:
                return True

    return False


# ================= LOCAL ZERO-CALL SMART ROUTING CLASSIFIER =================
def is_deep_analytical(q: dict) -> tuple[bool, str]:
    """
    Classifies a question locally (0 API calls) into:
      - (True, reason)  -> Route ONLY to HIGH-TIER models (4 Qs/call, never downgraded to Lite)
      - (False, reason) -> Route to LITE-TIER models (1 Q/call, full 360° prompt & quality gate)
    """
    is_dyn, dyn_reason = is_dynamic_data_question(q)
    if is_dyn:
        return True, dyn_reason

    q_pair = extract_text_pair(q.get("q"))
    q_en = _plain_text(q_pair["en"])
    q_hi = _plain_text(q_pair["hi"])
    q_comb = f"{q_en} {q_hi}".lower()

    opts = q.get("options", {})
    if isinstance(opts, list):
        opt_list = opts
    else:
        opt_list = (opts.get("en") or []) + (opts.get("hi") or [])
    opts_comb = " ".join(str(x or "") for x in opt_list).lower()
    full_comb = f"{q_comb} {opts_comb}"

    stmt_phrases = (
        "consider the following",
        "which of the following statements",
        "which of the above statements",
        "which of the above is/are",
        "statements given above",
        "कथनों पर विचार",
        "निम्नलिखित कथनों",
        "उपर्युक्त कथनों",
        "उपरोक्त कथनों",
    )
    if any(p in q_comb for p in stmt_phrases):
        return True, "Statement-Based"
    if (re.search(r"(?:^|[\s:।.;])1\.\s+", q_en) and re.search(r"[\s:।.;]2\.\s+", q_en)) or (
        re.search(r"(?:^|[\s:।.;])1\.\s+", q_hi) and re.search(r"[\s:।.;]2\.\s+", q_hi)
    ):
        return True, "Numbered-Statements"
    if any(p in opts_comb for p in ("1 only", "2 only", "both 1 and 2", "1 and 2 only", "केवल 1", "केवल 2", "1 और 2")):
        return True, "Statement-Options"

    if any(p in full_comb for p in ("assertion (a)", "reason (r)", "कथन (a)", "अभिकथन", "कारण (r)", "सही व्याख्या")):
        return True, "Assertion-Reason"

    if any(p in full_comb for p in (
        "list-i", "list-ii", "list i", "list ii", "match list", "correctly matched",
        "सूची-i", "सूची-ii", "सूची-1", "सूची-2", "सुमेलित",
        "chronological", "arrange the following", "कालानुक्रम", "कालक्रम", "व्यवस्थित कीजिए",
    )):
        return True, "Match/Chronology"

    if any(p in q_comb for p in (
        "not correct", "incorrect", "not true", "not matched", "not associated",
        "except", "सही नहीं", "असत्य", "सुमेलित नहीं", "गलत है", "नहीं है",
    )):
        return True, "Negative-Trap"

    if q.get("isStarred") or any(p in full_comb for p in ("starred (*)", "स्टार-चिह्नित", "flawed options", "त्रुटिपूर्ण विकल्प")):
        return True, "Starred-Dispute"

    if str(q.get("difficulty") or "").strip().lower() == "hard":
        return True, "Hard-Difficulty"
    if len(q_en) >= 165 or len(q_hi) >= 165:
        return True, "Long-Analytical"

    deep_concepts = (
        "fiscal deficit", "primary deficit", "monetary policy", "repo rate", "reverse repo", "stagflation",
        "inflation", "deflation", "money supply", "balance of payment", "gdp", "gnp", "nnp",
        "phillips curve", "lorenz curve", "gini coefficient", "laffer curve", "kuznets",
        "judicial review", "basic structure", "constitutional amendment", "money bill",
        "ordinance", "fundamental right", "directive principle", "federal", "parliamentary",
        "writ", "impeachment", "no-confidence", "collegium", "anti-defection",
        "राजकोषीय", "प्राथमिक घाटा", "मौद्रिक नीति", "रेपो", "मुद्रास्फीति", "स्टैगफ्लेशन",
        "लॉरेंज वक्र", "गिनी गुणांक", "न्यायिक पुनरावलोकन", "मूल संरचना", "संविधान संशोधन",
        "धन विधेयक", "अध्यादेश", "मौलिक अधिकार", "नीति निदेशक", "महाभियोग", "अविश्वास प्रस्ताव", "दल-बदल",
    )
    if any(k in q_comb for k in deep_concepts):
        return True, "Conceptual-Nuance"

    return False, "Standard-Factual"


# ================= AUTO-DETECT OLD FORMAT MISSING EXAMINER'S TRAP ZONE =================
def needs_trap_zone_upgrade(q: dict) -> bool:
    kt = q.get("keyTakeaway")
    if not kt:
        return True

    pair = extract_text_pair(kt)
    en_low = _plain_text(pair["en"]).lower()
    hi_low = _plain_text(pair["hi"]).lower()

    if not en_low or not hi_low:
        return True

    if "next exam twist" in en_low or "अगला संभावित सवाल" in hi_low:
        return True

    idx_ck_en = _find_first(en_low, EN_CONF_KEYS)
    idx_tz_en = _find_first(en_low, EN_TRAP_KEYS)
    if "360" not in en_low or idx_ck_en == -1 or idx_tz_en == -1 or not (idx_ck_en < idx_tz_en):
        return True

    idx_ck_hi = _find_first(hi_low, HI_CONF_KEYS)
    idx_tz_hi = _find_first(hi_low, HI_TRAP_KEYS)
    if idx_ck_hi == -1 or idx_tz_hi == -1 or not (idx_ck_hi < idx_tz_hi):
        return True

    return False


def _is_meta_option(opt_text: str) -> bool:
    low = str(opt_text or "").lower()
    meta_phrases = (
        "more than one of the above",
        "none of the above",
        "all of the above",
        "both a and b",
        "both (a) and (b)",
        "उपर्युक्त में से कोई नहीं",
        "उपर्युक्त में से एक से अधिक",
        "उपर्युक्त सभी",
        "इनमें से कोई नहीं",
        "एक से अधिक",
        "उपर्युक्त दोनों",
    )
    return any(p in low for p in meta_phrases)


def _find_missing_option_bullets(html_block: str, wrong_indices: list[int], is_hindi: bool) -> list[str]:
    lines = []
    for raw_ln in re.split(r"<br\s*/?>", html_block, flags=re.IGNORECASE):
        clean_ln = re.sub(r"<[^>]+>", "", raw_ln).strip()
        clean_ln = re.sub(r"^[•\-\*▪▸◦]\s*", "", clean_ln).strip()
        if clean_ln:
            lines.append(clean_ln)

    missing = []
    for idx in wrong_indices:
        if idx >= len(OPT_TAGS):
            continue
        tag = OPT_TAGS[idx]
        hi_tag = HI_TAGS[idx]
        hi_alt = HI_ALT_TAGS[idx]
        if is_hindi:
            pat = re.compile(
                rf"^(?:विकल्प|Option)\s*\(?(?:{tag}|{tag.lower()}|{hi_tag}|{hi_alt})\)?(?:[\s:)\-.]|$)|^\(?(?:{tag}|{tag.lower()}|{hi_tag}|{hi_alt})[\)\].:]\s|^(?:{tag}|{hi_tag}|{hi_alt})\s*[:\-]",
                re.IGNORECASE,
            )
        else:
            pat = re.compile(
                rf"^Options?\s*\(?{tag}\)?(?:[\s:)\-.]|$)|^\({tag}\)\s|^\[{tag}\]\s|^{tag}[\):.]\s",
                re.IGNORECASE,
            )
        if not any(pat.search(ln) for ln in lines):
            missing.append(tag)
    return missing


def build_batch_payload(batch_questions: list) -> list:
    payload = []
    for q in batch_questions:
        opts = q.get("options", {})
        if isinstance(opts, list):
            raw_en, raw_hi = opts, opts
        else:
            raw_en = opts.get("en") or []
            raw_hi = opts.get("hi") or raw_en

        had_starred_tag = bool(q.get("isStarred", False))
        en_opts, hi_opts = [], []
        for x in raw_en:
            cx = clean_option_display(x)
            if cx != str(x or "").strip():
                had_starred_tag = True
            en_opts.append(cx or str(x or "").strip())
        for x in raw_hi:
            cx = clean_option_display(x)
            if cx != str(x or "").strip():
                had_starred_tag = True
            hi_opts.append(cx or str(x or "").strip())

        c_idx = q.get("correct", 0)
        c_tag = OPT_TAGS[c_idx] if isinstance(c_idx, int) and 0 <= c_idx < len(OPT_TAGS) else str(c_idx)
        c_en = en_opts[c_idx] if isinstance(c_idx, int) and 0 <= c_idx < len(en_opts) else ""
        c_hi = hi_opts[c_idx] if isinstance(c_idx, int) and 0 <= c_idx < len(hi_opts) else ""

        src = q.get("source") if isinstance(q.get("source"), dict) else {}
        existing_why = extract_text_pair(q.get("whyCorrect") or q.get("explanation"))
        is_dyn, dyn_reason = is_dynamic_data_question(q)

        item_obj = {
            "id": q.get("id"),
            "subject": q.get("subject", ""),
            "subSubject": q.get("subSubject", ""),
            "topic": q.get("topic", ""),
            "exam": f"{src.get('exam', '')} {q.get('year', '')}".strip(),
            "q": extract_text_pair(q.get("q")),
            "options": {"en": en_opts, "hi": hi_opts},
            "lockedCorrectIndex": c_idx,
            "lockedCorrectAnswer": f"{c_tag}) {c_en} / {c_hi}",
            "existingNoteReference": existing_why["en"][:400],
        }
        if had_starred_tag:
            item_obj["isStarredCommissionDispute"] = True
        if is_dyn:
            item_obj["isDynamicDataQuestion"] = True
            item_obj["dynamicCategory"] = dyn_reason
        payload.append(item_obj)
    return payload


# ================= STRICT 360° + OPTION-BY-OPTION QUALITY GATE =================
def validate_360_quality(item: dict, orig_q: dict | None = None) -> tuple[bool, str]:
    lazy_phrases = ("उपर्युक्त प्रश्न की व्याख्या", "see previous question", "as explained above", "same as above")
    bad_latex = ("\\frac", "\\times", "\\rightarrow", "\\sqrt")

    for field in ("whyCorrect", "whyWrong", "keyTakeaway", "didYouKnow"):
        val = item.get(field)
        if not isinstance(val, dict):
            return False, f"Missing bilingual object in {field}"
        en = str(val.get("en") or "").strip()
        hi = str(val.get("hi") or "").strip()
        combined = f"{en} {hi}".lower()
        if any(p in combined for p in lazy_phrases):
            return False, f"Contains lazy cross-reference in {field}"
        if any(lx in combined for lx in bad_latex):
            return False, f"Contains raw LaTeX in {field}"

    wc_en = format_rich_html(item["whyCorrect"]["en"])
    wc_hi = format_rich_html(item["whyCorrect"]["hi"])
    ww_en = format_rich_html(item["whyWrong"]["en"])
    ww_hi = format_rich_html(item["whyWrong"]["hi"])
    kt_en = format_rich_html(item["keyTakeaway"]["en"])
    kt_hi = format_rich_html(item["keyTakeaway"]["hi"])
    dyk_en = format_rich_html(item["didYouKnow"]["en"])
    dyk_hi = format_rich_html(item["didYouKnow"]["hi"])

    # 1. Strict whyCorrect depth, natural headings & zero robotic/chatbot meta-talk (EN + HI)
    if ROBOTIC_BULLET_PREFIX_RX.search(wc_en) or ROBOTIC_BULLET_PREFIX_RX.search(wc_hi):
        return False, "whyCorrect uses robotic meta-labels ('Direct Answer', 'Then vs Now', 'Exam Impact') — replace with natural topic/term headings"
    if CHATBOT_META_RX.search(wc_en) or CHATBOT_META_RX.search(wc_hi) or CHATBOT_META_RX.search(dyk_en) or CHATBOT_META_RX.search(dyk_hi):
        return False, "Solution contains conversational chatbot meta-commentary ('giving you...', 'helps you remember...', 'आसानी से याद हो जाती है') — write in crisp third-person editorial textbook voice"
    if len(_plain_text(wc_en)) < 240 or wc_en.count("<br>") < 1:
        return False, "whyCorrect.en is too short — define key terms naturally and give complete explanation (>=240 chars)"
    if len(_plain_text(wc_hi)) < 200 or wc_hi.count("<br>") < 1:
        return False, "whyCorrect.hi बहुत छोटा है — मुख्य शब्दों की परिभाषा और पूरा कारण साफ़ बुलेट्स में लिखें"

    # 1b. Freshness gate for dynamic data questions (must include latest official FY/year update inside whyCorrect!)
    if orig_q and is_dynamic_data_question(orig_q)[0]:
        if not has_fresh_dynamic_update({"en": wc_en, "hi": wc_hi}, orig_q):
            fy_lbl = get_latest_fy_window()["fy_label"]
            return False, (
                f"Dynamic data question is missing a latest official update ({fy_lbl}) inside whyCorrect (both EN & HI) — "
                f"even for past-year PYQs, add a dedicated 'Latest Official Update ({fy_lbl}):' bullet with current verified data!"
            )

    # 2. Strict whyWrong: EVERY wrong option on its OWN bullet FIRST, then proportional depth
    wrong_indices = []
    sub_wrong_count = 3
    meta_wrong_count = 0
    if orig_q and orig_q.get("options"):
        opts = orig_q["options"]
        en_opts = opts if isinstance(opts, list) else (opts.get("en") or [])
        c_idx = orig_q.get("correct", -1)
        wrong_indices = [i for i in range(len(en_opts)) if i != c_idx and i < len(OPT_TAGS)]
        if wrong_indices:
            meta_wrong_count = sum(1 for i in wrong_indices if _is_meta_option(en_opts[i]))
            sub_wrong_count = len(wrong_indices) - meta_wrong_count

    if wrong_indices:
        miss_en = _find_missing_option_bullets(ww_en, wrong_indices, is_hindi=False)
        if miss_en:
            return False, f"whyWrong.en is missing separate bullet(s) for wrong Option(s): {', '.join(miss_en)} — give EVERY wrong option its own line (do not skip or merge)"
        miss_hi = _find_missing_option_bullets(ww_hi, wrong_indices, is_hindi=True)
        if miss_hi:
            return False, f"whyWrong.hi में गलत विकल्प {', '.join(miss_hi)} का अलग बुलेट गायब है — हर गलत विकल्प को अलग लाइन में समझाएँ"

    min_ww_en = max(210, sub_wrong_count * 85 + meta_wrong_count * 40)
    min_ww_hi = max(180, sub_wrong_count * 70 + meta_wrong_count * 35)

    ww_en_len = len(_plain_text(ww_en))
    ww_hi_len = len(_plain_text(ww_hi))
    if ww_en_len < min_ww_en:
        return False, f"whyWrong.en is too short ({ww_en_len} chars, need >={min_ww_en}) — explain why each wrong option is wrong with 1-2 PYQ examples"
    if ww_hi_len < min_ww_hi:
        return False, f"whyWrong.hi बहुत छोटा है ({ww_hi_len} chars, need >={min_ww_hi}) — हर गलत विकल्प को साफ़ समझाएँ"

    # 3. Strict didYouKnow depth (History requires minimum 2 separate authentic bullets!)
    is_history = bool(orig_q and str(orig_q.get("subject") or "").strip().lower() == "history")
    if is_history:
        if len(_plain_text(dyk_en)) < 170 or dyk_en.count("<br>") < 1:
            return False, "History didYouKnow.en must have at least 2 distinct authentic bullet points (>=170 chars separated by <br>)"
        if len(_plain_text(dyk_hi)) < 140 or dyk_hi.count("<br>") < 1:
            return False, "History didYouKnow.hi में कम से कम 2 अलग-अलग प्रामाणिक बुलेट बिंदु (<br> से अलग) होने चाहिए"
    else:
        if len(_plain_text(dyk_en)) < 90 or len(_plain_text(dyk_hi)) < 75:
            return False, "didYouKnow is too short (include an authentic mechanism, policy shift, or bonus PYQ fact)"

    kt_en_plain = _plain_text(kt_en)
    kt_en_low = kt_en_plain.lower()
    kt_hi_plain = _plain_text(kt_hi)
    kt_hi_low = kt_hi_plain.lower()

    if "next exam twist" in kt_en_low or "अगला संभावित सवाल" in kt_hi_low:
        return False, "Do NOT include 'Next Exam Twist' — replace it with 'Examiner's Trap Zone'"

    # 4. Check EN 3-part keyTakeaway structure & depth
    idx_ck_en = _find_first(kt_en_low, EN_CONF_KEYS)
    idx_tz_en = _find_first(kt_en_low, EN_TRAP_KEYS)
    if ("360" not in kt_en_low) or idx_ck_en == -1 or idx_tz_en == -1 or not (idx_ck_en < idx_tz_en):
        return False, "keyTakeaway.en must contain in order: '360° Revision Capsule:' -> 'Confusion Killer:' -> 'Examiner's Trap Zone:'"

    cap_en = kt_en_plain[:idx_ck_en].strip() if idx_ck_en > 0 else ""
    ck_en = kt_en_plain[idx_ck_en:idx_tz_en].strip()
    tz_en = kt_en_plain[idx_tz_en:].strip()
    tz_en_low = tz_en.lower()

    if len(cap_en) < 150:
        return False, f"360° Revision Capsule (EN) is too rushed/short ({len(cap_en)} chars, need >=150) — explain every connected fact completely"
    if len(ck_en) < 80:
        return False, f"Confusion Killer (EN) is too short ({len(ck_en)} chars, need >=80) — give a clear, complete A vs B distinction"
    if len(tz_en) < 170:
        return False, f"Examiner's Trap Zone (EN) is too short ({len(tz_en)} chars, need >=170) — include 1-2 genuine topic-level PYQ traps"
    if "trap" not in tz_en_low:
        return False, "Examiner's Trap Zone (EN) must include 'Trap 1:' heading"
    if not (("myth" in tz_en_low or "common mistake" in tz_en_low) and ("reality" in tz_en_low or "truth" in tz_en_low)):
        return False, "Examiner's Trap Zone (EN) must clearly format each trap with 'Myth:' and 'Reality:'"

    # 5. Check HI 3-part keyTakeaway structure & depth
    idx_ck_hi = _find_first(kt_hi_low, HI_CONF_KEYS)
    idx_tz_hi = _find_first(kt_hi_low, HI_TRAP_KEYS)
    if idx_ck_hi == -1 or idx_tz_hi == -1 or not (idx_ck_hi < idx_tz_hi):
        return False, "keyTakeaway.hi must contain in order: '360° रिवीज़न कैप्सूल:' -> 'कन्फ़्यूज़न किलर:' -> 'एग्ज़ामिनर ट्रैप ज़ोन:'"

    cap_hi = kt_hi_plain[:idx_ck_hi].strip() if idx_ck_hi > 0 else ""
    ck_hi = kt_hi_plain[idx_ck_hi:idx_tz_hi].strip()
    tz_hi = kt_hi_plain[idx_tz_hi:].strip()

    if len(cap_hi) < 120:
        return False, f"360° रिवीज़न कैप्सूल (HI) बहुत छोटा है ({len(cap_hi)} अक्षर, कम से कम 120 चाहिए) — हर अतिरिक्त तथ्य को साफ़ और पूरा समझाएँ"
    if len(ck_hi) < 70:
        return False, f"कन्फ़्यूज़न किलर (HI) बहुत छोटा है ({len(ck_hi)} अक्षर, कम से कम 70 चाहिए) — पूरा अंतर स्पष्ट करें"
    if len(tz_hi) < 140:
        return False, f"एग्ज़ामिनर ट्रैप ज़ोन (HI) बहुत छोटा है ({len(tz_hi)} अक्षर, कम से कम 140 चाहिए) — 1-2 असली PYQ ट्रैप विस्तार से लिखें"
    if "ट्रैप" not in tz_hi and "trap" not in tz_hi.lower():
        return False, "एग्ज़ामिनर ट्रैप ज़ोन (HI) में 'ट्रैप 1:' शीर्षक साफ़ लिखें"
    has_myth_hi = any(k in tz_hi for k in ("भ्रम", "गलती", "मिथक", "भ्रांति", "गलत धारणा"))
    has_truth_hi = any(k in tz_hi for k in ("सत्य", "सही", "वास्तविकता", "सच", "तथ्य"))
    if not (has_myth_hi and has_truth_hi):
        return False, "एग्ज़ामिनर ट्रैप ज़ोन (HI) में प्रत्येक ट्रैप के साथ 'भ्रम:' और 'सत्य:' साफ़ लिखें"

    return True, "OK"


# ================= ALL-IN-ONE SUBJECT-AWARE EDITORIAL PLAYBOOK =================
# Only the rule(s) matching the subject(s) in the active batch are injected into the prompt!
SUBJECT_EDITORIAL_RULES = {
    "history": """SUBJECT PLAYBOOK — HISTORY (`subject == "History"`):
- TEACH AS CONNECTED CAUSE → EVENT → IMPACT (NOT DRY SCIENCE LABELS):
  * In `whyCorrect`, structure the 2–3 bullets with natural historical headings showing **Background / Cause → Main Event (Date, Ruler/Leader, Place) → Historical Outcome / Turning Point**.
  * In `keyTakeaway` (`360° Revision Capsule`), include a crisp **Chronology Chain** (`Event A (Year) → Event B (Year) → Event C (Year)`) whenever relevant, plus high-yield Bihar / BPSC linkages where applicable.
- RICH `didYouKnow` FOR HISTORY — MINIMUM 2 (IDEALLY 2–3) AUTHENTIC BULLETS SEPARATED BY `<br>`:
  * Format as 2–3 crisp bullets (`• <b>Short Title:</b> ...<br>• <b>Second Title:</b> ...`) in BOTH `en` and `hi`.
  * **STRICT 3-LEVEL ERA LOCK (NEVER CROSS PERIODS):** (1) Exact event/ruler/artifact → (2) Same chapter/dynasty/movement → (3) Strictly the **same historical period** (`Ancient` stays Ancient, `Medieval` stays Medieval, `Modern` stays Modern). NEVER mix eras.
  * **PRE-HISTORY, INDUS VALLEY & EARLY ANCIENT RULE:** Never invent folklore! Use (a) **Archaeological Discovery Stories** (e.g., 1856 Lahore–Multan railway bricks at Harappa), (b) **Ancient Engineering / Material Science Insights** (e.g., gypsum + bitumen waterproofing in Great Bath, lost-wax bronze casting), or (c) **Decipherment / Myth-Busting Archaeological Facts** (e.g., James Prinsep deciphering Brahmi in 1837).
  * **CLASSICAL ANCIENT, MEDIEVAL & MODERN:** Use 2–3 documented historical inside stories, diplomatic twists, numismatic/architectural curiosities, or misconception-busters that naturally anchor dates, rulers, and chronology.""",

    "economy": """SUBJECT PLAYBOOK — ECONOMY (`subject == "Economy"`):
- SIMPLIFY TERMINOLOGY, FORMULAS & CAUSE-EFFECT CHAINS (ZERO FILLER, ZERO FORCED STORIES):
  * In `whyCorrect`, Bullet 1 must define the core economic term(s) in 1 crisp, student-friendly sentence (plus clean Unicode formula where applicable, e.g. `Primary Deficit = Fiscal Deficit − Interest Payments`). Bullet 2 explains the asked exam fact or **Cause → Effect Transmission Chain** using clean arrows (e.g., `Repo Rate ↑ → Bank Borrowing Costlier → Liquidity ↓ → Inflation Controlled`). Bullet 3 gives the **Latest Official Update (Current FY / Union Budget / Economic Survey / RBI)** for any dynamic/past-year budget/ratio/rank question, OR the Indian institutional context for static theory questions.
  * In `whyWrong`, clearly define each distractor economic term with 1 concrete Indian PYQ example so the aspirant masters all 4 concepts from one question.
  * In `keyTakeaway`:
    - `360° Revision Capsule:` Cover linked **Committees** (e.g., Tendulkar, Rangarajan, Narasimham, Urjit Patel, Kelkar), **Constitutional/Statutory Bodies** (RBI, SEBI, Art. 280 Finance Commission, Art. 279A GST Council), **Base Year & Publishing Agency** (NSO/MoSPI vs DPIIT), and Bihar economy linkages where relevant.
    - `Confusion Killer:` Contrast high-confusion economic pairs (`Fiscal vs Primary Deficit`, `CPI vs WPI`, `Nominal vs Real GDP`, `Repo vs Reverse Repo vs Bank Rate`, `FDI vs FPI`, `Disguised vs Structural Unemployment`).
    - `Examiner's Trap Zone:` Target real BPSC/PCS/SSC traps (e.g., RBI Monetary Policy vs Finance Ministry Fiscal Policy, publishing agency mix-ups, base-year changes).
  * In `didYouKnow`: Do NOT force fictional stories; present 1–2 crisp bullets on a genuine **Indian economic turning point, policy shift, or term etymology** (e.g., 1991 BoP crisis → LPG reforms, 2014 Urjit Patel shift from WPI to CPI, 'Repo' = Repurchase Option).""",

    "polity": """SUBJECT PLAYBOOK — INDIAN POLITY (`subject == "Polity"`):
- EXACT CONSTITUTIONAL ANCHORS, PROCEDURES & LANDMARK JUDGMENTS:
  * In `whyCorrect`, cite the exact **Article / Part / Schedule / Constitutional Amendment / Act**, explain the constitutional mechanism/procedure and key **exceptions**, and cite any decisive **Supreme Court judgment** (e.g., *Kesavananda Bharati 1973*, *Minerva Mills 1980*, *S.R. Bommai 1994*, *Puttaswamy 2017*) where directly relevant.
  * In `keyTakeaway`:
    - `360° Revision Capsule:` Include closely linked Articles, borrowed constitutional source (if relevant), and quorum/majority/tenure rules.
    - `Confusion Killer:` Sharply distinguish paired provisions (`Money Bill Art. 110 vs Financial Bill Art. 117`, `President vs Governor pardoning/veto powers`, `Fundamental Rights vs DPSP`, `Ordinary vs Special Majority`, `Lok Sabha vs Rajya Sabha exclusive powers`).
    - `Examiner's Trap Zone:` Highlight classic BPSC/UPSC wording traps (constitutional vs statutory vs extra-constitutional body, 'explicitly mentioned in Constitution' traps, exception clauses).
  * In `didYouKnow`: Share an authentic Constituent Assembly insight, original-vs-amended evolution, or historic first constitutional use in India.""",

    "geography": """SUBJECT PLAYBOOK — GEOGRAPHY (`subject == "Geography"`):
- SPATIAL / MAP PRECISION + PHYSICAL MECHANISM:
  * In `whyCorrect`, anchor every Indian/World place with exact **spatial/map context** (state/country, river basin, mountain range, pass, latitude/climatic belt) and explain the underlying **physical/geological/climatic process** clearly. For dynamic survey questions (coastline, census, ISFR forest cover, minerals, crops), include the latest verified official data cleanly.
  * In `keyTakeaway`:
    - `360° Revision Capsule:` Include geographic ordering (North-to-South or West-to-East sequence), key tributaries/borders, and Bihar geographic linkages (rivers, districts, soils, wildlife sanctuaries) where relevant.
    - `Confusion Killer:` Separate commonly swapped rivers, mountain passes, peaks, ocean currents, soils, or vegetation belts.
    - `Examiner's Trap Zone:` Focus on classic map/location & statistical traps (e.g., Bihar vs India metrics, largest producer vs largest reserve, West-flowing vs East-flowing rivers).
  * In `didYouKnow`: Include a striking geographic phenomenon, etymology, or verified mapping/environmental fact.""",

    "science": """SUBJECT PLAYBOOK — SCIENCE (`subject == "Science"`):
- CORE PRINCIPLE / FORMULA → MECHANISM → DAILY-LIFE APPLICATION:
  * In `whyCorrect`, clearly define the core scientific law, biological process, or chemical principle (using clean Unicode formulas/equations — zero LaTeX), explain the exact **step-by-step mechanism**, and connect to a real-world/exam application or notable exception.
  * In `keyTakeaway`:
    - `360° Revision Capsule:` Cover SI units, chemical names/formulas, biological classification/organelles/vitamins, or key numeric constants frequently tested in BPSC, RRB, SSC, and CDS/NDA.
    - `Confusion Killer:` Contrast closely confused scientific pairs (`Isotopes vs Isobars vs Isotones`, `Xylem vs Phloem`, `Mitosis vs Meiosis`, `Convex vs Concave mirror/lens`, `Reflection vs Refraction vs TIR`).
    - `Examiner's Trap Zone:` Highlight classic nomenclature & exception traps (e.g., false fishes/mosses, mercury/gallium metal exceptions, vitamin deficiency swaps).
  * In `didYouKnow`: Provide an authentic scientific discovery origin, laboratory mechanism, or real-world medical/engineering link + bonus PYQ fact.""",

    "current affairs": """SUBJECT PLAYBOOK — CURRENT AFFAIRS (`subject == "Current Affairs"`):
- CRISP FACTUAL ANCHOR + STATIC GK BACKBONE:
  * In `whyCorrect`, lead with exact verified facts (Who, What, Where, When, Organizing Body, Key Objective) and highlight direct relevance to India or Bihar — plus latest current-year status if the event is from an earlier year.
  * In `keyTakeaway`:
    - `360° Revision Capsule:` Connect the event to its **Static GK backbone** (headquarters, founding year, parent organization, India's membership/previous or next host edition).
    - `Confusion Killer:` Distinguish similarly named indices, summits, military exercises, or schemes.
    - `Examiner's Trap Zone:` Flag edition/host-country/publishing-agency traps frequently asked in BPSC & RRB exams.
  * In `didYouKnow`: Add a verified origin fact about the institution/award/scheme or a landmark Indian/Bihar first.""",
}


# ================= 360° + EXAMINER'S TRAP ZONE GOLD ANCHOR =================
GOLD_ANCHOR_EXAMPLE = """GOLD-STANDARD EDITORIAL EXAMPLES (Publish-ready third-person mock-test solution — ZERO robotic meta-labels, ZERO chatbot talk like 'helps you remember'):

EXAMPLE 1 (Science / Conceptual):
- whyCorrect.en: "• <b>Mutualism:</b> A positive symbiotic relationship (+/+) in which both organisms gain essential benefits needed for survival.<br>• <b>Composite Structure of Lichen:</b> Lichen is formed by a <b>Fungus (Mycobiont)</b> and an <b>Alga or Cyanobacterium (Phycobiont)</b> living tightly together.<br>• <b>Division of Labour:</b> The algal partner contains chlorophyll and produces <b>food (carbohydrates)</b> through photosynthesis, while the fungal partner provides <b>structural shelter</b> and absorbs <b>water and minerals</b>."
- whyWrong.en: "• <b>Option A (Parasitism | +/-):</b> One organism benefits while harming its host. <b>PYQ Examples:</b> Cuscuta (Amarbel) on plants, Plasmodium (malaria), Tapeworm.<br>• <b>Option C (Commensalism | +/0):</b> One benefits while the other is neither helped nor harmed. <b>PYQ Examples:</b> Orchid on a mango branch, Barnacles on whales, Cattle Egret.<br>• <b>Option D (Conversion):</b> Not a biological or ecological interaction type."
- keyTakeaway.en: "<b>360° Revision Capsule:</b><br>• <b>SO₂ Air Pollution Bio-indicator:</b> Lichens have no waxy outer cuticle, so they absorb dissolved sulphur dioxide (SO₂) straight from rainwater and air and die in polluted industrial zones—hence their absence flags poor air quality.<br>• <b>Litmus Dye Source:</b> Natural red and blue litmus paper used in labs to test acids and bases is extracted from <i>Roccella</i> lichen (acids turn blue litmus red; bases turn red litmus blue).<br>• <b>Pioneer Species:</b> On bare rocky surfaces, lichens secrete weak acids that weather rock into soil, initiating primary ecological succession.<br><b>Confusion Killer:</b><br>• <b>Lichen</b> (Fungus + Alga — both benefit, +/+) vs <b>Mycorrhiza</b> (Fungus + roots of higher plants like pine/orchids — fungus supplies phosphorus/water while the plant gives sugars, +/+) vs <b>Commensalism</b> (e.g., Orchid on a mango branch — orchid gets sunlight/support, mango tree is unaffected, +/0).<br><b>Examiner's Trap Zone:</b><br><b>Trap 1: Lichen is NOT a True Plant or Moss</b> [BPSC / CDS / NDA]<br><b>Myth:</b> Aspirants classify species with 'moss' in their name—like Reindeer Moss (<i>Cladonia</i>) and Iceland Moss (<i>Cetraria</i>)—as bryophytes (true mosses).<br><b>Reality:</b> Despite their names, Reindeer Moss and Iceland Moss are <b>lichens</b> (fungal-algal partnerships), whereas true mosses (bryophytes) are <i>Funaria</i> and <i>Sphagnum</i>.<br><b>Trap 2: SO₂ Indicator vs General Pollution / Nitrogen Fixation Trap</b> [BPSC / RRB NTPC]<br><b>Myth:</b> Students assume lichens detect CO₂/CO or that all lichens fix atmospheric nitrogen.<br><b>Reality:</b> Lichens specifically indicate <b>SO₂ pollution</b> (not CO₂), and only lichens containing <b>cyanobacteria</b> (blue-green algae) as the algal partner can fix atmospheric nitrogen."
- keyTakeaway.hi: "<b>360° रिवीज़न कैप्सूल:</b><br>• <b>SO₂ वायु प्रदूषण जैव-सूचक:</b> लाइकेन पर पानी रोकने वाली मोमी बाहरी परत (Cuticle) नहीं होती, इसलिए यह वर्षा व हवा से घुली सल्फ़र डाइऑक्साइड (SO₂) को सीधे सोखकर मर जाता है—औद्योगिक शहरों में इसका न होना प्रदूषण का संकेत है।<br>• <b>लिटमस पेपर का स्रोत:</b> प्रयोगशाला में अम्ल-क्षार जाँचने वाला प्राकृतिक लिटमस पेपर <i>Roccella</i> नामक लाइकेन से बनता है (अम्ल नीले लिटमस को लाल और क्षार लाल को नीला करता है)।<br>• <b>अग्रणी प्रजाति (Pioneer Species):</b> नग्न चट्टानों पर लाइकेन हल्के अम्ल छोड़कर चट्टान को मिट्टी में बदलता है और प्राथमिक पारिस्थितिक अनुक्रमण की शुरुआत करता है।<br><b>कन्फ़्यूज़न किलर:</b><br>• <b>लाइकेन</b> (कवक + शैवाल, दोनों को लाभ +/+) बनाम <b>माइकोराइज़ा</b> (कवक + उच्च पौधे की जड़ जैसे चीड़ — कवक पानी व फॉस्फोरस देता है और पौधा भोजन, +/+) बनाम <b>सहभोजिता</b> (जैसे आम पर ऑर्किड — ऑर्किड को सहारा/धूप मिलती है, आम अप्रभावित, +/0)।<br><b>एग्ज़ामिनर ट्रैप ज़ोन:</b><br><b>ट्रैप 1: 'मॉस' नाम वाले सभी जीव मॉस (ब्रायोफाइटा) नहीं होते</b> [BPSC / CDS / NDA]<br><b>भ्रम:</b> छात्र 'रेनडियर मॉस' (<i>Cladonia</i>) और 'आइसलैंड मॉस' (<i>Cetraria</i>) के नाम में मॉस देखकर उन्हें ब्रायोफाइटा मान लेते हैं।<br><b>सत्य:</b> नाम के बावजूद ये दोनों वास्तव में <b>लाइकेन</b> (कवक-शैवाल संबंध) हैं, जबकि असली मॉस (ब्रायोफाइटा) <i>Funaria</i> और <i>Sphagnum</i> हैं।<br><b>ट्रैप 2: SO₂ संकेतक बनाम नाइट्रोजन स्थिरीकरण</b> [BPSC / RRB NTPC]<br><b>भ्रम:</b> छात्र मान लेते हैं कि लाइकेन CO₂ प्रदूषण बताता है और हर लाइकेन नाइट्रोजन स्थिरीकरण करता है।<br><b>सत्य:</b> लाइकेन मुख्यतः <b>SO₂ प्रदूषण</b> का सूचक है (CO₂ का नहीं), और केवल वे लाइकेन जिनमें <b>सायनोबैक्टीरिया</b> (नील-हरित शैवाल) शामिल होता है, नाइट्रोजन स्थिरीकरण करते हैं।"
- didYouKnow.en: "During the 19th-century Industrial Revolution in Britain, SO₂ soot killed pale lichens on tree bark, turning trunks dark and favoring dark peppered moths (<i>Biston betularia</i>) over pale ones—linking lichen ecology directly to Darwinian natural selection (industrial melanism)."

EXAMPLE 2 (Economy Past-Year Dynamic PYQ — Old Asked Year + Mandatory Latest Official FY Update):
- whyCorrect.en: "• <b>Tax-to-GDP Ratio Defined:</b> Measures a nation's total tax revenue as a percentage of its Nominal GDP (<i>Tax-to-GDP Ratio = Total Tax Revenue ÷ Nominal GDP × 100</i>), indicating how effectively economic growth translates into public revenue.<br>• <b>FY 2021–22 Official Figure (Asked PYQ):</b> Per Ministry of Finance data, India's Central Gross Tax-to-GDP ratio rose to <b>11.7%</b> in FY 2021–22 (Direct Tax 6.1% + Indirect Tax 5.6%), rebounding sharply after the pandemic slowdown.<br>• <b>Latest Official Update (FY 2025–26 / 2026–27):</b> Per the latest Union Budget estimates (Budget 2025–26 / 2026–27), India's Central Gross Tax-to-GDP ratio has climbed further into the <b>~11.8%–12.0%</b> band, driven by higher direct tax compliance and buoyant GST collections (use the exact latest verified figure from the Tavily Live Web Brief above)."
- didYouKnow.en: "• <b>Shift from WPI to CPI (2014):</b> Before the Dr. Urjit Patel Committee recommendations (2014), India's monetary policy tracked Wholesale Price Index (WPI), which excluded services like education, healthcare, and housing. Adopting CPI-Combined directly linked RBI rate decisions to household living costs.<br>• <b>Origin of 'Repo':</b> 'Repo' stands for <b>Repurchase Option</b>, as banks sell government securities to the RBI with an explicit agreement to repurchase them on a fixed future date at a predetermined price."

EXAMPLE 3 (History — Minimum 2 Authentic Anecdotes/Discoveries in `didYouKnow`, Pure Third-Person Voice):
- didYouKnow.en (Medieval/Modern): "• <b>The Turban Exchange & 3-Year Tax Holiday (1739):</b> Nadir Shah's Delhi haul (Peacock Throne, Koh-i-Noor, and wealth estimated near ₹70 crore) was so vast that he exempted all of Persia from taxes for three years. Historical accounts record that Muhammad Shah hid the Koh-i-Noor inside his royal turban; tipped off by a palace insider, Nadir Shah proposed exchanging turbans as a mark of brotherhood at the farewell feast and walked away with the diamond, naming it <i>Koh-i-Noor</i> (Mountain of Light).<br>• <b>Costlier Than the Taj Mahal & Fate of Both Treasures:</b> Contemporary chroniclers record that the Peacock Throne cost roughly double the Taj Mahal. After Nadir Shah's assassination in <b>1747</b>, the throne was dismantled during Persian turmoil and vanished, whereas the Koh-i-Noor passed along the chain <b>Nadir Shah (1739) → Ahmad Shah Abdali (1747) → Maharaja Ranjit Singh (1813) → British Crown (1849)</b>."
- didYouKnow.en (Pre-History / IVC): "• <b>Accidental Railway Discovery (1856):</b> Engineers building the Lahore–Multan railway line pulled thousands of ancient baked bricks from the Harappan mounds for track ballast—unknowingly using 4,500-year-old Indus Valley bricks decades before Daya Ram Sahni's formal excavation in 1921.<br>• <b>Ancient Waterproofing Engineering:</b> The Great Bath of Mohenjo-daro prevented water seepage through tightly fitted burnt bricks set in <b>gypsum mortar</b> and sealed underneath with a thick layer of natural <b>bitumen (tar)</b>—one of the earliest known hydraulic waterproofing designs in the ancient world."
"""


def build_subject_rules_block(payload: list) -> str:
    seen = []
    for p in payload:
        if not isinstance(p, dict):
            continue
        subj = str(p.get("subject") or "").strip().lower()
        if subj in SUBJECT_EDITORIAL_RULES and subj not in seen:
            seen.append(subj)
    if not seen:
        return ""
    blocks = [SUBJECT_EDITORIAL_RULES[s] for s in seen]
    return "\n" + "\n\n".join(blocks) + "\n"


def build_enrich_prompt(
    payload: list,
    single_item: bool,
    retry_feedback: str = "",
    live_web_brief: str = "",
) -> str:
    data_str = json.dumps(payload[0] if single_item else payload, ensure_ascii=False)
    target_desc = "this SINGLE question" if single_item else f"ALL {len(payload)} questions (KEEP EQUAL FULL 360° DEPTH FROM Q1 THROUGH Q{len(payload)} — never shorten later items!)"
    return_desc = (
        "Return ONLY a valid JSON object matching the schema with the exact `id`."
        if single_item
        else f"Return ONLY a valid JSON array with exact matching `id` values for all {len(payload)} items."
    )

    feedback_block = ""
    if retry_feedback:
        feedback_block = (
            f"\n⚠️ PREVIOUS DRAFT WAS REJECTED FOR THIS REASON: {retry_feedback}\n"
            f"Fix this completely now — never rush, skip any wrong option, omit the latest official FY/year update on dynamic questions, or use robotic/chatbot talk!\n"
        )

    fy_win = get_latest_fy_window()
    has_dynamic = any(isinstance(p, dict) and p.get("isDynamicDataQuestion") for p in payload)
    dynamic_rule_block = ""
    if has_dynamic:
        web_section = ""
        if live_web_brief:
            web_section = (
                "\nLIVE VERIFIED WEB BRIEF (Fetched via Tavily Search for CURRENT FY/Year — TRUST THIS OVER OLD TRAINING DATA):\n"
                f"{live_web_brief}\n"
            )
        dynamic_rule_block = f"""
SPECIAL EDITORIAL RULE FOR QUESTIONS MARKED `isDynamicDataQuestion: true` (DO NOT alter the style of normal static questions):
- DEFINE EVERY KEY TERM CLEARLY: First define the core statistical, geographic, economic, or constitutional term(s) mentioned in the question in 1 simple, student-friendly sentence so even a first-time aspirant understands immediately.
- MANDATORY LATEST OFFICIAL UPDATE — EVEN FOR PAST-YEAR PYQs (CRITICAL!):
  * Even when a PYQ explicitly asks about an older year, budget, or survey (e.g., *FY 2021–22 Tax-to-GDP ratio*, *Union Budget 2017–18*, *Economic Survey 2019–20*), **NEVER stop at the old year!**
  * First explain the exact asked year's verified answer (so `lockedCorrectAnswer` is clearly justified), AND THEN **MANDATORILY include a dedicated bullet inside `whyCorrect` (BOTH `en` AND `hi`)** titled naturally like `<b>Latest Official Update ({fy_win['fy_label']}):</b>` / `<b>ताज़ा आधिकारिक आँकड़ा ({fy_win['fy_label']}):</b>` (or `<b>Latest Official Status ({fy_win['year']}):</b>`) presenting the **latest verified current figure, theme, target, count, or rank** from the Tavily Live Web Brief (or Verified India Benchmarks).
  * For Census-based questions where no newer decennial census has been published, explicitly state *"As of {fy_win['year']}, Census 2011 remains the latest completed decennial census in India"* (`"{fy_win['year']} तक जनगणना 2011 ही भारत की अंतिम प्रकाशित जनगणना है"`).
  * For older Union Budget theme/objective questions (like Budget 2017–18), briefly connect the Latest Official Update bullet to the latest Union Budget's ({fy_win['fy_label']}) headline pillars/fiscal deficit target/theme from the Tavily Live Web Brief so the aspirant leaves with current exam-ready facts!
- NATURAL PREMIUM HEADINGS ONLY: NEVER print robotic template labels like `Direct Answer:`, `Direct Answer & Latest Data:`, `Then vs Now:`, `Then vs Now Clarity:`, or `Exam Impact:`.
- ZERO HALLUCINATION: Use ONLY figures verified by the Tavily Live Web Brief, Verified India Benchmarks, or official government publications — never invent fake numbers.

VERIFIED INDIA REFERENCE BENCHMARKS (Cross-check against these whenever applicable):
{VERIFIED_INDIA_BENCHMARKS}
{web_section}
"""

    subject_rule_block = build_subject_rules_block(payload)

    return f"""You are the Lead Subject Editor writing published, authoritative mock-test solutions for a premium Indian competitive exam platform (BPSC, State PCS, SSC, RRB, CDS & NDA).
Upgrade ONLY the 4 explanation boxes (`whyCorrect`, `whyWrong`, `keyTakeaway`, `didYouKnow`) for {target_desc} into clear, student-friendly, publish-ready **360° Deep Mentor** notes.
{feedback_block}{dynamic_rule_block}{subject_rule_block}
CRITICAL LOCK RULES:
1. NEVER change `id` and NEVER contradict `lockedCorrectAnswer`. If `isStarredCommissionDispute` is true or `existingNoteReference` mentions a BPSC Starred (*) flawed option or commission dispute, explain that cleanly inside `whyCorrect` — NEVER print ugly `[BPSC Starred (*) — Flawed Options]` tags inside option labels!
2. PUBLISHED EDITORIAL VOICE — ZERO CHATBOT TALK:
   - Write strictly in crisp, authoritative **third-person editorial prose** (like a top published mock-test solution book — NEVER like a chatbot replying to a user!).
   - NEVER write meta-commentary addressing the reader such as *"giving you a clean chronology chain"*, *"this helps you easily remember"*, *"as you can see"*, *"in a single story"*, *"इस तरह आपको आसानी से याद हो जाता है"*, or *"इससे याद रखने में सहूलियत होती है"*. Simply present the fact, story, mechanism, or chronology chain directly!
   - Never write robotic template labels (`Direct Answer & Latest Data:`, `Then vs Now Clarity:`, `Exam Impact:`) and never waste a bullet on empty filler like *"making Option B the exact factual answer"*.
3. DEFINE TERMS & ZERO HALF-BAKED FACTS: Whenever a question or explanation uses a key concept, indicator, law, survey, or technical term, explain it simply and completely so the student NEVER has to leave the app to search Google.
4. DO NOT INCLUDE `Next Exam Twist` OR `अगला संभावित सवाल` anywhere. Replace it strictly with `Examiner's Trap Zone` (`एग्ज़ामिनर ट्रैप ज़ोन`).
5. NO FLASHY EMOJIS inside `keyTakeaway` headings — use clean plain HTML bold headings (`<b>360° Revision Capsule:</b>`, `<b>Confusion Killer:</b>`, `<b>Examiner's Trap Zone:</b>`).
6. REAL PYQ TRAPS ONLY (ZERO IMAGINATION): In `Examiner's Trap Zone`, pull 1 to 2 genuinely recurring PYQ pitfalls from the **same question OR its broader chapter/topic** — prioritizing **BPSC-style deep factual nuances, exception cases, and close/confusing option traps** (along with CDS / NDA / SSC / RRB where genuinely relevant). Put exam names in square brackets `[BPSC / CDS]` only when confident; NEVER fabricate fake exam years or shift dates.
7. CLEAN HTML & UNICODE ONLY: Use ONLY `<b>...</b>`, `<i>...</i>`, and `<br>`. NEVER use Markdown `**` and NEVER use LaTeX (`$`, `\\frac`, `\\times`). Use Unicode symbols (`×`, `÷`, `→`, `↑`, `↓`, `∝`, `√`, `π`, `Ω`, `Å`, `°C`, `²`, `⁸`, `₂`, `H₂SO₄`, `SO₂`, `10⁻¹⁰ m`).

EXACT BOX-BY-BOX BLUEPRINT (BOTH `en` AND NATURAL DEVANAGARI `hi`):

1. `whyCorrect` (2–3 clean, student-friendly `•` bullets separated by `<br>`, >=240 chars EN / >=200 chars HI):
   - Follow the active SUBJECT PLAYBOOK above using **natural, topic-specific bold headings** (never `Direct Answer`, `Then vs Now`, or `Exam Impact`).
   - Clearly define core terms / establish historical or constitutional context, explain exact facts/mechanisms/dates, and for any `isDynamicDataQuestion: true` item ALWAYS include a dedicated `Latest Official Update ({fy_win['fy_label']})` bullet in BOTH `en` and `hi`.

2. `whyWrong` (MUST give EVERY SINGLE wrong option its OWN separate `<br>` line — NEVER skip or merge ANY option!):
   - Format EN: `• <b>Option A (Name):</b> Why it is wrong + 1-2 genuine PYQ examples or clear exam identity.<br>• <b>Option C (Name):</b> ...`
   - Format HI: `• <b>विकल्प A (नाम):</b> गलत क्यों है + 1-2 असली परीक्षा उदाहरण / PYQ तथ्य।<br>• <b>विकल्प C (नाम):</b> ...`
   - Even for "More than one of the above" / "None of the above", keep its explanation on ONE clean bullet (do NOT start a separate bullet for the correct option).

3. `keyTakeaway` (EXACTLY 3 calm, complete sub-sections in this exact order — NO `Next Exam Twist`, NO rushed one-liners!):
   - Part 1: `<b>360° Revision Capsule:</b><br>• <b>Point 1 Title:</b> Complete, self-contained explanation.<br>• <b>Point 2 Title:</b> ...`
     (Hindi: `<b>360° रिवीज़न कैप्सूल:</b><br>• <b>बिंदु 1:</b> ...`)
   - Part 2: `<br><b>Confusion Killer:</b><br>• Clear, complete side-by-side comparison (`A vs B` or `A vs B vs C`) specifying the exact differentiating rule so zero doubt remains.`
     (Hindi: `<br><b>कन्फ़्यूज़न किलर:</b><br>• ...`)
   - Part 3: `<br><b>Examiner's Trap Zone:</b><br><b>Trap 1: Clear Trap Title</b> [BPSC / relevant exams]<br><b>Myth:</b> Exact misconception or close-option trap students fall for.<br><b>Reality:</b> Complete verified rule, exception, or NCERT/BPSC nuance.<br><b>Trap 2: ...</b>` *(include 2 traps when the chapter genuinely has 2 strong recurring PYQ traps; otherwise 1 deep, rock-solid trap — never fabricate!)*
     (Hindi: `<br><b>एग्ज़ामिनर ट्रैप ज़ोन:</b><br><b>ट्रैप 1: साफ़ शीर्षक</b> [BPSC / संबंधित परीक्षाएँ]<br><b>भ्रम:</b> ...<br><b>सत्य:</b> ...`)

4. `didYouKnow` (Engaging + 100% Exam-Relevant, Strictly Third-Person Editorial Voice):
   - Follow the active SUBJECT PLAYBOOK above (History: minimum 2–3 distinct `•` bullets separated by `<br>` strictly within the same era; Economy: 1–2 crisp policy/institutional/etymology bullets; Polity/Geography/Science/Current Affairs: authentic high-yield origin/mechanism/context fact).

{GOLD_ANCHOR_EXAMPLE}

{return_desc}

QUESTION DATA:
{data_str}"""


# ================= QUEUE BUILDERS =================
def _matches_subject_filter(q: dict, subj_filter: str) -> bool:
    if not subj_filter or subj_filter == "all":
        return True
    return str(q.get("subject") or "").strip().lower() == subj_filter


def build_pending_queue(master: list, done_ids: set, order: str, include_legacy: bool, subj_filter: str):
    skipped_lang = 0
    latest_ready = 0
    pending_new = []
    pending_legacy = []
    kind_by_id = {}

    for i, q in enumerate(master):
        qid = str(q.get("id") or "").strip()
        if not qid:
            continue
        subj = str(q.get("subject") or "").strip().lower()
        if subj in SKIP_SUBJECTS:
            skipped_lang += 1
            continue
        if not _matches_subject_filter(q, subj_filter):
            continue

        if qid not in done_ids:
            pending_new.append(i)
            kind_by_id[qid] = "NEW"
        elif include_legacy and needs_trap_zone_upgrade(q):
            pending_legacy.append(i)
            kind_by_id[qid] = "LEGACY-TRAP"
        else:
            latest_ready += 1

    if order == "newest_first":
        pending_new.reverse()
        pending_legacy.reverse()

    combined = pending_new + pending_legacy
    return combined, pending_new, pending_legacy, kind_by_id, skipped_lang, latest_ready


def build_dynamic_refresh_queue(master: list, dynamic_refreshed_ids: set, order: str, subj_filter: str):
    """
    Finds dynamic questions needing refresh — ALSO auto-detects already-marked dynamic questions
    whose `whyCorrect` is missing a fresh latest official FY/year update (DYN-STALE)!
    """
    skipped_lang = 0
    already_refreshed = 0
    stale_auto_detected = 0
    pending_dynamic = []
    kind_by_id = {}
    reason_by_id = {}

    for i, q in enumerate(master):
        qid = str(q.get("id") or "").strip()
        if not qid:
            continue
        subj = str(q.get("subject") or "").strip().lower()
        if subj in SKIP_SUBJECTS:
            skipped_lang += 1
            continue
        if not _matches_subject_filter(q, subj_filter):
            continue

        is_dyn, dyn_reason = is_dynamic_data_question(q)
        if not is_dyn:
            continue

        if qid in dynamic_refreshed_ids:
            if has_fresh_dynamic_update(q.get("whyCorrect"), q):
                already_refreshed += 1
                continue
            # Auto-catch dynamic Qs that were marked done earlier without a latest-FY/year update!
            stale_auto_detected += 1
            pending_dynamic.append(i)
            kind_by_id[qid] = "DYN-STALE"
            reason_by_id[qid] = f"{dyn_reason}/MissingLatestFY"
            continue

        pending_dynamic.append(i)
        kind_by_id[qid] = "DYN-REFRESH"
        reason_by_id[qid] = dyn_reason

    if order == "newest_first":
        pending_dynamic.reverse()

    return pending_dynamic, kind_by_id, reason_by_id, skipped_lang, already_refreshed, stale_auto_detected


# ================= SHARED QUEUE RUNNER =================
def run_queue_phase(
    queue_indices: list[int],
    phase_label: str,
    switcher: CleanModelSwitcher,
    search_helper: TavilySearchHelper | None,
    cur_sleep: float,
    allow_lite_fallback: bool,
    has_next_phase: bool,
    api_key: str,
    master: list,
    done_ids: set,
    dynamic_refreshed_ids: set,
    id_to_idx: dict,
    kind_by_id: dict,
    route_reason_by_id: dict,
    run_state: dict,
    run_start: float,
    phase_deadline_ts: float,
    global_deadline_ts: float,
    target_this_run: int,
    total_eligible: int,
    latest_ready_start: int,
):
    current_tier = "lite" if switcher.tier_label == "LITE-TIER" else "high"
    is_capped_phase = phase_deadline_ts < global_deadline_ts - 5
    cursor = 0

    while cursor < len(queue_indices) and run_state["processed_attempts"] < target_this_run:
        now = time.time()
        elapsed = now - run_start
        if now >= global_deadline_ts - 15:
            print(f"⏸️ Reached 20-min global time guard ({int(elapsed)}s). Safely saved — run workflow again to auto-resume!", flush=True)
            run_state["time_guard_hit"] = True
            return

        if is_capped_phase and now >= phase_deadline_ts - 15:
            print(
                f"⏱️ [{phase_label} / {switcher.tier_label}] Reached Phase-1 time cap ({int(elapsed)}s) while Standard Qs are waiting. "
                f"Remaining Deep Qs stay LOCKED for High-Tier — moving straight to Phase 2 (Standard Lite)!",
                flush=True,
            )
            return

        left_target = target_this_run - run_state["processed_attempts"]
        cur_bs = min(switcher.batch_size, left_target, len(queue_indices) - cursor)
        idx_slice = queue_indices[cursor : cursor + cur_bs]
        batch_qs = [master[i] for i in idx_slice]
        batch_ids = [str(q.get("id")) for q in batch_qs]
        single_item = len(batch_qs) == 1
        batch_tags = "+".join(sorted({kind_by_id.get(qid, "NEW") for qid in batch_ids}))
        reason_hint = route_reason_by_id.get(batch_ids[0], "")

        print(
            f"\n✨ [{phase_label} | {switcher.tier_label} | {batch_tags}] "
            f"Progress {run_state['processed_attempts'] + 1}..{run_state['processed_attempts'] + len(batch_qs)}/{target_this_run} "
            f"| {len(batch_qs)} Q(s) [{switcher.active_model}] | {batch_ids[0]}"
            + (f" ({reason_hint})" if reason_hint else "")
            + (f" (+{len(batch_qs) - 1} more)" if len(batch_qs) > 1 else ""),
            flush=True,
        )

        try:
            # Selective Live Tavily Web Search ONLY for dynamic data questions (0 Gemini calls!)
            dynamic_in_batch = [q for q in batch_qs if is_dynamic_data_question(q)[0]]
            live_brief = ""
            if dynamic_in_batch and search_helper is not None:
                live_brief = search_helper.fetch_updates_for_questions(dynamic_in_batch, global_deadline_ts)

            payload = build_batch_payload(batch_qs)
            prompt = build_enrich_prompt(payload, single_item, live_web_brief=live_brief)
            results, used_model = switcher.generate_enriched(
                prompt,
                phase_deadline_ts=phase_deadline_ts,
                global_deadline_ts=global_deadline_ts,
                single_item=single_item,
            )
            res_map = {str(r.get("id")): r for r in results if isinstance(r, dict) and r.get("id")}

            # Single-item retry ONLY on Lite tier (saves High-tier calls)
            if single_item and current_tier == "lite":
                qid = batch_ids[0]
                item = res_map.get(qid)
                if item:
                    ok, reason = validate_360_quality(item, batch_qs[0])
                    if not ok:
                        print(f"   🔁 [LITE] Quality gate rejected ({reason}) — retrying once...", flush=True)
                        time.sleep(cur_sleep)
                        retry_prompt = build_enrich_prompt(payload, True, retry_feedback=reason, live_web_brief=live_brief)
                        results, used_model = switcher.generate_enriched(
                            retry_prompt,
                            phase_deadline_ts=phase_deadline_ts,
                            global_deadline_ts=global_deadline_ts,
                            single_item=True,
                        )
                        res_map = {str(r.get("id")): r for r in results if isinstance(r, dict) and r.get("id")}

            batch_updated = 0
            for qid in batch_ids:
                item = res_map.get(qid)
                if not item or qid not in id_to_idx:
                    print(f"   ⚠️ Missing response for {qid}; skipped (will retry next run).", flush=True)
                    run_state["skipped"] += 1
                    continue
                target = master[id_to_idx[qid]]
                ok, reason = validate_360_quality(item, target)
                if not ok:
                    print(f"   ⚠️ Quality gate skipped {qid} ({reason}); skipped (will retry next run).", flush=True)
                    run_state["skipped"] += 1
                    continue

                target["whyCorrect"] = format_bilingual_rich(item["whyCorrect"])
                target["whyWrong"] = format_bilingual_rich(item["whyWrong"])
                target["keyTakeaway"] = format_bilingual_rich(item["keyTakeaway"])
                target["didYouKnow"] = format_bilingual_rich(item["didYouKnow"])
                done_ids.add(qid)
                if is_dynamic_data_question(target)[0]:
                    dynamic_refreshed_ids.add(qid)
                batch_updated += 1

                kind = kind_by_id.get(qid, "NEW")
                if kind == "LEGACY-TRAP":
                    run_state["upgraded_legacy"] += 1
                else:
                    run_state["upgraded_new"] += 1

                if route_reason_by_id.get(qid) != "Standard-Factual":
                    run_state["upgraded_deep"] += 1
                else:
                    run_state["upgraded_std"] += 1

                src = target.get("source") if isinstance(target.get("source"), dict) else {}
                q_pair = extract_text_pair(target.get("q"))
                run_state["upgraded_log"].append({
                    "kind": f"{phase_label}/{kind}",
                    "model": used_model,
                    "id": qid,
                    "exam": f"{src.get('exam', '')} {target.get('year', '')}".strip(),
                    "subject": target.get("subject", ""),
                    "subSubject": target.get("subSubject", ""),
                    "topic": target.get("topic", "General"),
                    "q_hi": _plain_text(q_pair["hi"])[:90],
                    "q_en": _plain_text(q_pair["en"])[:90],
                })

            if batch_updated > 0:
                save_master_questions(master)
                save_enrich_progress(done_ids, dynamic_refreshed_ids)
                ready_now = latest_ready_start + run_state["upgraded_new"] + run_state["upgraded_legacy"]
                print(
                    f"   ↳ Upgraded {batch_updated}/{len(batch_qs)} via [{used_model}] "
                    f"| Ready: {ready_now}/{total_eligible}",
                    flush=True,
                )

            cursor += len(batch_qs)
            run_state["processed_attempts"] += len(batch_qs)
            time.sleep(cur_sleep)

        except TimeoutError as te:
            code = str(te)
            if code == "TIME_GUARD_REACHED":
                print("⏸️ Reached 20-minute global safety guard. Completed questions safely saved for Auto-Resume!", flush=True)
                run_state["time_guard_hit"] = True
                return

            if code == "PHASE_CAP_REACHED":
                print(
                    f"⏱️ [{phase_label} / {switcher.tier_label}] Reached Phase-1 time cap while Standard Qs are waiting. "
                    f"Remaining Deep Qs stay LOCKED for High-Tier — switching immediately to Phase 2 (Standard Lite)!",
                    flush=True,
                )
                return

            if code == "SERVER_OVERLOADED_503":
                if phase_label == "DEEP" and has_next_phase:
                    print(
                        "⚠️ [DEEP / HIGH-TIER] High models busy (503/slow). Remaining Deep Qs stay LOCKED for High-Tier "
                        "(never downgraded to Lite) — moving directly to Phase 2 (Standard Lite)!",
                        flush=True,
                    )
                else:
                    print(
                        f"⚠️ [{phase_label} / {switcher.tier_label}] Servers temporarily busy (503/slow). "
                        f"Progress saved safely — retry in 15 mins.",
                        flush=True,
                    )
                return

            if current_tier == "high" and allow_lite_fallback:
                print("\n" + "!" * 68, flush=True)
                print("🔓 ALL HIGH MODELS HIT DAILY QUOTA! Now unlocking Tier 2: Lite-Micro (1 Q/call).", flush=True)
                print("!" * 68 + "\n", flush=True)
                current_tier = "lite"
                switcher = CleanModelSwitcher(api_key, LITE_MODELS, "LITE-TIER", LITE_BATCH_SIZE, LITE_TIMEOUT_SEC)
                cur_sleep = LITE_SLEEP_SEC
                continue

            if phase_label == "DEEP" and has_next_phase:
                print(
                    "🔒 [DEEP / HIGH-TIER] All High models hit daily quota! Remaining Deep Qs stay safely LOCKED "
                    "for High quota (NOT downgraded to Lite) — continuing with Phase 2 (Standard Lite)!",
                    flush=True,
                )
            else:
                print(f"🛑 All [{switcher.tier_label}] model buckets hit daily quota. Progress safely saved!", flush=True)
            return

        except Exception as e:
            print(f"❌ Error on {batch_ids}: {e}", flush=True)
            cursor += len(batch_qs)
            run_state["processed_attempts"] += len(batch_qs)
            time.sleep(cur_sleep)


# ================= MAIN PIPELINE =================
def main():
    run_start = time.time()
    global_deadline_ts = run_start + MAX_RUN_SECONDS

    master = load_master_questions()
    done_ids, dynamic_refreshed_ids = load_enrich_progress()
    id_to_idx = {str(q.get("id")): i for i, q in enumerate(master) if q.get("id")}
    api_key = os.environ.get("GEMINI_API_KEY", "")
    tavily_key = os.environ.get("TAVILY_API_KEY", "")
    search_helper = TavilySearchHelper(tavily_key) if ENABLE_LIVE_SEARCH else None

    run_state = {
        "processed_attempts": 0,
        "upgraded_new": 0,
        "upgraded_legacy": 0,
        "upgraded_deep": 0,
        "upgraded_std": 0,
        "skipped": 0,
        "time_guard_hit": False,
        "upgraded_log": [],
    }

    # ---------- SPECIAL MODE: REFRESH ONLY DYNAMIC DATA QUESTIONS ----------
    if ENRICH_MODE == "refresh_dynamic_data":
        pending_dyn, kind_by_id, reason_by_id, skipped_lang, already_refreshed, stale_auto = build_dynamic_refresh_queue(
            master, dynamic_refreshed_ids, ENRICH_ORDER, SUBJECT_FILTER
        )
        total_dyn = len(pending_dyn) + already_refreshed
        target_this_run = min(MAX_QUESTIONS_PER_RUN, len(pending_dyn))

        print(
            f"📊 Master Bank: {len(master)} | Subject Filter: [{SUBJECT_FILTER}] | "
            f"Dynamic Data Qs Found: {total_dyn} (Verified Fresh: {already_refreshed}, Pending Refresh: {len(pending_dyn)} "
            f"[Auto-Caught Stale: {stale_auto}]) | Mode: [refresh_dynamic_data] | Target This Run: {target_this_run}",
            flush=True,
        )

        if not pending_dyn:
            print(f"🎉 All dynamic data questions for subject [{SUBJECT_FILTER}] already have fresh latest official data!", flush=True)
            return

        try:
            print(
                f"\n🌐 [REFRESH-DYNAMIC-DATA]: Updating {target_this_run} dynamic survey/stats/budget Qs on HIGH-TIER (4 Qs/call + Clean Current-FY Tavily Search) "
                f"| Static & already-fresh Qs completely untouched!",
                flush=True,
            )
            high_sw = CleanModelSwitcher(
                api_key,
                HIGH_MODELS,
                "HIGH-TIER",
                HIGH_BATCH_SIZE,
                HIGH_TIMEOUT_SEC,
                max_busy_streak=8,
            )
            run_queue_phase(
                queue_indices=pending_dyn,
                phase_label="DYN",
                switcher=high_sw,
                search_helper=search_helper,
                cur_sleep=HIGH_SLEEP_SEC,
                allow_lite_fallback=False,
                has_next_phase=False,
                api_key=api_key,
                master=master,
                done_ids=done_ids,
                dynamic_refreshed_ids=dynamic_refreshed_ids,
                id_to_idx=id_to_idx,
                kind_by_id=kind_by_id,
                route_reason_by_id=reason_by_id,
                run_state=run_state,
                run_start=run_start,
                phase_deadline_ts=global_deadline_ts,
                global_deadline_ts=global_deadline_ts,
                target_this_run=target_this_run,
                total_eligible=total_dyn,
                latest_ready_start=already_refreshed,
            )
        finally:
            upgraded_log = run_state["upgraded_log"]
            if upgraded_log:
                print("\n" + "=" * 68, flush=True)
                print(f"📋 DYNAMIC DATA REFRESHED LIST ({len(upgraded_log)} Qs):", flush=True)
                print("=" * 68, flush=True)
                for idx, row in enumerate(upgraded_log, start=1):
                    path_lbl = " › ".join(x for x in (row["subject"], row["subSubject"], row["topic"]) if x)
                    print(f"{idx}. [{row['kind']} | {row['model']}] {path_lbl} | {row['exam']} (ID: {row['id']})", flush=True)
                    print(f"   HI: {row['q_hi']}", flush=True)
                    print(f"   EN: {row['q_en']}", flush=True)
                print("=" * 68, flush=True)

            refreshed_now = already_refreshed + run_state["upgraded_new"]
            rem_dyn = max(0, len(pending_dyn) - run_state["upgraded_new"])
            s_calls = search_helper.search_calls_made if search_helper else 0
            print(
                f"\n✅ Dynamic Refresh Summary: +{run_state['upgraded_new']} Refreshed | "
                f"Tavily Search Calls: {s_calls} | {run_state['skipped']} Skipped | "
                f"Dynamic Fresh: {refreshed_now}/{total_dyn} | Remaining Dynamic: {rem_dyn} | "
                f"Elapsed: {int(time.time() - run_start)}s",
                flush=True,
            )
        return

    # ---------- STANDARD MODES (smart_route / deep_high_only / std_lite_only / etc.) ----------
    pending_indices, pending_new, pending_legacy, kind_by_id, skipped_lang, latest_ready = build_pending_queue(
        master, done_ids, ENRICH_ORDER, UPGRADE_LEGACY_TRAP, SUBJECT_FILTER
    )

    total_eligible = len(pending_indices) + latest_ready

    deep_indices = []
    std_indices = []
    route_reason_by_id = {}
    for idx in pending_indices:
        q = master[idx]
        qid = str(q.get("id"))
        is_deep, reason = is_deep_analytical(q)
        route_reason_by_id[qid] = reason
        if is_deep:
            deep_indices.append(idx)
        else:
            std_indices.append(idx)

    if ENRICH_MODE == "deep_high_only":
        target_this_run = min(MAX_QUESTIONS_PER_RUN, len(deep_indices))
    elif ENRICH_MODE == "std_lite_only":
        target_this_run = min(MAX_QUESTIONS_PER_RUN, len(std_indices))
    else:
        target_this_run = min(MAX_QUESTIONS_PER_RUN, len(pending_indices))

    print(
        f"📊 Master Bank: {len(master)} | Subject Filter: [{SUBJECT_FILTER}] | Language Skipped: {skipped_lang} | "
        f"Latest Trap-Zone Ready: {latest_ready} | Pending New: {len(pending_new)} | "
        f"Legacy Missing Trap Zone: {len(pending_legacy)} | "
        f"Smart Split -> Deep(High): {len(deep_indices)}, Standard(Lite): {len(std_indices)} | "
        f"Mode: [{ENRICH_MODE}] | Target This Run: {target_this_run}",
        flush=True,
    )

    if not pending_indices:
        print("🎉 All eligible non-language questions now have the latest Examiner's Trap Zone format!", flush=True)
        return

    if ENRICH_MODE == "deep_high_only" and not deep_indices:
        print(
            f"✅ All Deep/Analytical Qs are already done! "
            f"({len(std_indices)} Standard Factual Qs remain untouched for std_lite_only or smart_route — 0 High calls wasted.)",
            flush=True,
        )
        return

    if ENRICH_MODE == "std_lite_only" and not std_indices:
        print(
            f"✅ All Standard Factual Qs are already done! "
            f"({len(deep_indices)} Deep/Analytical Qs remain safely LOCKED for High-Tier — run deep_high_only or smart_route when High is free.)",
            flush=True,
        )
        return

    try:
        if ENRICH_MODE == "deep_high_only":
            print(
                f"\n🧠 [DEEP-HIGH-ONLY]: Enriching {target_this_run} Deep/Analytical Qs ONLY on HIGH-TIER (4 Qs/call, full 20m window) "
                f"| Leaving {len(std_indices)} Standard Factual Qs untouched for Lite!",
                flush=True,
            )
            high_sw = CleanModelSwitcher(
                api_key,
                HIGH_MODELS,
                "HIGH-TIER",
                HIGH_BATCH_SIZE,
                HIGH_TIMEOUT_SEC,
                max_busy_streak=8,
            )
            run_queue_phase(
                queue_indices=deep_indices,
                phase_label="DEEP",
                switcher=high_sw,
                search_helper=search_helper,
                cur_sleep=HIGH_SLEEP_SEC,
                allow_lite_fallback=False,
                has_next_phase=False,
                api_key=api_key,
                master=master,
                done_ids=done_ids,
                dynamic_refreshed_ids=dynamic_refreshed_ids,
                id_to_idx=id_to_idx,
                kind_by_id=kind_by_id,
                route_reason_by_id=route_reason_by_id,
                run_state=run_state,
                run_start=run_start,
                phase_deadline_ts=global_deadline_ts,
                global_deadline_ts=global_deadline_ts,
                target_this_run=target_this_run,
                total_eligible=total_eligible,
                latest_ready_start=latest_ready,
            )

        elif ENRICH_MODE == "std_lite_only":
            print(
                f"\n⚡ [STD-LITE-ONLY]: Enriching {target_this_run} Standard Factual Qs ONLY on LITE-TIER (1 Q/call, full 360° Gate) "
                f"| Keeping {len(deep_indices)} Deep/Analytical Qs LOCKED for High-Tier!",
                flush=True,
            )
            lite_sw = CleanModelSwitcher(api_key, LITE_MODELS, "LITE-TIER", LITE_BATCH_SIZE, LITE_TIMEOUT_SEC)
            run_queue_phase(
                queue_indices=std_indices,
                phase_label="STD",
                switcher=lite_sw,
                search_helper=None,
                cur_sleep=LITE_SLEEP_SEC,
                allow_lite_fallback=False,
                has_next_phase=False,
                api_key=api_key,
                master=master,
                done_ids=done_ids,
                dynamic_refreshed_ids=dynamic_refreshed_ids,
                id_to_idx=id_to_idx,
                kind_by_id=kind_by_id,
                route_reason_by_id=route_reason_by_id,
                run_state=run_state,
                run_start=run_start,
                phase_deadline_ts=global_deadline_ts,
                global_deadline_ts=global_deadline_ts,
                target_this_run=target_this_run,
                total_eligible=total_eligible,
                latest_ready_start=latest_ready,
            )

        elif ENRICH_MODE == "smart_route":
            if deep_indices and run_state["processed_attempts"] < target_this_run and not run_state["time_guard_hit"]:
                has_std_waiting = len(std_indices) > 0
                phase1_deadline = min(global_deadline_ts, run_start + PHASE1_MAX_SECONDS) if has_std_waiting else global_deadline_ts
                phase1_busy_cutoff = 4 if has_std_waiting else 8
                cap_note = f" (capped at {PHASE1_MAX_SECONDS // 60}m {PHASE1_MAX_SECONDS % 60}s so Phase 2 Lite always runs)" if has_std_waiting else ""
                print(
                    f"\n🧠 PHASE 1 (SMART ROUTE): Enriching {len(deep_indices)} Deep/Analytical Qs on HIGH-TIER ONLY (4 Qs/call){cap_note}...",
                    flush=True,
                )
                high_sw = CleanModelSwitcher(
                    api_key,
                    HIGH_MODELS,
                    "HIGH-TIER",
                    HIGH_BATCH_SIZE,
                    HIGH_TIMEOUT_SEC,
                    max_busy_streak=phase1_busy_cutoff,
                )
                run_queue_phase(
                    queue_indices=deep_indices,
                    phase_label="DEEP",
                    switcher=high_sw,
                    search_helper=search_helper,
                    cur_sleep=HIGH_SLEEP_SEC,
                    allow_lite_fallback=False,
                    has_next_phase=has_std_waiting,
                    api_key=api_key,
                    master=master,
                    done_ids=done_ids,
                    dynamic_refreshed_ids=dynamic_refreshed_ids,
                    id_to_idx=id_to_idx,
                    kind_by_id=kind_by_id,
                    route_reason_by_id=route_reason_by_id,
                    run_state=run_state,
                    run_start=run_start,
                    phase_deadline_ts=phase1_deadline,
                    global_deadline_ts=global_deadline_ts,
                    target_this_run=target_this_run,
                    total_eligible=total_eligible,
                    latest_ready_start=latest_ready,
                )

            if std_indices and run_state["processed_attempts"] < target_this_run and not run_state["time_guard_hit"]:
                print(f"\n⚡ PHASE 2 (SMART ROUTE): Enriching {len(std_indices)} Standard Factual Qs on LITE-TIER (1 Q/call, full 360° Gate)...", flush=True)
                lite_sw = CleanModelSwitcher(api_key, LITE_MODELS, "LITE-TIER", LITE_BATCH_SIZE, LITE_TIMEOUT_SEC)
                run_queue_phase(
                    queue_indices=std_indices,
                    phase_label="STD",
                    switcher=lite_sw,
                    search_helper=None,
                    cur_sleep=LITE_SLEEP_SEC,
                    allow_lite_fallback=False,
                    has_next_phase=False,
                    api_key=api_key,
                    master=master,
                    done_ids=done_ids,
                    dynamic_refreshed_ids=dynamic_refreshed_ids,
                    id_to_idx=id_to_idx,
                    kind_by_id=kind_by_id,
                    route_reason_by_id=route_reason_by_id,
                    run_state=run_state,
                    run_start=run_start,
                    phase_deadline_ts=global_deadline_ts,
                    global_deadline_ts=global_deadline_ts,
                    target_this_run=target_this_run,
                    total_eligible=total_eligible,
                    latest_ready_start=latest_ready,
                )

        elif ENRICH_MODE == "lite_micro":
            lite_sw = CleanModelSwitcher(api_key, LITE_MODELS, "LITE-TIER", LITE_BATCH_SIZE, LITE_TIMEOUT_SEC)
            run_queue_phase(
                queue_indices=pending_indices,
                phase_label="ALL",
                switcher=lite_sw,
                search_helper=search_helper,
                cur_sleep=LITE_SLEEP_SEC,
                allow_lite_fallback=False,
                has_next_phase=False,
                api_key=api_key,
                master=master,
                done_ids=done_ids,
                dynamic_refreshed_ids=dynamic_refreshed_ids,
                id_to_idx=id_to_idx,
                kind_by_id=kind_by_id,
                route_reason_by_id=route_reason_by_id,
                run_state=run_state,
                run_start=run_start,
                phase_deadline_ts=global_deadline_ts,
                global_deadline_ts=global_deadline_ts,
                target_this_run=target_this_run,
                total_eligible=total_eligible,
                latest_ready_start=latest_ready,
            )

        else:
            high_sw = CleanModelSwitcher(api_key, HIGH_MODELS, "HIGH-TIER", HIGH_BATCH_SIZE, HIGH_TIMEOUT_SEC)
            run_queue_phase(
                queue_indices=pending_indices,
                phase_label="ALL",
                switcher=high_sw,
                search_helper=search_helper,
                cur_sleep=HIGH_SLEEP_SEC,
                allow_lite_fallback=(ENRICH_MODE == "auto_hybrid"),
                has_next_phase=False,
                api_key=api_key,
                master=master,
                done_ids=done_ids,
                dynamic_refreshed_ids=dynamic_refreshed_ids,
                id_to_idx=id_to_idx,
                kind_by_id=kind_by_id,
                route_reason_by_id=route_reason_by_id,
                run_state=run_state,
                run_start=run_start,
                phase_deadline_ts=global_deadline_ts,
                global_deadline_ts=global_deadline_ts,
                target_this_run=target_this_run,
                total_eligible=total_eligible,
                latest_ready_start=latest_ready,
            )
    finally:
        upgraded_log = run_state["upgraded_log"]
        if upgraded_log:
            print("\n" + "=" * 68, flush=True)
            print(f"📋 UPGRADED QUESTIONS LIST ({len(upgraded_log)} Qs) — Open in App → Topics:", flush=True)
            print("=" * 68, flush=True)
            for idx, row in enumerate(upgraded_log, start=1):
                path_lbl = " › ".join(x for x in (row["subject"], row["subSubject"], row["topic"]) if x)
                print(f"{idx}. [{row['kind']} | {row['model']}] {path_lbl} | {row['exam']} (ID: {row['id']})", flush=True)
                print(f"   HI: {row['q_hi']}", flush=True)
                print(f"   EN: {row['q_en']}", flush=True)
            print("=" * 68, flush=True)

        total_upgraded = run_state["upgraded_new"] + run_state["upgraded_legacy"]
        rem_new = max(0, len(pending_new) - run_state["upgraded_new"])
        rem_legacy = max(0, len(pending_legacy) - run_state["upgraded_legacy"])
        rem_deep = max(0, len(deep_indices) - run_state["upgraded_deep"])
        rem_std = max(0, len(std_indices) - run_state["upgraded_std"])
        ready_now = latest_ready + total_upgraded
        s_calls = search_helper.search_calls_made if search_helper else 0
        print(
            f"\n✅ Enricher Run Summary: +{total_upgraded} Upgraded "
            f"(New: {run_state['upgraded_new']}, Legacy: {run_state['upgraded_legacy']} | "
            f"Deep-High: {run_state['upgraded_deep']}, Std-Lite: {run_state['upgraded_std']}) | "
            f"Tavily Search Calls: {s_calls} | {run_state['skipped']} Skipped | "
            f"Latest Ready: {ready_now}/{total_eligible} | "
            f"Remaining New: {rem_new} (Deep: {rem_deep}, Std: {rem_std}) | "
            f"Remaining Legacy: {rem_legacy} | Elapsed: {int(time.time() - run_start)}s",
            flush=True,
        )


if __name__ == "__main__":
    main()
