from pathlib import Path

import pytest

pytest.importorskip("nltk")  # uv sync --extra stems

from german_job_market.skills import extract_skill_ids, load_taxonomy  # noqa: E402
from german_job_market.stems import StemMatcher  # noqa: E402

TAXONOMY = load_taxonomy(Path(__file__).resolve().parents[1] / "configs/skill_taxonomy.toml")


@pytest.fixture(scope="module")
def matcher() -> StemMatcher:
    return StemMatcher(TAXONOMY)


def found(matcher: StemMatcher, text: str) -> set[str]:
    return next(matcher.extract_many([text]))


def test_inflected_forms_match_through_their_stem(matcher):
    text = "Sie haben ausgezeichnete Kommunikationsfähigkeiten."
    assert "communication" not in extract_skill_ids(text, TAXONOMY)  # the exact pass misses it
    assert "communication" in found(matcher, text)


def test_english_aliases_are_stemmed_too_unlike_the_lemma_pass(matcher):
    # The known cost of a plain stemmer: "agile" and "agiles" share the stem "agil".
    assert "agile" in found(matcher, "Wir sind ein agiles Familienunternehmen.")


def test_case_sensitive_aliases_stay_exact_only(matcher):
    assert "rest_api" not in found(matcher, "Den Rest erledigt das Team.")


def test_exclusion_phrases_still_apply(matcher):
    assert "communication" not in found(matcher, "Erfahrung mit communication protocols")


def test_merge_keeps_taxonomy_order_and_never_drops_exact_matches(matcher):
    merged = matcher.merge(["python"], {"communication"})
    order = [skill.id for skill in TAXONOMY.skills]
    assert set(merged) == {"python", "communication"}
    assert merged == sorted(merged, key=order.index)
