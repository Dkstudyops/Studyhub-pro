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
BATCH_SIZE = 6           # Sweet spot: 6 Qs/call = up to ~480 Qs/day across 4 full-power buckets
MAX_BATCHES_PER_RUN = max(1, int(os.environ.get("MAX_BATCHES", "25")))
ENRICH_ORDER = os.environ.get("ENRICH_ORDER", "newest_first").strip().lower()
MAX_RUN_SECONDS = 1320   # 22-min safety guard for GitHub's 30-min job limit
SLEEP_BETWEEN_CALLS = 5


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


# ================= FULL-POWER MODEL SWITCHER (NO LITE / NO DEAD 2.5) =================
class FullPowerModelSwitcher:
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
        print(f"🚀 Full-Power Model Pool ({len(self.models)} models, NO lite): {self.models}")

    def _discover_models(self) -> list[str]:
        discovered = []
        skip_keywords = (
            "lite", "gemini-2.5-", "embedding", "tts", "audio", "image", "veo", "robotics",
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
            if "flash" in low:
                tier = 0
            elif "pro" in low:
                tier = 1
            else:
                tier = 2
            return (tier, is_preview, -ver)

        discovered.sort(key=model_rank)

        fallback_models = [
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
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

    def generate_enriched(self, prompt: str, deadline_ts: float) -> list:
        attempts = 0
        busy_streak = 0
        max_attempts = max(20, len(self.models) * 5)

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
                        response_schema=list[EnrichedItem],
                        temperature=0.25,
                        max_output_tokens=65536,
                    ),
                )
                self.quota_hits[model_name] = 0
                busy_streak = 0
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
                        print(f"🛑 Daily quota exhausted on {model_name}; switching bucket.")
                        self.exhausted_models.add(model_name)
                    else:
                        print(f"⏳ Rate limit (429) on {model_name}; cooling 65s & switching...")
                        self.cooldown_until[model_name] = time.time() + 65
                elif any(k in msg for k in ("503", "unavailable", "overloaded", "500", "internal", "deadline")):
                    busy_streak += 1
                    cool = 25 if busy_streak < 8 else 45
                    print(f"⚠️ Server busy ({model_name}) [503 #{busy_streak}]; cooling {cool}s & switching...")
                    self.cooldown_until[model_name] = time.time() + cool
                    if busy_streak >= 16:
                        raise TimeoutError("SERVER_OVERLOADED_503")
                else:
                    print(f"⚠️ Unexpected error on {model_name}: {short_err}")
                    self.cooldown_until[model_name] = time.time() + 30
                    if attempts >= 6:
                        raise

        raise TimeoutError("SERVER_OVERLOADED_503" if busy_streak > 0 else "ALL_MODELS_QUOTA_REACHED")


# ================= HELPERS =================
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
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+•\s+", "\n• ", s)
    s = re.sub(r"([.।])\s+(\([a-eA-E]\)\s+|Options?\s+[A-E]|विकल्प\s*\(?[a-eA-Eक-ङ])", r"\1\n• \2", s)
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


def is_sufficiently_deep(item: dict) -> bool:
    for field in ("whyCorrect", "whyWrong", "keyTakeaway", "didYouKnow"):
        val = item.get(field)
        if not isinstance(val, dict):
            return False
        if len(str(val.get("en") or "").strip()) < 50 or len(str(val.get("hi") or "").strip()) < 40:
            return False
    if len(str(item["whyCorrect"]["en"]).strip()) < 140:
        return False
    return True


# ================= 360° DEEP MENTOR ENRICHER PROMPT =================
def enrich_batch(switcher: FullPowerModelSwitcher, batch_questions: list, deadline_ts: float) -> list:
    payload = build_batch_payload(batch_questions)

    prompt = f"""You are a Senior Indian Competitive Exam Mentor (BPSC, SSC, RRB, CDS, NDA, UPSC Prelims & State PCS).
Upgrade ONLY the 4 explanation boxes (`whyCorrect`, `whyWrong`, `keyTakeaway`, `didYouKnow`) for ALL {len(payload)} existing questions below into **360° Deep Mentor** quality. Maintain equal top depth from Question 1 all the way to Question {len(payload)} — NEVER shorten later items in the batch!

CRITICAL LOCK RULES:
1. NEVER change the `id` and NEVER contradict `lockedCorrectAnswer`. If `existingNoteReference` mentions a BPSC Starred (*) flawed option or official commission answer key dispute, preserve and clearly explain that exact fact!
2. ZERO SHALLOW STUBS: Never write lazy 1-2 line summaries. After reading your 4 boxes, an aspirant should master the ENTIRE mini-topic, its core technical definitions, examples, and 4-6 connected PYQs with zero lingering doubts.
3. ZERO CHILDISH TRIVIA OR FLUFF: No repetitive filler sentences (like Testbook essays) and no irrelevant kiddie GK. Every single extra line must deliver high-yield competitive-exam PYQ value.
4. SUBJECT-ADAPTIVE STYLE:
   - **Science:** Always define core technical terms crisply first (e.g., Enthalpy, Mutualism, Refraction, Mycobiont/Phycobiont) -> exact mechanism/formula/order -> high-yield exam examples & applications.
   - **History:** Exact chronology/years -> cause-effect, key leaders, treaties, sessions, books -> authentic historical inside story / anecdote in `didYouKnow`.
   - **Polity:** Exact Articles, Schedules, Amendments, Committees, landmark SC cases -> Constitutional Assembly / political backstory in `didYouKnow`.
   - **Geography:** Location/map anchor -> physical/climatic mechanism -> India & Bihar PYQ linkage.
   - **Economy:** Crisp exam-level definition of economic terms -> RBI/Budget/Committee PYQ linkage -> real Indian economic history context.
   - **Current Affairs:** Core event/scheme/report facts (who, when, objective, nodal ministry/body) -> linked static GK & Bihar/National PYQ facts.

EXACT BOX-BY-BOX BLUEPRINT (BOTH `en` AND NATURAL DEVANAGARI `hi`):
Use ONLY clean HTML `<b>...</b>` and `<br>` (NEVER markdown `**`, NEVER LaTeX `$` or `\\frac` — use clean Unicode `×`, `÷`, `→`, `∝`, `√`, `π`, `Ω`, `Å`, `°C`, `²`, `₂`, `H₂SO₄`, `SO₂`, `10⁻¹⁰ m`).

1. `whyCorrect` (3 to 4 substantive `•` bullets separated by `<br>`):
   - Bullet 1 (`• <b>Concept:</b> ...` / `• <b>अवधारणा:</b> ...`): Crisp, exam-level definition of the key term/principle involved and why the locked correct option is right.
   - Bullet 2 (`• <b>Mechanism / Structure:</b>` or `• <b>Key Facts / Formula:</b>`): Deep factual breakdown (components, formula, equation, Article/year, sequence/order) that removes every conceptual doubt.
   - Bullet 3-4: 1-2 high-yield exam specifics/applications directly tied to the correct answer (and commission dispute note if applicable).

2. `whyWrong` (SEPARATE `<br>` bullet for EVERY wrong option — NEVER glue options on one line!):
   - Format: `• <b>Option A (Name):</b> Why it is wrong + 1-2 genuine BPSC/SSC/RRB/CDS PYQ examples or exam identities of this option.<br>• <b>Option B (Name):</b> ...`
   - Hindi format: `• <b>विकल्प A (नाम):</b> गलत क्यों है + इस विकल्प के 1-2 असली परीक्षा उदाहरण / PYQ तथ्य।<br>• <b>विकल्प B (नाम):</b> ...`
   - If an option is "More than one" / "None of the above", briefly explain why it does not apply here and focus extra PYQ depth on the substantive options.

3. `keyTakeaway` (360° Master Revision Capsule — PUT EACH ITEM ON ITS OWN `<br>` LINE so UI badges render separately!):
   - Line 1: `• <b>360° Revision Capsule:</b> ...` (Hindi: `• <b>360° रिवीज़न कैप्सूल:</b> ...`) — 2-3 high-yield connected PYQ facts, sister examples, or a compact comparison from this mini-topic.
   - Line 2: `<br>• <b>⚡ Confusion Killer:</b> ...` (Hindi: `<br>• <b>⚡ कन्फ़्यूज़न किलर:</b> ...`) — sharp `A vs B` side-by-side contrast of closely confused exam terms, formulas, articles, or treaties.
   - Line 3 (ONLY when a genuine PYQ examiner trap exists — NEVER invent fake traps!): `<br>• <b>⚠️ Exam Trap:</b> ...` (Hindi: `<br>• <b>⚠️ परीक्षा ट्रैप:</b> ...`) — real mistake aspirants make in BPSC/SSC/RRB/CDS PYQs.
   - Line 4: `<br>• <b>🎯 Next Exam Twist:</b> ...` (Hindi: `<br>• <b>🎯 अगला संभावित सवाल:</b> ...`) — exact sister-question or twisted angle frequently asked next in competitive exams.

4. `didYouKnow` (Engaging + 100% Exam-Relevant):
   - Share an authentic historical, constitutional, or scientific anecdote / origin story / real-world mechanism that locks the concept into memory permanently AND ties to a bonus exam-worthy PYQ fact (2-3 crisp sentences, zero childish trivia).

Return ONLY a valid JSON array with exact matching `id` values for all {len(payload)} items.

QUESTIONS TO ENRICH:
{json.dumps(payload, ensure_ascii=False)}"""

    return switcher.generate_enriched(prompt, deadline_ts)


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
    print(f"📊 Master Bank: {len(master)} | Language Skipped: {skipped_lang} | Already Enriched: {len(done_ids)} | Pending: {len(pending_indices)}")

    if not pending_indices:
        print("🎉 All eligible non-language questions are already upgraded to 360° Deep Mentor quality!")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "")
    switcher = FullPowerModelSwitcher(api_key)

    batches_done = 0
    enriched_this_run = 0

    for start in range(0, len(pending_indices), BATCH_SIZE):
        elapsed = time.time() - run_start
        if batches_done >= MAX_BATCHES_PER_RUN or elapsed >= MAX_RUN_SECONDS:
            reason = f"time guard ({int(elapsed)}s)" if elapsed >= MAX_RUN_SECONDS else f"batch limit ({MAX_BATCHES_PER_RUN})"
            print(f"⏸️ Reached {reason}. Safely saved — run workflow again to auto-resume!")
            break

        idx_slice = pending_indices[start : start + BATCH_SIZE]
        batch_qs = [master[i] for i in idx_slice]
        batch_ids = [str(q.get("id")) for q in batch_qs]

        print(f"\n✨ Batch {batches_done + 1}/{MAX_BATCHES_PER_RUN} | Enriching {len(batch_qs)} Qs [{switcher.active_model}] | IDs: {batch_ids}")

        try:
            results = enrich_batch(switcher, batch_qs, deadline_ts)
            res_map = {str(r.get("id")): r for r in results if isinstance(r, dict) and r.get("id")}

            batch_updated = 0
            for qid in batch_ids:
                item = res_map.get(qid)
                if not item or qid not in id_to_idx:
                    print(f"   ⚠️ Missing response for {qid}; will retry in next run.")
                    continue
                if not is_sufficiently_deep(item):
                    print(f"   ⚠️ Shallow response rejected for {qid}; will retry in next run.")
                    continue

                target = master[id_to_idx[qid]]
                target["whyCorrect"] = format_bilingual_rich(item["whyCorrect"])
                target["whyWrong"] = format_bilingual_rich(item["whyWrong"])
                target["keyTakeaway"] = format_bilingual_rich(item["keyTakeaway"])
                target["didYouKnow"] = format_bilingual_rich(item["didYouKnow"])
                done_ids.add(qid)
                batch_updated += 1
                enriched_this_run += 1

            if batch_updated > 0:
                save_master_questions(master)
                save_enrich_progress(done_ids)
                print(f"   ↳ Upgraded {batch_updated}/{len(batch_qs)} Qs | Total Enriched: {len(done_ids)}/{total_eligible}")

            batches_done += 1
            time.sleep(SLEEP_BETWEEN_CALLS)

        except TimeoutError as te:
            code = str(te)
            if code == "TIME_GUARD_REACHED":
                print("⏸️ Reached 22-minute safety guard. Completed batches safely saved for Auto-Resume!")
            elif code == "SERVER_OVERLOADED_503":
                print("⚠️ Google servers are temporarily busy (503). Completed batches safely saved — retry after 15-20 mins!")
            else:
                print("🛑 All full-power model buckets hit daily quota. Completed batches safely saved for tomorrow!")
            break
        except Exception as e:
            print(f"❌ Error on batch {batches_done + 1}: {e}")
            break

    remaining = max(0, len(pending_indices) - enriched_this_run)
    print(f"\n✅ Enricher Run Summary: +{enriched_this_run} Upgraded | Total Done: {len(done_ids)} | Remaining: {remaining} | Elapsed: {int(time.time() - run_start)}s")


if __name__ == "__main__":
    main()
