"""
engine.py — name generation + scoring core.

Pure Python, no network, no framework dependency. Import this from main.py.
Same logic as the standalone CLI prototype, refactored to build a scored
CANDIDATE POOL that the API layer can pull from (and expand on demand) while
it checks domains/socials.
"""

from __future__ import annotations

import random
import re
import string
from dataclasses import dataclass, asdict

VOWELS = set("aeiou")
CONSONANTS = set(string.ascii_lowercase) - VOWELS

BASE_ROOTS = [
    "flo", "flor", "flora", "flow", "flux", "vor", "vora", "vex", "vian",
    "biz", "bizo", "boda", "brix", "cora", "cova", "cove", "cog", "core",
    "dex", "dyna", "elo", "era", "ex", "flar", "form", "forma", "gen",
    "grid", "helix", "iva", "juno", "kova", "lex", "lith", "luma", "lumen",
    "lyra", "meta", "mora", "nova", "novae", "nyx", "onda", "op", "oper",
    "opta", "orbi", "orb", "ora", "pax", "plex", "pulse", "quant", "quor",
    "rhea", "riva", "sona", "spire", "stel", "stell", "syn", "sync", "tera",
    "tessa", "tora", "trace", "tron", "vera", "verita", "vert", "vertex",
    "vion", "vira", "vista", "vora", "vox", "wave", "xen", "yara", "zeno",
    "zora", "zyn",
]

PREFIXES = [
    "hy", "in", "co", "re", "up", "ex", "neo", "pro", "meta", "poly",
    "omni", "ultra", "hyper", "micro", "macro", "syn", "uni", "multi",
]

CORPORATE_ENDINGS = [
    "son", "sen", "ian", "ion", "ius", "ix", "iq", "ics", "ica", "era",
    "ora", "antis", "aris", "ex", "tron", "tech", "labs", "logic",
    "works", "forge", "core", "sphere", "verse", "cloud",
]
LATIN_ENDINGS = ["us", "um", "ora", "ius", "ix", "ex", "ax", "antis", "aris"]
GREEK_ENDINGS = ["os", "on", "ion", "ika", "eus", "yx"]
SCANDI_ENDINGS = ["sen", "son", "vik", "strom", "berg", "holm"]
ALL_ENDING_SETS = {
    "corporate": CORPORATE_ENDINGS,
    "latin": LATIN_ENDINGS,
    "greek": GREEK_ENDINGS,
    "scandi": SCANDI_ENDINGS,
}

CONSONANT_SWAPS = {
    "c": "k", "k": "c", "b": "v", "v": "b", "s": "z", "z": "s",
    "ph": "f", "f": "ph", "t": "d", "d": "t",
}
VOWEL_SWAPS = {"a": "o", "o": "a", "e": "i", "i": "e", "o": "u", "u": "o"}

BIG_BRANDS = [
    "google", "facebook", "meta", "amazon", "microsoft", "apple", "netflix",
    "stripe", "figma", "asana", "notion", "slack", "zoom", "salesforce",
    "oracle", "adobe", "twitter", "linkedin", "github", "gitlab", "dropbox",
    "spotify", "uber", "airbnb", "tesla", "nvidia", "intel", "ibm",
    "samsung", "sony", "nike", "adidas", "rippling", "linear", "shopify",
    "atlassian", "canva", "openai", "anthropic", "coinbase", "square",
]

COMMON_DICT_WORDS = {
    "business", "flow", "shop", "biz", "operations", "automation", "office",
    "work", "cloud", "data", "system", "market", "team", "world", "global",
    "smart", "simple", "easy", "fast", "quick", "power", "energy", "money",
    "finance", "health", "food", "travel", "home", "life", "time",
}

TRENDY_LETTERS = set("xvzkq")
GOOD_ENDINGS = tuple(CORPORATE_ENDINGS + LATIN_ENDINGS + GREEK_ENDINGS)
STAR_THRESHOLDS = [(90, 5), (75, 4), (60, 3), (40, 2), (0, 1)]


@dataclass
class Candidate:
    name: str
    rule: str
    pronounce_score: float = 0.0
    brand_score: float = 0.0
    domain_com: str | None = None
    domain_in: str | None = None
    github: str | None = None
    linkedin: str | None = None
    x_handle: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["stars"] = stars(self.brand_score)
        return d


def stars(score: float) -> str:
    for threshold, n in STAR_THRESHOLDS:
        if score >= threshold:
            return "★" * n + "☆" * (5 - n)
    return "☆☆☆☆☆"


# ---- roots -----------------------------------------------------------

def keywords_to_roots(keywords: list[str]) -> list[str]:
    roots = set()
    for kw in keywords:
        kw = re.sub(r"[^a-z]", "", kw.lower())
        if not kw:
            continue
        roots.add(kw)
        stem = re.sub(r"(ing|tion|ness|ment|ize|ise|s)$", "", kw)
        if 2 <= len(stem) <= 6:
            roots.add(stem)
        if len(kw) > 4:
            roots.add(kw[:4])
            roots.add(kw[:3])
    return sorted(r for r in roots if r)


def mutate_root(root: str) -> list[str]:
    variants = {root}
    for c, sub in CONSONANT_SWAPS.items():
        if c in root:
            variants.add(root.replace(c, sub, 1))
    for v, sub in VOWEL_SWAPS.items():
        if v in root:
            variants.add(root.replace(v, sub, 1))
    return list(variants)


def apply_endings(root: str, ending_set: list[str]) -> list[str]:
    return [root + e for e in ending_set]


def blend_roots(r1: str, r2: str) -> str | None:
    front = r1[: max(2, len(r1) - 1)][:4]
    back = r2[-max(2, len(r2) - 1):][-4:]
    blended = front + back
    return blended if 3 <= len(blended) <= 12 else None


def generate_raw_candidates(user_roots: list[str], target_count: int, seed: int | None = None) -> dict[str, str]:
    rng = random.Random(seed)
    all_roots = sorted(set(user_roots) | set(BASE_ROOTS))
    mutated: dict[str, str] = {}
    for r in all_roots:
        for m in mutate_root(r):
            mutated.setdefault(m, r)
    mutated_roots = list(mutated.keys())

    candidates: dict[str, str] = {}

    def add(name: str, rule: str):
        name = name.lower()
        if name not in candidates and 3 <= len(name) <= 16:
            candidates[name] = rule

    for r in mutated_roots:
        for style, endings in ALL_ENDING_SETS.items():
            for n in apply_endings(r, endings):
                add(n, f"root+{style}_ending")
                if len(candidates) >= target_count:
                    return candidates

    for p in PREFIXES:
        for r in mutated_roots:
            add(p + r, "prefix+root")
            add(r + p, "root+prefix")
        if len(candidates) >= target_count:
            return candidates

    attempts, max_attempts = 0, max(0, target_count - len(candidates)) * 20 + 5000
    while len(candidates) < target_count and attempts < max_attempts:
        r1, r2 = rng.choice(mutated_roots), rng.choice(mutated_roots)
        if r1 != r2:
            blended = blend_roots(r1, r2)
            if blended:
                add(blended, "root+root")
        attempts += 1

    return candidates


# ---- filters -----------------------------------------------------------

def pronounceability_score(name: str) -> float:
    n = name.lower()
    if not n:
        return 0.0
    vowel_count = sum(1 for c in n if c in VOWELS)
    if vowel_count == 0:
        return 0.0

    longest_run, run = 0, 0
    for c in n:
        if c.isalpha() and c not in VOWELS:
            run += 1
            longest_run = max(longest_run, run)
        else:
            run = 0
    if longest_run >= 4:
        return 0.0

    if re.search(r"(.)\1\1", n):
        return 5.0

    vowel_ratio = vowel_count / len(n)
    ratio_score = max(0.0, 1 - abs(vowel_ratio - 0.42) / 0.42)
    length_score = 1.0 if 4 <= len(n) <= 9 else (0.6 if len(n) <= 12 else 0.3)
    cluster_penalty = 1.0 - (0.2 * longest_run)

    score = 100 * max(0.0, (0.5 * ratio_score + 0.3 * length_score + 0.2 * cluster_penalty))
    return round(min(score, 100.0), 1)


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
        prev = curr
    return prev[-1]


def similarity_flag(name: str, brands: list[str], max_distance: int = 2) -> str | None:
    n = name.lower()
    for b in brands:
        if abs(len(n) - len(b)) > max_distance:
            continue
        if levenshtein(n, b) <= max_distance:
            return f"close to: {b}"
    return None


def brand_score(name: str, pronounce: float) -> float:
    n = name.lower()
    length = len(n)
    length_score = 100 if 5 <= length <= 8 else (80 if length in (4, 9) else 55)
    memorable_score = 100 - min(100, abs(length - 6) * 8)
    modern_score = min(100, 50 + 15 * sum(1 for c in n if c in TRENDY_LETTERS))
    ending_score = 90 if n.endswith(GOOD_ENDINGS) else 60
    spelling_score = 100 if not re.search(r"[^a-z]", n) else 40
    voice_score = pronounce

    weights = {
        "pronounce": (pronounce, 0.25),
        "length": (length_score, 0.15),
        "memorable": (memorable_score, 0.15),
        "modern": (modern_score, 0.10),
        "ending": (ending_score, 0.15),
        "spelling": (spelling_score, 0.10),
        "voice": (voice_score, 0.10),
    }
    total = sum(val * w for val, w in weights.values())
    return round(total, 1)


# ---- pool builder --------------------------------------------------------

class CandidatePool:
    """
    Builds a scored, sorted, deduped pool of candidates from keywords and
    lets the API layer pull from it, expanding (generating more) on demand
    when too many get rejected by domain checks.
    """

    def __init__(self, keywords: list[str], seed: int | None = None):
        self.keywords = keywords
        self.seed = seed
        self.user_roots = keywords_to_roots(keywords)
        self._seen: set[str] = set()
        self._pool: list[Candidate] = []
        self._cursor = 0
        self._target = 0

    def _build_more(self, target_count: int):
        raw = generate_raw_candidates(self.user_roots, target_count, seed=self.seed)
        fresh: list[Candidate] = []
        for name, rule in raw.items():
            if name in self._seen:
                continue
            self._seen.add(name)
            p = pronounceability_score(name)
            if p <= 0:
                continue
            if name in COMMON_DICT_WORDS:
                continue
            if similarity_flag(name, BIG_BRANDS):
                continue
            c = Candidate(name=name, rule=rule, pronounce_score=p)
            c.brand_score = brand_score(name, p)
            fresh.append(c)
        fresh.sort(key=lambda c: c.brand_score, reverse=True)
        self._pool.extend(fresh)
        self._pool.sort(key=lambda c: c.brand_score, reverse=True)
        self._target = target_count

    def next_batch(self, n: int) -> list[Candidate]:
        """Return the next `n` unconsumed candidates, generating more if needed."""
        while len(self._pool) - self._cursor < n:
            grow_to = max(self._target * 2, self._target + 5000, 5000)
            if grow_to > 500_000:
                break  # safety ceiling
            self._build_more(grow_to)
        batch = self._pool[self._cursor: self._cursor + n]
        self._cursor += len(batch)
        return batch

    def exhausted(self) -> bool:
        return self._target >= 500_000 and self._cursor >= len(self._pool)
