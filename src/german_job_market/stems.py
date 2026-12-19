"""Optional second matching pass on German word stems (NLTK Snowball stemmer).

A cheaper baseline for the spaCy lemma pass. The ad and the aliases are both cut to
their stems, so "Kommunikationsfähigkeiten" and the alias "Kommunikationsfähigkeit"
meet at the stem "kommunikationsfah". Unlike the lemma pass, every alias is stemmed,
English ones included, so this pass has no way to keep "agile" from matching
"agiles Unternehmen"; the benchmark shows what that costs. Results are added to the
exact pass, never removed. Case-sensitive aliases (such as `REST`) stay exact-only,
and the exclusion phrases apply here too.

Needs:  uv sync --extra stems
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import replace
from functools import lru_cache

from german_job_market.skills import (
    _EXCLUDED,
    _TOKEN_RE,
    SkillTaxonomy,
    _insert_alias,
    _TrieNode,
    extract_skill_ids,
)


class StemMatcher:
    name = "nltk_stems"

    def __init__(self, taxonomy: SkillTaxonomy) -> None:
        from nltk.stem.snowball import GermanStemmer

        # Ads repeat the same words, so caching the stems makes the pass much faster.
        self._stem = lru_cache(maxsize=500_000)(GermanStemmer().stem)
        trie = _TrieNode()
        for phrase in taxonomy.exclusions:
            _insert_alias(trie, self._stem_text(phrase), _EXCLUDED, False)
        for skill in taxonomy.skills:
            for alias in skill.aliases:
                if alias not in skill.case_sensitive_aliases:
                    _insert_alias(trie, self._stem_text(alias), skill.id, False)
        self.order = [skill.id for skill in taxonomy.skills]
        self.taxonomy = replace(taxonomy, casefold_trie=trie, strict_trie=_TrieNode())

    def _stem_text(self, text: str) -> str:
        # The stemmer lowercases words and leaves punctuation such as "#" or "+" as is.
        return " ".join(self._stem(token) for token in _TOKEN_RE.findall(text))

    def extract_many(self, texts: Iterable[str]) -> Iterator[set[str]]:
        """Skill IDs found in the stems of each text, in input order."""
        for text in texts:
            yield set(extract_skill_ids(self._stem_text(text), self.taxonomy))

    def merge(self, exact: list[str], from_stems: set[str]) -> list[str]:
        """Union of both passes, in taxonomy order."""
        found = set(exact) | from_stems
        return [skill_id for skill_id in self.order if skill_id in found]
