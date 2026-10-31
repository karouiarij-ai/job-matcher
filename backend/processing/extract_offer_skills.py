"""Extract required and nice-to-have skills from cleaned job offers with a local LLM.

Input : data/offers/offers_clean.jsonl   (from clean_offers.py)
Output: data/offers/offer_skills.jsonl   (one record per offer and model)

The LLM runs locally through Ollama. Its output is constrained by a JSON schema
(Ollama structured outputs), so the answer is always valid JSON with the expected
keys. Results are appended one offer at a time: the script can be stopped and
restarted, and offers already processed by the same model are skipped.

Usage:
    python backend/processing/extract_offer_skills.py --limit 20   # timing test
    python backend/processing/extract_offer_skills.py              # full run
    python backend/processing/extract_offer_skills.py --model qwen2.5:7b --limit 20
"""
from __future__ import annotations

import re
import argparse
import json
import os
import logging
import random
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OFFERS_DIR = ROOT / "data" / "offers"
INPUT = OFFERS_DIR / "offers_clean.jsonl"
OUTPUT = OFFERS_DIR / "offer_skills.jsonl"

# Ollama runs on the host; in Docker Compose OLLAMA_URL points at host.docker.internal.
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
DEFAULT_MODEL = "qwen2.5:3b"
MAX_CHARS = 3000   # about 750 tokens: bounds prompt-reading time on a CPU
MAX_SKILLS = 15

SCHEMA = {
    "type": "object",
    "properties": {
        "required_skills": {"type": "array", "items": {"type": "string"}},
        "nice_to_have_skills": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["required_skills", "nice_to_have_skills"],
}

MAX_SKILLS = 15

SYSTEM_PROMPT = """You extract skills from job offers (French, English or other languages).

A skill is something a person KNOWS or CAN USE: software, tools, equipment, technologies, programming languages, techniques, standards, methods, certifications, or a specific professional know-how (for example "Excel", "SAP", "chaudières industrielles", "HACCP", "recouvrement de créances").

Return JSON with two lists:
- required_skills: skills the offer requires.
- nice_to_have_skills: skills described as a plus, appreciated or optional.

NEVER include: job duties or action nouns ("suivi", "pilotage", "amélioration"), personality traits or soft skills ("rigueur", "communication", "autonomie"), diplomas ("Bac+3", "licence"), years of experience, spoken languages, job titles, company or programme names, salary, benefits, working conditions.
Copy each skill as written in the offer, 1 to 4 words. If the offer names no skill, return empty lists."""

def build_messages(title: str, description: str) -> tuple[list[dict], bool]:
    """Return the chat messages and whether the description was truncated."""
    truncated = len(description) > MAX_CHARS
    user = f"Title: {title}\n\nOffer:\n{description[:MAX_CHARS]}"
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user}]
    return messages, truncated

# Rule-based filter applied after the LLM: a 3B model does not respect every
# "never include" rule of the prompt. The raw LLM output is stored too, so these
# rules can be improved without running the model again.
DEGREE = re.compile(r"^(bac\b|bac\s*\+|licence\b|master\b|bts\b|btp\b|doctorat\b|dipl[oô]me\b|ing[eé]nieur en\b)", re.I)
TRAIT = re.compile(r"^(sens|esprit|capacit[eé]|go[uû]t)\b", re.I)
LEADING_ARTICLE = re.compile(r"^(?:(?:le|la|les|un|une)\s+|l['’])", re.I)

# words left over once "Expérience " / "Formation " is stripped: they carry no skill
VAGUE = {"similaire", "similaires", "préalable", "professionnelle", "significative",
         "confirmée", "pertinente", "requise", "souhaitée", "minimum", "exigée",
         "solide", "avérée"}

# programmes and workplaces that are not skills
NOT_SKILLS = {"régime civp", "civp", "karama", "centre d'appel", "centres d'appel",
              "call center"}

# "Connaissances en comptabilité" -> "comptabilité", "Expérience en vente" -> "vente"
FILLER = re.compile(
    r"^((bonnes?|solides?|excellentes?)\s+)?"
    r"(connaissances?|ma[iî]trise|notions?|exp[eé]riences?|formation)\s+"
    r"(parfaite\s+|approfondie\s+|pr[eé]alable\s+)?"
    r"(en\s+|de la\s+|de l['’]|des\s+|de\s+|du\s+|d['’]|dans les\s+|dans le\s+"
    r"|dans la\s+|dans l['’]|dans\s+|sur\s+)?",
    re.I,
)

SPOKEN_LANGUAGES = {"français", "francais", "french", "anglais", "english", "arabe", "arabic",
                    "allemand", "german", "italien", "italian", "espagnol", "spanish",
                    "portugais", "portuguese"}

GENERIC = {"communication", "rigueur", "organisation", "réactivité", "relationnel", "autonomie",
           "motivation", "dynamisme", "sérieux", "ponctualité", "responsabilité", "leadership",
           "honnêteté", "engagement", "polyvalence", "présentation", "bonne présentation",
           "profil international", "carrière", "transport", "prime de performance",
           "croissance", "région", "clients", "age", "âge", "expérience", "formation",
           "suivi", "pilotage", "amélioration", "gestion", "contrôle", "analyse"}


def is_noise(skill: str) -> bool:
    s = skill.lower()
    if s in GENERIC or s in VAGUE or s in NOT_SKILLS or DEGREE.match(s) or TRAIT.match(s):
        return True
    if "," in s or ";" in s or len(s.split()) > 5:   # an enumeration, not one skill
        return True
    return any(t in SPOKEN_LANGUAGES or t.startswith("langue") for t in re.findall(r"\w+", s))


def normalize_skills(items) -> list[str]:
    """Trim, strip filler prefixes, drop noise, remove case-insensitive duplicates."""
    seen, out = set(), []
    for item in items or []:
        if not isinstance(item, str):
            continue
        skill = " ".join(item.split()).strip(" -•.,;:")
        skill = LEADING_ARTICLE.sub("", FILLER.sub("", skill)).strip()
        if skill and len(skill) <= 60 and not is_noise(skill) and skill.lower() not in seen:
            seen.add(skill.lower())
            out.append(skill)
    return out[:MAX_SKILLS]


def clean_skill_lists(raw_required, raw_nice) -> tuple[list[str], list[str]]:
    """Filter both lists; a skill present in both is kept as required only."""
    required = normalize_skills(raw_required)
    taken = {s.lower() for s in required}
    nice = [s for s in normalize_skills(raw_nice) if s.lower() not in taken]
    return required, nice


# Second attempt after an invalid JSON answer: a repetition penalty breaks the loops
# a 3B model sometimes falls into on long lists.
RETRY_OPTIONS = {"temperature": 0.2, "repeat_penalty": 1.15, "num_predict": 600, "seed": 42}


def call_ollama(model: str, messages: list[dict], extra_options: dict | None = None) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": SCHEMA,
        "keep_alive": "30m",   # keep the model in memory between offers
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 400,
                    **(extra_options or {})},
    }
    resp = requests.post(OLLAMA_URL, json=payload, timeout=600)
    resp.raise_for_status()
    return resp.json()


def parse_or_salvage(content: str) -> tuple[dict, bool]:
    """Parse the model's JSON; if it was cut off, keep the complete skills it contains.

    Returns (parsed, salvaged). Raises ValueError when nothing usable is left.
    """
    try:
        return json.loads(content), False
    except json.JSONDecodeError as exc:
        error = exc
    out: dict[str, list[str]] = {"required_skills": [], "nice_to_have_skills": []}
    current = None
    for match in re.finditer(r'"(?:[^"\\]|\\.)*"', content):
        try:
            text = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        if text in out:
            current = text
        elif current:
            out[current].append(text)
    if not any(out.values()):
        raise error
    return out, True


def extract(offer: dict, model: str) -> dict:
    messages, truncated = build_messages(offer.get("title") or "", offer.get("description") or "")
    t0 = time.perf_counter()
    data = call_ollama(model, messages)
    retried = salvaged = False
    try:
        parsed = json.loads(data["message"]["content"])
    except json.JSONDecodeError:
        retried = True
        data = call_ollama(model, messages, RETRY_OPTIONS)
        content = data["message"]["content"]
        try:
            parsed, salvaged = parse_or_salvage(content)
        except ValueError as exc:
            raise ValueError(f"{exc}; output tail: {content[-150:]!r}") from exc
    seconds = time.perf_counter() - t0
    required, nice = clean_skill_lists(parsed.get("required_skills"),
                                       parsed.get("nice_to_have_skills"))
    return {
        "offer_key": offer["offer_key"],
        "model": model,
        "raw_required": parsed.get("required_skills"),       # unfiltered model output
        "raw_nice_to_have": parsed.get("nice_to_have_skills"),
        "required_skills": required,
        "nice_to_have_skills": nice,
        "truncated": truncated,
        "retried": retried,
        "salvaged": salvaged,
        "prompt_tokens": data.get("prompt_eval_count"),
        "output_tokens": data.get("eval_count"),
        "seconds": round(seconds, 1),
    }


def load_done(path: Path, model: str) -> set[str]:
    """Offer keys already processed successfully by this model."""
    done: set[str] = set()
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    if rec.get("model") == model and not rec.get("error"):
                        done.add(rec["offer_key"])
    return done


def extract_pending(input_path: Path = INPUT, output_path: Path = OUTPUT,
                    model: str = DEFAULT_MODEL, limit: int | None = None,
                    only_keys: set[str] | None = None) -> dict:
    """Extract the skills of the offers not processed yet by `model`; return the counts.

    only_keys: restrict the work to these offer keys (the refresh passes the
    open, non-duplicate offers, so no time is spent on offers already closed).
    Raises requests.ConnectionError when Ollama is not reachable.
    """
    with input_path.open(encoding="utf-8") as f:
        offers = [json.loads(line) for line in f if line.strip()]
    if only_keys is not None:
        # The database decides which offers are open and canonical: a repost
        # of a closed offer is canonical there even if the cleaning output
        # flagged it as a duplicate.
        offers = [o for o in offers if o["offer_key"] in only_keys]
    else:
        offers = [o for o in offers if not o.get("is_duplicate")]
    offers = [o for o in offers if (o.get("description") or "").strip()]
    done = load_done(output_path, model)
    pending = [o for o in offers if o["offer_key"] not in done]
    random.Random(42).shuffle(pending)   # fixed seed: a representative, repeatable sample
    remaining_total = len(pending)
    if limit:
        pending = pending[:limit]
    logging.info("%d offers to process now (%d pending in total, %d already done with %s)",
                 len(pending), remaining_total, len(done), model)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    times: list[float] = []
    failed = 0
    with output_path.open("a", encoding="utf-8") as out:
        for i, offer in enumerate(pending, 1):
            try:
                rec = extract(offer, model)
            except requests.ConnectionError:
                raise
            except Exception as exc:   # timeout, invalid JSON...
                logging.warning("offer %s failed: %s", offer["offer_key"][:8], exc)
                rec = {"offer_key": offer["offer_key"], "model": model, "error": str(exc)}
                failed += 1
            else:
                times.append(rec["seconds"])
                logging.info("%d/%d  %.1fs  %d required, %d optional | %s", i, len(pending),
                             rec["seconds"], len(rec["required_skills"]),
                             len(rec["nice_to_have_skills"]), (offer.get("title") or "")[:50])
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()

    mean = None
    if times:
        warm = times[1:] or times   # the first call includes loading the model
        mean = sum(warm) / len(warm)
        logging.info("mean %.1fs per offer; full run of %d offers: about %.1f hours",
                     mean, remaining_total, mean * remaining_total / 3600)
    return {"pending": remaining_total, "processed": len(times), "failed": failed,
            "mean_seconds": round(mean, 1) if mean is not None else None}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--limit", type=int, default=None, help="process at most N offers")
    parser.add_argument("--input", type=Path, default=INPUT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        extract_pending(args.input, args.output, args.model, args.limit)
    except requests.ConnectionError:
        raise SystemExit(f"Cannot reach Ollama at {OLLAMA_URL}. Is it running?")


if __name__ == "__main__":
    main()