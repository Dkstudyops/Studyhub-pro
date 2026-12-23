import json
import os
import re
import time
from pathlib import Path
from pydantic import BaseModel
from google import genai
from google.genai import types

# ================= CONFIGURATION =================
ROOT = Path(__file__).resolve().parent.parent
QUESTIONS_FILE = ROOT / "data" / "questions.js"
PROGRESS_FILE = ROOT / "scripts" / "enrich_progress.json"

SKIP_SUBJECTS = {"english language", "hindi language"}

ENRICH_MODE = os.environ.get("ENRICH_MODE", "lite_micro").strip().lower()
ENRICH_ORDER = os.environ.get("ENRICH_ORDER", "newest_first").strip().lower()

# Support clean MAX_QUESTIONS input (with backward compatibility for MAX_BATCHES)
if ENRICH_MODE == "full_power":
    BATCH_SIZE = 6
    SLEEP_BETWEEN_CALLS = 5.0
    MODEL_POOL = [
        "gemini-4-hydrogen",
        "gemini-helium",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.7-flash",
        "gemini-3.5-flash",
    ]
else:
    ENRICH_MODE = "lite_micro"
    BATCH_SIZE = 1       # 1 Q/call gives maximum depth & zero fatigue on Lite models
    SLEEP_BETWEEN_CALLS = 3.2
    MODEL_POOL = [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]

if os.environ.get("MAX_QUESTIONS"):
    MAX_QUESTIONS_PER_RUN = max(1, int(os.environ["MAX_QUESTIONS"]))
elif os.environ.get("MAX_BATCHES"):
    MAX_QUESTIONS_PER_RUN = max(1, int(os.environ["MAX_BATCHES"]) * BATCH_SIZE)
else:
    MAX_QUESTIONS_PER_RUN = 120

MAX_RUN_SECONDS = 1320   # 22-min safety guard for GitHub's 30-min job limit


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


# ================= CLEAN MODEL SWITCHER =================
class CleanModelSwitcher:
    def __init__(self, api_key: str, models: list[str], mode_name: str):
        key = api_key.strip()
        if not key:
            raise ValueError("GEMINI_API_KEY secret is empty!")

        self.client = genai.Client(api_key=key)
        self.models = list(models)
        self.dead_models = set()
        self.exhausted_models = set()
        self.cooldown_until = {}
        self.quota_hits = {}
        self.active_model = self.models[0]
        print(f"🚀 Mode: [{mode_name}] | Batch Size: {BATCH_SIZE} Q/call | Models: {self.models}")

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

    def generate_enriched(self, prompt: str, deadline_ts: float, single_item: bool) -> tuple[list, str]:
        attempts = 0
        busy_streak = 0
        max_attempts = max(16, len(self.models) * 6)
        schema = EnrichedItem if single_item else list[EnrichedItem]

        while attempts < max_attempts:
            if time.time() >= deadline_ts:
                raise TimeoutError("TIME_GUARD_REACHED")

            model_name, wait_sec = self._pick_next_model()
            if not model_name:
                raise TimeoutError("ALL_MODELS_QUOTA_REACHED")

            if wait_sec > 0:
                if time.time() + wait_sec >= deadline_ts:
                    raise TimeoutError("TIME_GUARD_REACHED")
                if wait_sec > 90:
                    raise TimeoutError("ALL_MODELS_QUOTA_REACHED")
                print(f"⏳ Models cooling down. Waiting {wait_sec}s for {model_name}...")
                time.sleep(wait_sec)

            if model_name != self.active_model:
                print(f"🔄 Switching model: {self.active_model} → {model_name}")
                self.active_model = model_name

            attempts += 1
            try:
                resp = self.client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema,
                        temperature=0.25,
                        max_output_tokens=16384 if single_item else 65536,
                    ),
                )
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
                    print(f"🚫 Dropping unavailable model {model_name}: {short_err}")
                    self.dead_models.add(model_name)
                elif any(k in msg for k in ("429", "quota", "resource_exhausted", "rate limit")):
                    hits = self.quota_hits.get(model_name, 0) + 1
                    self.quota_hits[model_name] = hits
                    if hits >= 2 or "per day" in msg or "daily" in msg:
                        print(f"🛑 Daily quota exhausted on {model_name}; switching to next model.")
                        self.exhausted_models.add(model_name)
                    else:
                        print(f"⏳ Rate limit (429) on {model_name}; cooling 65s & switching...")
                        self.cooldown_until[model_name] = time.time() + 65
                elif any(k in msg for k in ("503", "unavailable", "overloaded", "500", "internal", "deadline")):
                    busy_streak += 1
                    cool = 20 if busy_streak < 8 else 40
                    print(f"⚠️ Server busy ({model_name}) [503 #{busy_streak}]; cooling {cool}s & switching...")
                    self.cooldown_until[model_name] = time.time() + cool
                    if busy_streak >= 14:
                        raise TimeoutError("SERVER_OVERLOADED_503")
                else:
                    print(f"⚠️ Unexpected error on {model_name}: {short_err}")
                    self.cooldown_until[model_name] = time.time() + 25
                    if attempts >= 6:
                        raise

        raise TimeoutError("SERVER_OVERLOADED_503" if busy_streak > 0 else "ALL_MODELS_QUOTA_REACHED")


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
    if not QUESTIONS_FILE.exists():
        raise FileNotFoundError(f"Missing {QUESTIONS_FILE}")
    raw = QUESTIONS_FILE.read_text(encoding="utf-8").strip()
    raw = re.sub(r"^[\s\S]*?window\.MASTER_QUESTIONS\s*=\s*", "", raw)
    raw = re.sub(r";\s*$", "", raw).strip()
    return json.loads(raw) if raw else []


def save_master_questions(questions: list):
    output = f"window.MASTER_QUESTIONS = {json.dumps(questions, ensure_ascii=False, indent=2)};\n"
    QUESTIONS_FILE.write_text(output, encoding="utf-8")


def load_enrich_progress() -> set:
    if not PROGRESS_FILE.exists():
        return set()
    try:
        data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        return set(data.get("enriched_ids", []))
    except Exception:
        return set()


def save_enrich_progress(done_ids: set):
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "360_deep_mentor_v1",
        "enriched_count": len(done_ids),
        "enriched_ids": sorted(done_ids),
    }
    PROGRESS_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def format_rich_html(text: str) -> str:
    if not text:
        return ""
    s = str(text).strip()
    # Convert accidental Markdown bold to clean HTML <b>
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    # Strip stray LaTeX $ wrappers if any slip in
    s = s.replace("$$", "").replace("$", "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    # Break glued bullets, option labels, and micro-cards onto separate lines
    s = re.sub(r"\s+•\s+", "\n• ", s)
    s = re.sub(r"([.।])\s+(\([a-eA-E]\)\s+|Options?\s+\(?[A-E]|विकल्प\s*\(?[a-eA-Eक-ङ])", r"\1\n• \2", s)
    s = re.sub(r"([^\n•>])\s+((?:<b>\s*)?(?:⚡|⚠️|🎯))", r"\1\n• \2", s)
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


def build_batch_payload(batch_questions: list) -> list:
    opt_tags = ["A", "B", "C", "D", "E"]
    payload = []
    for q in batch_questions:
        opts = q.get("options", {})
        if isinstance(opts, list):
            en_opts, hi_opts = opts, opts
        else:
            en_opts = opts.get("en") or []
            hi_opts = opts.get("hi") or en_opts

        c_idx = q.get("correct", 0)
        c_tag = opt_tags[c_idx] if isinstance(c_idx, int) and 0 <= c_idx < len(opt_tags) else str(c_idx)
        c_en = en_opts[c_idx] if isinstance(c_idx, int) and 0 <= c_idx < len(en_opts) else ""
        c_hi = hi_opts[c_idx] if isinstance(c_idx, int) and 0 <= c_idx < len(hi_opts) else ""

        src = q.get("source") if isinstance(q.get("source"), dict) else {}
        existing_why = extract_text_pair(q.get("whyCorrect") or q.get("explanation"))

        payload.append({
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
        })
    return payload


# ================= STRICT 360° QUALITY GATE (CATCHES LITE SHORTCUTS) =================
def validate_360_quality(item: dict) -> tuple[bool, str]:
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

    if len(wc_en) < 180 or len(wc_hi) < 150 or wc_en.count("<br>") < 1:
        return False, "whyCorrect is too short or lacks multi-bullet depth (need 3 crisp bullets with concept + mechanism + exam facts)"
    if len(ww_en) < 130 or len(ww_hi) < 110:
        return False, "whyWrong is too short (must break down each wrong option on its own bullet with PYQ examples)"
    if len(kt_en) < 160 or len(kt_hi) < 140:
        return False, "keyTakeaway is too short (must include 360° Revision Capsule + Confusion Killer + Next Exam Twist)"
    if ("confusion killer" not in kt_en.lower() and "⚡" not in kt_en):
        return False, "keyTakeaway missing '⚡ Confusion Killer:' micro-card"
    if ("next exam twist" not in kt_en.lower() and "🎯" not in kt_en):
        return False, "keyTakeaway missing '🎯 Next Exam Twist:' micro-card"
    if len(dyk_en) < 80 or len(dyk_hi) < 70:
        return False, "didYouKnow is too short (need engaging anecdote/origin or memory hook + bonus PYQ fact)"

    return True, "OK"


# ================= 360° DEEP MENTOR PROMPT (WITH GOLD ANCHOR FOR LITE) =================
GOLD_ANCHOR_EXAMPLE = """GOLD-STANDARD DEPTH EXAMPLE (Match this exact depth, tone, HTML & structure):
- whyCorrect.en: "• <b>Concept (Mutualism):</b> A positive symbiotic interaction (+/+) where both organisms derive essential mutual benefits.<br>• <b>Composite Structure of Lichen:</b> Formed by a <b>Fungus (Mycobiont)</b> and an <b>Alga (Phycobiont)</b> living together.<br>• <b>Division of Labour:</b> The alga contains chlorophyll and synthesizes <b>food (carbohydrates)</b> via photosynthesis, while the fungus provides <b>shelter</b> and absorbs <b>water & minerals</b>."
- whyWrong.en: "• <b>Option A (Parasitism | +/-):</b> One organism benefits at the host's expense. <b>PYQ Examples:</b> Cuscuta (Amarbel), Plasmodium (malaria), Tapeworm.<br>• <b>Option C (Commensalism | +/0):</b> One benefits while the other is unaffected. <b>PYQ Examples:</b> Orchid on mango branch, Barnacles on whale, Cattle Egret.<br>• <b>Option D (Conversion):</b> Not a valid ecological interaction type."
- keyTakeaway.en: "• <b>360° Revision Capsule:</b> Lichen is the best bio-indicator of <b>SO₂ air pollution</b>, source of <b>Litmus paper (Roccella)</b>, and a <b>Pioneer species</b> on bare rock. Other Mutualism PYQs: <b>Rhizobium</b> in legumes & <b>Mycorrhiza</b> (fungi + higher plant roots).<br>• <b>⚡ Confusion Killer:</b> Lichen = <b>Fungus + Alga</b> | Mycorrhiza = <b>Fungus + Higher Plant Roots</b>.<br>• <b>⚠️ Exam Trap:</b> Aspirants often confuse Commensalism (+/0) with Mutualism (+/+) or mistakenly assume Lichen is a single plant species.<br>• <b>🎯 Next Exam Twist:</b> Expect a direct PYQ asking which gas kills lichens (<b>SO₂</b>) or which organism yields natural litmus dye (<b>Roccella lichen</b>)."
- didYouKnow.en: "The red and blue <b>litmus paper</b> used in chemistry labs is extracted from <b>Roccella</b> lichen! Because lichens lack a protective waxy cuticle, they directly absorb dissolved <b>SO₂</b> from polluted air and die—making their absence in industrial cities a live pollution alarm."
"""


def build_enrich_prompt(payload: list, single_item: bool, retry_feedback: str = "") -> str:
    data_str = json.dumps(payload[0] if single_item else payload, ensure_ascii=False)
    target_desc = "this SINGLE question" if single_item else f"ALL {len(payload)} questions"
    return_desc = (
        "Return ONLY a valid JSON object matching the schema with the exact `id`."
        if single_item
        else f"Return ONLY a valid JSON array with exact matching `id` values for all {len(payload)} items."
    )

    feedback_block = ""
    if retry_feedback:
        feedback_block = (
            f"\n⚠️ PREVIOUS DRAFT WAS REJECTED FOR THIS REASON: {retry_feedback}\n"
            f"Fix that completely now — write full 360° Deep Mentor depth with zero shortcuts!\n"
        )

    return f"""You are a Senior Indian Competitive Exam Mentor (BPSC, SSC, RRB, CDS, NDA, UPSC Prelims & State PCS).
Upgrade ONLY the 4 explanation boxes (`whyCorrect`, `whyWrong`, `keyTakeaway`, `didYouKnow`) for {target_desc} into **360° Deep Mentor** quality.
{feedback_block}
CRITICAL LOCK RULES:
1. NEVER change `id` and NEVER contradict `lockedCorrectAnswer`. If `existingNoteReference` mentions a BPSC Starred (*) flawed option or commission dispute, preserve and clearly explain that exact fact!
2. ZERO SHALLOW STUBS: Never write lazy 1-2 line summaries. After reading your 4 boxes, an aspirant must master the ENTIRE mini-topic, its core technical definitions, examples, and 4-6 connected PYQs with zero doubts left.
3. ZERO CHILDISH TRIVIA OR REPETITIVE FLUFF: Every sentence must deliver real competitive-exam PYQ value (no kiddie GK, no repetitive Testbook-style essay padding).
4. SUBJECT-ADAPTIVE DEPTH:
   - **Science:** Define core technical terms crisply first -> mechanism/components/formula/order -> high-yield exam examples & applications.
   - **History:** Exact chronology/years -> cause-effect, leaders, treaties, sessions, books -> authentic historical backstory in `didYouKnow`.
   - **Polity:** Exact Articles, Schedules, Amendments, Committees, SC judgments -> Constitutional Assembly / political backstory in `didYouKnow`.
   - **Geography:** Location/map anchor -> physical/climatic mechanism -> India & Bihar PYQ linkage.
   - **Economy:** Crisp definition of economic terms -> RBI/Budget/Committee PYQ linkage -> real Indian economic context.
   - **Current Affairs:** Core scheme/event/report facts -> linked static GK & Bihar/National PYQ facts.

EXACT BOX-BY-BOX BLUEPRINT (BOTH `en` AND NATURAL DEVANAGARI `hi`):
Use ONLY clean HTML `<b>...</b>` and `<br>` (NEVER markdown `**`, NEVER LaTeX `$` or `\\frac` — use clean Unicode `×`, `÷`, `→`, `∝`, `√`, `π`, `Ω`, `Å`, `°C`, `²`, `₂`, `H₂SO₄`, `SO₂`, `10⁻¹⁰ m`).

1. `whyCorrect` (3 substantive `•` bullets separated by `<br>`):
   - Bullet 1 (`• <b>Concept:</b> ...` / `• <b>अवधारणा:</b> ...`): Crisp exam-level definition of the key term/principle + why the locked answer is right.
   - Bullet 2 (`• <b>Mechanism / Key Facts:</b> ...` / `• <b>प्रक्रिया / मुख्य तथ्य:</b> ...`): Deep breakdown (components, formula, order/trend, Article/year) leaving zero conceptual doubt.
   - Bullet 3: High-yield exam application/specifics directly linked to the correct answer (plus commission dispute note if relevant).

2. `whyWrong` (SEPARATE `<br>` bullet for EVERY wrong option — NEVER glue options on one line!):
   - Format EN: `• <b>Option A (Name):</b> Why wrong + 1-2 genuine BPSC/SSC/RRB/CDS PYQ examples or exam identities.<br>• <b>Option B (Name):</b> ...`
   - Format HI: `• <b>विकल्प A (नाम):</b> गलत क्यों है + 1-2 असली परीक्षा उदाहरण / PYQ तथ्य।<br>• <b>विकल्प B (नाम):</b> ...`
   - If an option is "More than one" / "None of the above", briefly note why it doesn't apply and put extra PYQ depth into the substantive options.

3. `keyTakeaway` (PUT EACH ITEM ON ITS OWN `<br>` LINE so UI micro-cards render separately!):
   - Line 1: `• <b>360° Revision Capsule:</b> ...` (HI: `• <b>360° रिवीज़न कैप्सूल:</b> ...`) — 2-3 high-yield connected PYQ facts/sister examples from this mini-topic.
   - Line 2: `<br>• <b>⚡ Confusion Killer:</b> ...` (HI: `<br>• <b>⚡ कन्फ़्यूज़न किलर:</b> ...`) — sharp `A vs B` contrast of closely confused exam terms, formulas, articles, or treaties.
   - Line 3 (ONLY if a genuine PYQ examiner trap exists — NEVER invent fake traps!): `<br>• <b>⚠️ Exam Trap:</b> ...` (HI: `<br>• <b>⚠️ परीक्षा ट्रैप:</b> ...`) — real mistake students make in BPSC/SSC/RRB/CDS PYQs.
   - Line 4: `<br>• <b>🎯 Next Exam Twist:</b> ...` (HI: `<br>• <b>🎯 अगला संभावित सवाल:</b> ...`) — exact sister-question or twisted angle frequently asked next.

4. `didYouKnow` (Engaging + 100% Exam-Relevant, 2-3 crisp sentences):
   - Authentic scientific/historical/constitutional anecdote, origin story, or real-world mechanism tied to a bonus competitive-exam PYQ fact.

{GOLD_ANCHOR_EXAMPLE}

{return_desc}

QUESTION DATA:
{data_str}"""


# ================= MAIN PIPELINE =================
def main():
    run_start = time.time()
    deadline_ts = run_start + MAX_RUN_SECONDS

    master = load_master_questions()
    done_ids = load_enrich_progress()

    id_to_idx = {str(q.get("id")): i for i, q in enumerate(master) if q.get("id")}

    pending_indices = []
    skipped_lang = 0
    for i, q in enumerate(master):
        qid = str(q.get("id") or "").strip()
        if not qid:
            continue
        subj = str(q.get("subject") or "").strip().lower()
        if subj in SKIP_SUBJECTS:
            skipped_lang += 1
            continue
        if qid in done_ids:
            continue
        pending_indices.append(i)

    if ENRICH_ORDER == "newest_first":
        pending_indices.reverse()

    total_eligible = len(pending_indices) + len(done_ids)
    target_this_run = min(MAX_QUESTIONS_PER_RUN, len(pending_indices))
    print(f"📊 Master Bank: {len(master)} | Language Skipped: {skipped_lang} | Already Enriched: {len(done_ids)} | Pending: {len(pending_indices)} | Target This Run: {target_this_run}")

    if not pending_indices:
        print("🎉 All eligible non-language questions are already upgraded to 360° Deep Mentor quality!")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "")
    switcher = CleanModelSwitcher(api_key, MODEL_POOL, ENRICH_MODE)

    processed_attempts = 0
    enriched_this_run = 0
    upgraded_log = []

    for start in range(0, len(pending_indices), BATCH_SIZE):
        elapsed = time.time() - run_start
        if processed_attempts >= target_this_run or elapsed >= MAX_RUN_SECONDS:
            reason = f"time guard ({int(elapsed)}s)" if elapsed >= MAX_RUN_SECONDS else f"target limit ({target_this_run} Qs)"
            print(f"⏸️ Reached {reason}. Safely saved — run workflow again to auto-resume!")
            break

        idx_slice = pending_indices[start : start + BATCH_SIZE]
        batch_qs = [master[i] for i in idx_slice]
        batch_ids = [str(q.get("id")) for q in batch_qs]
        single_item = len(batch_qs) == 1

        print(f"\n✨ Step {processed_attempts + 1}/{target_this_run} | Enriching {len(batch_qs)} Q(s) [{switcher.active_model}] | {batch_ids[0]}")

        try:
            payload = build_batch_payload(batch_qs)
            prompt = build_enrich_prompt(payload, single_item)
            results, used_model = switcher.generate_enriched(prompt, deadline_ts, single_item)
            res_map = {str(r.get("id")): r for r in results if isinstance(r, dict) and r.get("id")}

            # Single-item quality auto-retry if Lite wrote a shallow draft
            if single_item:
                qid = batch_ids[0]
                item = res_map.get(qid)
                if item:
                    ok, reason = validate_360_quality(item)
                    if not ok:
                        print(f"   🔁 Quality gate rejected draft ({reason}) — retrying once with strict depth feedback...")
                        time.sleep(SLEEP_BETWEEN_CALLS)
                        retry_prompt = build_enrich_prompt(payload, True, retry_feedback=reason)
                        results, used_model = switcher.generate_enriched(retry_prompt, deadline_ts, True)
                        res_map = {str(r.get("id")): r for r in results if isinstance(r, dict) and r.get("id")}

            batch_updated = 0
            for qid in batch_ids:
                item = res_map.get(qid)
                if not item or qid not in id_to_idx:
                    print(f"   ⚠️ Missing response for {qid}; will retry in next run.")
                    continue
                ok, reason = validate_360_quality(item)
                if not ok:
                    print(f"   ⚠️ Quality gate skipped {qid} ({reason}); will retry in next run.")
                    continue

                target = master[id_to_idx[qid]]
                target["whyCorrect"] = format_bilingual_rich(item["whyCorrect"])
                target["whyWrong"] = format_bilingual_rich(item["whyWrong"])
                target["keyTakeaway"] = format_bilingual_rich(item["keyTakeaway"])
                target["didYouKnow"] = format_bilingual_rich(item["didYouKnow"])
                done_ids.add(qid)
                batch_updated += 1
                enriched_this_run += 1

                src = target.get("source") if isinstance(target.get("source"), dict) else {}
                q_pair = extract_text_pair(target.get("q"))
                upgraded_log.append({
                    "model": used_model,
                    "id": qid,
                    "exam": f"{src.get('exam', '')} {target.get('year', '')}".strip(),
                    "subject": target.get("subject", ""),
                    "subSubject": target.get("subSubject", ""),
                    "topic": target.get("topic", "General"),
                    "q_hi": q_pair["hi"][:90],
                    "q_en": q_pair["en"][:90],
                })

            if batch_updated > 0:
                save_master_questions(master)
                save_enrich_progress(done_ids)
                print(f"   ↳ Upgraded {batch_updated}/{len(batch_qs)} via [{used_model}] | Total Enriched: {len(done_ids)}/{total_eligible}")

            processed_attempts += len(batch_qs)
            time.sleep(SLEEP_BETWEEN_CALLS)

        except TimeoutError as te:
            code = str(te)
            if code == "TIME_GUARD_REACHED":
                print("⏸️ Reached 22-minute safety guard. Completed questions safely saved for Auto-Resume!")
            elif code == "SERVER_OVERLOADED_503":
                print("⚠️ Google servers are temporarily busy (503). Completed questions safely saved — retry after 15 mins!")
            else:
                print(f"🛑 All [{ENRICH_MODE}] model buckets hit daily quota. Completed questions safely saved!")
            break
        except Exception as e:
            print(f"❌ Error on {batch_ids}: {e}")
            processed_attempts += len(batch_qs)
            time.sleep(SLEEP_BETWEEN_CALLS)

    if upgraded_log:
        print("\n" + "=" * 68)
        print(f"📋 UPGRADED QUESTIONS LIST ({len(upgraded_log)} Qs) — Open in App → Topics:")
        print("=" * 68)
        for idx, row in enumerate(upgraded_log, start=1):
            path_lbl = " › ".join(x for x in (row["subject"], row["subSubject"], row["topic"]) if x)
            print(f"{idx}. [{row['model']}] {path_lbl} | {row['exam']} (ID: {row['id']})")
            print(f"   HI: {row['q_hi']}")
            print(f"   EN: {row['q_en']}")
        print("=" * 68)

    remaining = max(0, len(pending_indices) - enriched_this_run)
    print(f"\n✅ Enricher Run Summary: +{enriched_this_run} Upgraded | Total Done: {len(done_ids)} | Remaining: {remaining} | Elapsed: {int(time.time() - run_start)}s")


if __name__ == "__main__":
    main()
