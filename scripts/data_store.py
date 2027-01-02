import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SCRIPTS_DIR = Path(__file__).resolve().parent
SYLLABUS_FILE = SCRIPTS_DIR / "syllabus.json"
LEGACY_QUESTIONS_FILE = DATA_DIR / "questions.js"
MANIFEST_FILE = DATA_DIR / "manifest.js"

MAX_QS_PER_SHARD = 350   # Keeps every data/*.js file lightweight (<~1.8 MB) for mobile GitHub & browser

SUBJECT_SLUGS = {
    "history": "history",
    "polity": "polity",
    "science": "science",
    "geography": "geography",
    "economy": "economy",
    "current affairs": "current_affairs",
    "english language": "english_language",
    "hindi language": "hindi_language",
}

_SYLLABUS_CACHE = None


def _clean_slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").strip().lower()).strip("_") or "general"


def load_syllabus() -> dict:
    """Loads master chronological syllabus from scripts/syllabus.json (cached in memory)."""
    global _SYLLABUS_CACHE
    if _SYLLABUS_CACHE is not None:
        return _SYLLABUS_CACHE
    if not SYLLABUS_FILE.exists():
        _SYLLABUS_CACHE = {}
        return _SYLLABUS_CACHE
    try:
        data = json.loads(SYLLABUS_FILE.read_text(encoding="utf-8"))
        _SYLLABUS_CACHE = data if isinstance(data, dict) else {}
    except Exception:
        _SYLLABUS_CACHE = {}
    return _SYLLABUS_CACHE


def get_allowed_topics(subject: str, sub_subject: str = "") -> list[str]:
    """Returns exact ordered list of master syllabus topics for a given (subject, subSubject)."""
    syl = load_syllabus()
    subj_clean = str(subject or "").strip()
    sub_clean = str(sub_subject or "").strip()

    entry = None
    for k, v in syl.items():
        if k.lower() == subj_clean.lower():
            entry = v
            break
    if entry is None:
        return []
    if isinstance(entry, list):
        return list(entry)
    if isinstance(entry, dict):
        if sub_clean:
            for sk, sv in entry.items():
                if sk.lower() == sub_clean.lower():
                    return list(sv) if isinstance(sv, list) else []
        out = []
        for sv in entry.values():
            if isinstance(sv, list):
                out.extend(sv)
        return out
    return []


def find_sub_subject_by_topic(subject: str, topic: str) -> str:
    """If `topic` matches an exact master syllabus chapter under a subSubject, returns that subSubject."""
    syl = load_syllabus()
    subj_clean = str(subject or "").strip().lower()
    top_clean = str(topic or "").strip().lower()
    if not subj_clean or not top_clean:
        return ""
    for k, v in syl.items():
        if k.lower() == subj_clean and isinstance(v, dict):
            for sub_name, topics in v.items():
                if isinstance(topics, list) and any(t.lower() == top_clean for t in topics):
                    return sub_name
    return ""


def is_valid_syllabus_entry(subject: str, sub_subject: str, topic: str) -> bool:
    """Returns True ONLY if (subject, subSubject, topic) exactly matches scripts/syllabus.json."""
    syl = load_syllabus()
    if not syl:
        return True
    subj_clean = str(subject or "").strip()
    sub_clean = str(sub_subject or "").strip()
    top_clean = str(topic or "").strip()

    for k, v in syl.items():
        if k.lower() != subj_clean.lower():
            continue
        if isinstance(v, list):
            return (not sub_clean) and any(t.lower() == top_clean.lower() for t in v)
        if isinstance(v, dict):
            for sk, sv in v.items():
                if sk.lower() == sub_clean.lower() and isinstance(sv, list):
                    return any(t.lower() == top_clean.lower() for t in sv)
            return False
    return False


def match_syllabus_topic(subject: str, sub_subject: str, raw_topic: str) -> tuple[str, str]:
    """
    Normalizes `raw_topic` against scripts/syllabus.json (case/punctuation-insensitive exact match).
    Returns (canonical_sub_subject, canonical_topic) if matched, else (sub_subject, "").
    """
    syl = load_syllabus()
    if not syl:
        return sub_subject, str(raw_topic or "").strip()

    norm = lambda s: re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", str(s or "").lower()).strip()
    raw_norm = norm(raw_topic)
    if not raw_norm:
        return sub_subject, ""

    subj_clean = str(subject or "").strip().lower()
    sub_clean = str(sub_subject or "").strip().lower()

    for k, v in syl.items():
        if k.lower() != subj_clean:
            continue
        if isinstance(v, list):
            for t in v:
                if norm(t) == raw_norm:
                    return "", t
            return "", ""
        if isinstance(v, dict):
            for sk, sv in v.items():
                if sk.lower() == sub_clean and isinstance(sv, list):
                    for t in sv:
                        if norm(t) == raw_norm:
                            return sk, t
            for sk, sv in v.items():
                if isinstance(sv, list):
                    for t in sv:
                        if norm(t) == raw_norm:
                            return sk, t
    return sub_subject, ""


def infer_sub_subject(q: dict) -> str:
    """Returns normalized subSubject bucket for large subjects (Science, History, Geography)."""
    subj = str(q.get("subject") or "").strip().lower()
    raw_sub = str(q.get("subSubject") or "").strip()
    raw_low = raw_sub.lower()
    topic_raw = str(q.get("topic") or "").strip()

    if subj in ("science", "history", "geography") and topic_raw:
        by_topic = find_sub_subject_by_topic(subj, topic_raw)
        if by_topic:
            return by_topic

    q_obj = q.get("q")
    q_en = (q_obj.get("en", "") if isinstance(q_obj, dict) else str(q_obj or "")).lower()
    q_hi = (q_obj.get("hi", "") if isinstance(q_obj, dict) else "").lower()
    topic = topic_raw.lower()
    ctx = f"{raw_low} {topic} {q_en} {q_hi}"

    if subj == "science":
        if any(k in raw_low for k in ("phys", "भौतिक")):
            return "Physics"
        if any(k in raw_low for k in ("chem", "रसायन")):
            return "Chemistry"
        if any(k in raw_low for k in ("bio", "botan", "zool", "जीव")):
            return "Biology"
        if any(k in raw_low for k in ("space", "tech", "comp", "isro", "प्रौद्योग")):
            return "Space & Tech"
        if any(k in ctx for k in ("newton", "optics", "light", "sound", "wave", "current", "voltage", "ohm", "lens", "mirror", "gravity", "force", "energy", "thermodynamic", "electricity", "magnet", "प्रकाश", "ध्वनि", "विद्युत", "गुरुत्वाकर्षण", "लेंस", "दर्पण")):
            return "Physics"
        if any(k in ctx for k in ("acid", "base", "ph ", "polymer", "alloy", "isotope", "atom", "periodic", "chemical", "carbon", "metal", "non-metal", "salt", "catalyst", "अम्ल", "क्षार", "मिश्रधातु", "परमाणु", "रासायनिक")):
            return "Chemistry"
        if any(k in ctx for k in ("cell", "dna", "rna", "vitamin", "disease", "plant", "animal", "blood", "heart", "brain", "hormone", "enzyme", "tissue", "photosynthesis", "lichen", "bacteria", "virus", "कोशिका", "विटामिन", "रोग", "रक्त", "पौध", "हार्मोन")):
            return "Biology"
        if any(k in ctx for k in ("isro", "satellite", "missile", "drdo", "nuclear reactor", "computer", "laser", "उपग्रह", "मिसाइल")):
            return "Space & Tech"
        return "General"

    if subj == "history":
        if any(k in raw_low for k in ("anc", "प्राचीन")):
            return "Ancient"
        if any(k in raw_low for k in ("med", "मध्य")):
            return "Medieval"
        if any(k in raw_low for k in ("mod", "आधुनिक", "national", "freedom")):
            return "Modern"
        if any(k in ctx for k in ("indus", "harappa", "vedic", "buddh", "jain", "maurya", "ashoka", "gupta", "sangam", "chola", "pallava", "chalukya", "harsha", "magadha", "mahajanapada", "paleolithic", "neolithic", "सिंधु", "हड़प्पा", "वैदिक", "बौद्ध", "जैन", "मौर्य", "अशोक", "गुप्त", "मगध", "संगम")):
            return "Ancient"
        if any(k in ctx for k in ("sultanate", "delhi sultan", "mughal", "akbar", "babur", "aurangzeb", "shah jahan", "jahangir", "humayun", "sher shah", "vijayanagara", "bahmani", "maratha", "shivaji", "bhakti", "sufi", "khilji", "tughlaq", "lodi", "slave dynasty", "सल्तनत", "मुगल", "अकबर", "बाबर", "औरंगजेब", "शेरशाह", "विजयनगर", "मराठा", "शिवाजी", "भक्ति", "सूफी", "खिलजी", "तुगलक")):
            return "Medieval"
        if any(k in ctx for k in ("1857", "congress", "gandhi", "nehru", "subhas", "bhagat", "british", "east india", "viceroy", "governor general", "curzon", "dalhousie", "bentinck", "cornwallis", "plassey", "buxar", "quit india", "non-cooperation", "civil disobedience", "swadeshi", "champaran", "simon", "cabinet mission", "cripps", "mountbatten", "revolutionar", "गांधी", "कांग्रेस", "अंग्रेज", "वायसराय", "गवर्नर", "प्लासी", "बक्सर", "चंपारण", "स्वदेशी", "असहयोग", "भारत छोड़ो", "1857")):
            return "Modern"
        return "General"

    if subj == "geography":
        if any(k in raw_low for k in ("ind", "भारत", "bihar", "बिहार")):
            return "Indian"
        if any(k in raw_low for k in ("world", "विश्व")):
            return "World"
        if any(k in raw_low for k in ("phys", "env", "eco", "भौतिक", "पर्यावरण")):
            return "Physical & Env"
        if any(k in ctx for k in ("india", "bihar", "ganga", "brahmaputra", "himalaya", "deccan", "western ghats", "monsoon", "kosi", "son river", "godavari", "narmada", "kaveri", "krishna", "state", "national park", "भारत", "बिहार", "गंगा", "हिमालय", "दक्कन", "मानसून")):
            return "Indian"
        if any(k in ctx for k in ("continent", "strait", "andes", "amazon", "nile", "sahara", "alps", "pacific", "atlantic", "europe", "africa", "america", "australia", "country", "capital", "महाद्वीप", "जलसंधि", "नील", "अमेज़न", "सहारा")):
            return "World"
        if any(k in ctx for k in ("atmosphere", "volcano", "earthquake", "plate tectonic", "biodiversity", "ecosystem", "ozone", "greenhouse", "climate", "rock", "soil", "latitude", "longitude", "solar system", "planet", "वायुमंडल", "ज्वालामुखी", "भूकंप", "ओजोन", "पर्यावरण", "सौरमंडल")):
            return "Physical & Env"
        return "General"

    return ""


def get_base_shard_key(q: dict) -> str:
    subj_low = str(q.get("subject") or "General").strip().lower()
    base = SUBJECT_SLUGS.get(subj_low, _clean_slug(subj_low))

    if subj_low in ("science", "history", "geography"):
        sub = infer_sub_subject(q)
        if sub:
            q["subSubject"] = sub
        sub_slug = _clean_slug(sub or "general")
        if sub_slug == "space_tech":
            sub_slug = "tech"
        elif sub_slug == "physical_env":
            sub_slug = "physical"
        return f"{base}_{sub_slug}"

    if "subSubject" in q and q["subSubject"]:
        q["subSubject"] = ""
    return base


def _parse_js_assignment(path: Path) -> list:
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    m = re.search(r"=\s*(\[[\s\S]*\])\s*;?\s*$", raw)
    if not m:
        return []
    data = json.loads(m.group(1))
    return data if isinstance(data, list) else []


def _parse_manifest(path: Path) -> dict | None:
    if not path.exists():
        return None
    raw = path.read_text(encoding="utf-8").strip()
    m = re.search(r"window\.DATA_MANIFEST\s*=\s*(\{[\s\S]*\})\s*;?\s*$", raw)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def _get_primary_exam(q: dict) -> str:
    src = q.get("source")
    if isinstance(src, dict) and src.get("exam"):
        return str(src["exam"]).strip()
    exams = q.get("exams")
    if isinstance(exams, list) and exams:
        return str(exams[0]).strip()
    return str(q.get("subject") or "PYQ").strip()


def load_all_questions() -> list:
    """
    Loads all questions cleanly from sharded data/*.js files (via data/manifest.js).
    Automatically falls back to legacy data/questions.js if sharding hasn't run yet.
    """
    manifest = _parse_manifest(MANIFEST_FILE)
    questions = []
    seen_ids = set()

    if manifest and isinstance(manifest.get("shards"), list):
        for sh in manifest["shards"]:
            fname = sh.get("file") if isinstance(sh, dict) else str(sh)
            if not fname:
                continue
            fpath = DATA_DIR / fname
            if not fpath.exists():
                continue
            for q in _parse_js_assignment(fpath):
                qid = str(q.get("id") or "")
                if qid and qid in seen_ids:
                    continue
                if qid:
                    seen_ids.add(qid)
                questions.append(q)

    if LEGACY_QUESTIONS_FILE.exists():
        for q in _parse_js_assignment(LEGACY_QUESTIONS_FILE):
            qid = str(q.get("id") or "")
            if qid and qid in seen_ids:
                continue
            if qid:
                seen_ids.add(qid)
            questions.append(q)

    return questions


def save_all_questions(questions: list, remove_legacy_monolith: bool = True) -> dict:
    """
    Splits all questions into clean Subject / Sub-Subject shard files under data/,
    generates compact data/manifest.js (including chronological master syllabus order)
    for instant on-demand loading, and cleans up stale shard files + legacy data/questions.js.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    grouped: dict[str, list] = {}
    for q in questions:
        key = get_base_shard_key(q)
        grouped.setdefault(key, []).append(q)

    shard_map: dict[str, list] = {}
    for base_key in sorted(grouped.keys()):
        items = grouped[base_key]
        if len(items) <= MAX_QS_PER_SHARD:
            shard_map[f"{base_key}.js"] = items
        else:
            for part_idx, start in enumerate(range(0, len(items), MAX_QS_PER_SHARD), start=1):
                shard_map[f"{base_key}_{part_idx}.js"] = items[start : start + MAX_QS_PER_SHARD]

    written_files = set()
    shard_summaries = []
    for fname, items in shard_map.items():
        fpath = DATA_DIR / fname
        payload = json.dumps(items, ensure_ascii=False, indent=2)
        js_out = (
            "window.STUDYHUB_SHARDS = window.STUDYHUB_SHARDS || {};\n"
            f"window.STUDYHUB_SHARDS[{json.dumps(fname)}] = {payload};\n"
        )
        fpath.write_text(js_out, encoding="utf-8")
        written_files.add(fname)

        subjects_in_shard = sorted({str(q.get("subject") or "") for q in items if q.get("subject")})
        sub_subjects_in_shard = sorted({str(q.get("subSubject") or "") for q in items if q.get("subSubject")})
        shard_summaries.append({
            "file": fname,
            "count": len(items),
            "subjects": subjects_in_shard,
            "subSubjects": sub_subjects_in_shard,
        })

    tables = {
        "subjects": [],
        "subSubjects": [],
        "topics": [],
        "exams": [],
        "stages": [],
        "years": [],
        "shifts": [],
        "difficulties": [],
        "shards": [],
    }
    lookups = {k: {} for k in tables}

    def _intern(table_name: str, val: str) -> int:
        v = str(val or "").strip()
        lk = lookups[table_name]
        if v not in lk:
            lk[v] = len(tables[table_name])
            tables[table_name].append(v)
        return lk[v]

    rows = []
    for fname, items in shard_map.items():
        sh_idx = _intern("shards", fname)
        for q in items:
            src = q.get("source") if isinstance(q.get("source"), dict) else {}
            rows.append([
                str(q.get("id") or ""),
                _intern("subjects", q.get("subject", "")),
                _intern("subSubjects", q.get("subSubject", "")),
                _intern("topics", str(q.get("topic") or "General").strip() or "General"),
                _intern("exams", _get_primary_exam(q)),
                _intern("stages", src.get("stage") or q.get("stage") or ""),
                _intern("years", str(q.get("year") or src.get("date") or "")),
                _intern("shifts", src.get("shift") or q.get("shift") or ""),
                _intern("difficulties", q.get("difficulty") or "Moderate"),
                sh_idx,
            ])

    manifest = {
        "version": int(time.time()),
        "totalCount": len(questions),
        "syllabus": load_syllabus(),
        "shards": shard_summaries,
        "tables": tables,
        "rows": rows,
    }
    manifest_js = f"window.DATA_MANIFEST = {json.dumps(manifest, ensure_ascii=False, separators=(',', ':'))};\n"
    MANIFEST_FILE.write_text(manifest_js, encoding="utf-8")
    written_files.add(MANIFEST_FILE.name)

    for existing in DATA_DIR.glob("*.js"):
        if existing.name == LEGACY_QUESTIONS_FILE.name:
            if remove_legacy_monolith and len(questions) > 0:
                existing.unlink()
        elif existing.name not in written_files:
            existing.unlink()

    return manifest


def migrate_if_needed() -> bool:
    """One-time auto-split: if legacy data/questions.js exists, split into sharded data/*.js + manifest.js."""
    if not LEGACY_QUESTIONS_FILE.exists():
        return False
    qs = load_all_questions()
    if not qs:
        return False
    manifest = save_all_questions(qs, remove_legacy_monolith=True)
    summary = ", ".join(f"{s['file']} ({s['count']})" for s in manifest["shards"])
    print(f"📦 Auto-migrated legacy questions.js ({len(qs)} Qs) into {len(manifest['shards'])} shard files: {summary}", flush=True)
    return True


if __name__ == "__main__":
    qs = load_all_questions()
    manifest = save_all_questions(qs, remove_legacy_monolith=True)
    print(f"✅ Sharded {len(qs)} questions into {len(manifest['shards'])} files + data/manifest.js:")
    for s in manifest["shards"]:
        print(f"   - data/{s['file']}: {s['count']} Qs")
