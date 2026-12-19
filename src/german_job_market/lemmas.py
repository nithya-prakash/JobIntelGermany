"""Optional second matching pass on German lemmas (spaCy `de_core_news_sm`).

The lexicon matches exact word forms, so inflected forms of an alias are missed:
"Kommunikationsfähigkeiten" (alias "Kommunikationsfähigkeit") or "teamorientiertes"
(alias "teamorientiert"). This pass lemmatises the ad and matches the lemmas against
the aliases that are already base forms. Its results are added to the exact pass,
never removed. Case-sensitive aliases (such as `REST`) stay exact-only, and the
exclusion phrases apply here too.

Needs:  uv sync --extra lemmas
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import replace

from german_job_market.skills import (
    _EXCLUDED,
    SkillTaxonomy,
    _insert_alias,
    _TrieNode,
    extract_skill_ids,
)

MODEL = "de_core_news_sm"


class LemmaMatcher:
    name = "spacy_lemmas"

    def __init__(self, taxonomy: SkillTaxonomy) -> None:
        import spacy

        # The parser and entity recogniser are not needed for lemmas; dropping them
        # roughly halves the time per ad.
        self.nlp = spacy.load(MODEL, exclude=["parser", "ner"])
        self.nlp.max_length = 2_000_000
        trie = _TrieNode()
        for phrase in taxonomy.exclusions:
            _insert_alias(trie, self._lemma_text(self.nlp(phrase)), _EXCLUDED, False)
        for skill in taxonomy.skills:
            for alias in skill.aliases:
                if alias in skill.case_sensitive_aliases:
                    continue
                doc = self.nlp(alias)
                # Only aliases that are already base forms. The German model turns the
                # English alias "agile" into "agil", which would then match every
                # "agiles Unternehmen"; such aliases stay exact-only.
                if all(token.lemma_.casefold() == token.text.casefold() for token in doc):
                    _insert_alias(trie, self._lemma_text(doc), skill.id, False)
        self.order = [skill.id for skill in taxonomy.skills]
        self.taxonomy = replace(taxonomy, casefold_trie=trie, strict_trie=_TrieNode())

    @staticmethod
    def _lemma_text(doc) -> str:  # type: ignore[no-untyped-def]
        return " ".join(token.lemma_ for token in doc)

    def extract_many(self, texts: Iterable[str]) -> Iterator[set[str]]:
        """Skill IDs found in the lemmas of each text, in input order."""
        for doc in self.nlp.pipe(texts, batch_size=64):
            yield set(extract_skill_ids(self._lemma_text(doc), self.taxonomy))

    def merge(self, exact: list[str], from_lemmas: set[str]) -> list[str]:
        """Union of both passes, in taxonomy order."""
        found = set(exact) | from_lemmas
        return [skill_id for skill_id in self.order if skill_id in found]
