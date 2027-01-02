import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path
from pydantic import BaseModel
from google import genai
from google.genai import types

# Ensure scripts/ is importable whether invoked from repo root or scripts/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_store import (
    infer_sub_subject,
    is_valid_syllabus_entry,
    load_all_questions,
    load_syllabus,
    match_syllabus_topic,
    migrate_if_needed,
    save_all_questions,
)

# ================= CONFIGURATION =================
ROOT = Path(__file__).resolve().parent.parent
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

# Uses ONLY High-Volume Lite Models (0 High-Tier quota spent!)
LITE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]
BATCH_SIZE = max(10, min(40, int(os.environ.get("BATCH_SIZE", "30"))))
SLEEP_SEC = 3.2
CALL_TIMEOUT_SEC = 100
MAX_RUN_SECONDS = 1150  # Clean stop before 35-min GitHub limit
MAX_QUESTIONS = int(os.environ.get("MAX_QUESTIONS", "4000"))
SUBJECT_FILTER = os.environ.get("SUBJECT_FILTER", "all").strip().lower()
FORCE_RECHECK_ALL = os.environ.get("FORCE_RECHECK_ALL", "false").strip().lower() == "true"


# ================= STRICT OUTPUT SCHEMA =================
class NormalizedTag(BaseModel):
    id: str
    subject: str
    subSubject: str
    topic: str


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


# ================= LITE MODEL SWITCHER =================
class LiteModelSwitcher:
    def __init__(self, api_key: str):
        key = api_key.strip()
        if not key:
            raise ValueError("GEMINI_API_KEY secret is empty!")
        self.client = genai.Client(api_key=key)
        self.models = list(LITE_MODELS)
        self.dead = set()
        self.exhausted = set()
        self.cooldown_until = {}
        self.quota_hits = {}
        self.active_model = self.models[0]

    def _pick(self):
        now = time.time()
        cands = [m for m in self.models if m not in self.dead and m not in self.exhausted]
        if not cands:
            return None, 0
        if self.active_model in cands and self.cooldown_until.get(self.active_model, 0) <= now:
            return self.active_model, 0
        for m in cands:
            if self.cooldown_until.get(m, 0) <= now:
                return m, 0
        soonest = min(cands, key=lambda m: self.cooldown_until.get(m, 0))
        return soonest, max(1, int(self.cooldown_until.get(soonest, now) - now) + 1)

    def classify_batch(self, prompt: str, deadline_ts: float) -> tuple[list, str]:
        attempts = 0
        while attempts < 14:
            rem = deadline_ts - time.time()
            if rem <= 15:
                raise TimeoutError("TIME_GUARD_REACHED")
            model_name, wait_sec = self._pick()
            if not model_name:
                raise TimeoutError("ALL_MODELS_QUOTA_REACHED")
            if wait_sec > 0:
                if wait_sec + 15 >= rem:
                    raise TimeoutError("TIME_GUARD_REACHED")
                wait_sec = min(wait_sec, 65)
                print(f"⏳ [LITE] Cooling down {wait_sec}s for {model_name}...", flush=True)
                time.sleep(wait_sec)
            if model_name != self.active_model:
                print(f"🔄 [LITE] Switching model: {self.active_model} → {model_name}", flush=True)
                self.active_model = model_name

            budget = min(CALL_TIMEOUT_SEC, max(10, int(deadline_ts - time.time()) - 10))
            attempts += 1
            try:
                def _call():
                    return self.client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=list[NormalizedTag],
                            temperature=0.05,
                            max_output_tokens=16384,
                        ),
                    )

                resp = call_with_timeout(_call, budget)
                self.quota_hits[model_name] = 0
                if resp.parsed:
                    return [x.model_dump() for x in resp.parsed], model_name
                txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp.text or "").strip(), flags=re.IGNORECASE)
                data = json.loads(txt)
                return (data if isinstance(data, list) else []), model_name
            except Exception as e:
                msg = str(e).lower()
                short_err = str(e).replace("\n", " ")[:160]
                if any(k in msg for k in ("404", "not_found", "403", "permission_denied")):
                    print(f"🚫 Dropping {model_name}: {short_err}", flush=True)
                    self.dead.add(model_name)
                elif any(k in msg for k in ("429", "quota", "resource_exhausted", "rate limit")):
                    is_daily = any(k in msg for k in ("per day", "per_day", "daily"))
                    hits = self.quota_hits.get(model_name, 0) + 1
                    self.quota_hits[model_name] = hits
                    if is_daily or hits >= 3:
                        print(f"🛑 Daily quota reached on {model_name}.", flush=True)
                        self.exhausted.add(model_name)
                    else:
                        print(f"⏳ Rate limit (429 #{hits}) on {model_name}; cooling 65s...", flush=True)
                        self.cooldown_until[model_name] = time.time() + 65
                else:
                    print(f"⚠️ Error on {model_name}: {short_err} — cooling 40s...", flush=True)
                    self.cooldown_until[model_name] = time.time() + 40
        raise TimeoutError("SERVER_OVERLOADED_503")


# ================= DRIFT & EXAM-TAG DETECTORS (0 API CALLS) =================
MIXED_ID_RX = re.compile(r"(?:^|_)(?:mix|mixed|shuffled|paper|full|mock|set|combined|shift)(?:_|$)")


def detect_expected_subject_from_id(qid: str) -> str:
    """Detects single-subject PDF origin from question ID (e.g., gc_economics_p43_... -> Economy)."""
    low = str(qid or "").lower()
    if MIXED_ID_RX.search(low):
        return ""
    if "eco" in low:
        return "Economy"
    if "hist" in low:
        return "History"
    if "pol" in low or "constit" in low:
        return "Polity"
    if "geo" in low:
        return "Geography"
    if any(k in low for k in ("sci", "phys", "chem", "bio")):
        return "Science"
    return ""


def normalize_teacher_exam_inplace(q: dict) -> bool:
    """Ensures any BPSC Teacher / Headmaster / Shikshak question is cleanly grouped under BPSC TRE."""
    src = q.get("source") if isinstance(q.get("source"), dict) else {}
    raw_exam = str(src.get("exam") or (q.get("exams") or [""])[0] or "").strip()
    low = raw_exam.lower()
    teacher_keys = (
        "teacher", "headmaster", "head master", "head teacher",
        "shikshak", "adhyapak", "शिक्षक", "अध्यापक", "प्रधानाध्यापक",
    )
    if not any(k in low for k in teacher_keys) or low.startswith("bpsc tre"):
        return False

    date_ctx = f"{low} {str(src.get('date') or '').lower()} {str(q.get('year') or '').lower()}"
    if "2024" in date_ctx or "tre-3" in low or "tre 3" in low:
        new_exam = "BPSC TRE 3.0"
    elif ".12.2023" in date_ctx or "dec 2023" in date_ctx or "tre-2" in low or "tre 2" in low:
        new_exam = "BPSC TRE 2.0"
    elif ".08.2023" in date_ctx or "aug 2023" in date_ctx or "tre-1" in low or "tre 1" in low:
        new_exam = "BPSC TRE 1.0"
    else:
        new_exam = "BPSC TRE"

    if isinstance(q.get("source"), dict):
        q["source"]["exam"] = new_exam
    q["exams"] = [new_exam]
    return True


def _plain_q(q: dict) -> str:
    qv = q.get("q")
    raw = (qv.get("en") or qv.get("hi") or "") if isinstance(qv, dict) else str(qv or "")
    txt = re.sub(r"<[^>]+>", " ", str(raw))
    return re.sub(r"\s+", " ", txt).strip()[:260]


def _plain_ans(q: dict) -> str:
    opts = q.get("options")
    c_idx = q.get("correct", -1)
    if not isinstance(c_idx, int) or c_idx < 0:
        return ""
    arr = opts if isinstance(opts, list) else ((opts.get("en") or opts.get("hi") or []) if isinstance(opts, dict) else [])
    if c_idx >= len(arr):
        return ""
    txt = re.sub(r"<[^>]+>", " ", str(arr[c_idx] or ""))
    return re.sub(r"\s+", " ", txt).strip()[:100]


def build_prompt(batch_payload: list, syllabus: dict, scoped_subject: str = "") -> str:
    syl_block = {scoped_subject: syllabus[scoped_subject]} if (scoped_subject and scoped_subject in syllabus) else syllabus
    return f"""You are the Master Syllabus Classifier for StudyHub Pro (Indian competitive exams: BPSC, BSSC, SSC, RRB, CDS/NDA).
Classify EVERY question below PURELY from its actual question text (`q`) and correct answer (`ans`) into its EXACT canonical `(subject, subSubject, topic)` from the Master Syllabus JSON.

STRICT RULES:
1. Return one object per question with the exact matching `id`.
2. Classify strictly by the actual concept tested in `q` + `ans` (e.g., electromagnet core / soft iron -> Physics -> Electricity & Magnetism).
3. If an item includes `lockedSubject`, its `subject` MUST stay strictly equal to `lockedSubject`!
4. Otherwise choose `subject` strictly from {json.dumps(ALLOWED_SUBJECTS)} based on the question text.
5. `subSubject` MUST be:
   - For `History`: `"Ancient"`, `"Medieval"`, or `"Modern"`
   - For `Geography`: `"Indian"`, `"World"`, or `"Physical & Env"`
   - For `Science`: `"Physics"`, `"Chemistry"`, `"Biology"`, or `"Space & Tech"`
   - For `Polity`, `Economy`, `Current Affairs`, `English Language`, `Hindi Language`: `""`
6. `topic` MUST be copied **EXACTLY VERBATIM** from the Master Syllabus list for that `(subject, subSubject)` — NEVER invent new topic names, NEVER write `General`, and NEVER mix sub-subjects.

MASTER SYLLABUS:
{json.dumps(syl_block, ensure_ascii=False)}

QUESTIONS TO CLASSIFY:
{json.dumps(batch_payload, ensure_ascii=False)}"""


def main():
    run_start = time.time()
    deadline_ts = run_start + MAX_RUN_SECONDS

    migrate_if_needed()
    syllabus = load_syllabus()
    if not syllabus:
        raise RuntimeError("scripts/syllabus.json is missing or empty! Commit scripts/syllabus.json first.")

    master = load_all_questions()

    auto_fixed_local = 0
    teacher_fixed = 0
    drifted_ids = set()
    to_classify = []

    for i, q in enumerate(master):
        qid = str(q.get("id") or "").strip()
        if not qid:
            continue
        if normalize_teacher_exam_inplace(q):
            teacher_fixed += 1

        subj = str(q.get("subject") or "").strip()
        if SUBJECT_FILTER not in ("", "all") and subj.lower() != SUBJECT_FILTER:
            expected_from_id = detect_expected_subject_from_id(qid)
            if expected_from_id.lower() != SUBJECT_FILTER:
                continue

        sub = str(q.get("subSubject") or "").strip()
        top = str(q.get("topic") or "").strip()
        expected_subj = detect_expected_subject_from_id(qid)
        is_drifted = bool(expected_subj and subj.lower() != expected_subj.lower())
        if is_drifted:
            drifted_ids.add(qid)

        if not FORCE_RECHECK_ALL and not is_drifted:
            if is_valid_syllabus_entry(subj, sub, top):
                continue
            canon_sub, canon_top = match_syllabus_topic(subj, sub, top)
            if canon_top and is_valid_syllabus_entry(subj, canon_sub, canon_top):
                q["subSubject"] = canon_sub
                q["topic"] = canon_top
                auto_fixed_local += 1
                continue

        to_classify.append((i, expected_subj))

    if auto_fixed_local > 0 or teacher_fixed > 0:
        save_all_questions(master)

    print(
        f"📊 Master Bank: {len(master)} Qs | Subject Filter: [{SUBJECT_FILTER}] | "
        f"Local Zero-Call Fixed: {auto_fixed_local} | Teacher Tags Fixed: {teacher_fixed} | "
        f"Subject-Drifted Caught: {len(drifted_ids)} | Pending Lite Classification: {len(to_classify)}",
        flush=True,
    )

    if not to_classify:
        print("🎉 All questions already strictly follow scripts/syllabus.json! Re-saved clean manifest.", flush=True)
        save_all_questions(master)
        return

    grouped_batches = {}
    for idx, expected_subj in to_classify[:MAX_QUESTIONS]:
        q = master[idx]
        bucket = expected_subj or str(q.get("subject") or "MIXED").strip()
        if bucket not in syllabus:
            bucket = "MIXED"
        grouped_batches.setdefault(bucket, []).append((idx, expected_subj))

    switcher = LiteModelSwitcher(os.environ.get("GEMINI_API_KEY", ""))
    updated_ai = 0
    skipped_ai = 0
    total_target = min(MAX_QUESTIONS, len(to_classify))
    done_attempts = 0

    try:
        for bucket, items in grouped_batches.items():
            scoped_subj = "" if bucket == "MIXED" else bucket
            for start in range(0, len(items), BATCH_SIZE):
                if time.time() >= deadline_ts - 15:
                    print("⏸️ Reached safety time guard. Completed batches saved — run again to auto-resume!", flush=True)
                    raise TimeoutError("TIME_GUARD_REACHED")

                sl = items[start : start + BATCH_SIZE]
                payload = []
                for idx, expected_subj in sl:
                    q = master[idx]
                    # Intentionally DO NOT pass oldTopic/oldSubSubject so garbage legacy tags
                    # (like "Chemistry (Sound)" on an Electromagnet Q) NEVER bias classification!
                    row = {
                        "id": q.get("id"),
                        "q": _plain_q(q),
                    }
                    ans_txt = _plain_ans(q)
                    if ans_txt:
                        row["ans"] = ans_txt
                    if expected_subj:
                        row["lockedSubject"] = expected_subj
                    payload.append(row)

                print(
                    f"🧹 [{bucket}] Classifying {done_attempts + 1}..{done_attempts + len(sl)}/{total_target} "
                    f"({len(sl)} Qs) via [{switcher.active_model}]...",
                    flush=True,
                )
                prompt = build_prompt(payload, syllabus, scoped_subject=scoped_subj)
                results, used_model = switcher.classify_batch(prompt, deadline_ts)
                res_map = {str(r.get("id")): r for r in results if isinstance(r, dict) and r.get("id")}

                batch_ok = 0
                for idx, expected_subj in sl:
                    q = master[idx]
                    qid = str(q.get("id"))
                    res = res_map.get(qid)
                    if not res:
                        skipped_ai += 1
                        continue

                    new_subj = expected_subj or str(res.get("subject") or q.get("subject") or "").strip()
                    new_sub = str(res.get("subSubject") or "").strip() if new_subj in ("History", "Geography", "Science") else ""
                    new_top = str(res.get("topic") or "").strip()

                    canon_sub, canon_top = match_syllabus_topic(new_subj, new_sub, new_top)
                    if not canon_top or not is_valid_syllabus_entry(new_subj, canon_sub, canon_top):
                        skipped_ai += 1
                        continue

                    q["subject"] = new_subj
                    if new_subj in ("History", "Geography", "Science"):
                        q["subSubject"] = canon_sub or infer_sub_subject({**q, "subject": new_subj, "topic": canon_top})
                    else:
                        q["subSubject"] = ""
                    q["topic"] = canon_top
                    batch_ok += 1
                    updated_ai += 1

                if batch_ok > 0:
                    save_all_questions(master)
                    print(f"   ↳ Normalized {batch_ok}/{len(sl)} Qs via [{used_model}] & saved sharded data/!", flush=True)

                done_attempts += len(sl)
                time.sleep(SLEEP_SEC)

    except TimeoutError as te:
        print(f"⏸️ Stopped cleanly ({te}). All completed batches are safely saved!", flush=True)
    finally:
        save_all_questions(master)
        rem = max(0, len(to_classify) - updated_ai)
        print(
            f"\n✅ Normalizer Summary: Local Fixed: {auto_fixed_local} | Teacher Tags Fixed: {teacher_fixed} | "
            f"AI Normalized: {updated_ai} | Skipped: {skipped_ai} | Remaining: {rem} | "
            f"Elapsed: {int(time.time() - run_start)}s",
            flush=True,
        )


if __name__ == "__main__":
    main()
