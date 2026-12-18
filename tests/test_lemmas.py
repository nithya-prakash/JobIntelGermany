from pathlib import Path

import pytest

pytest.importorskip("spacy")
pytest.importorskip("de_core_news_sm")  # uv sync --extra lemmas

from german_job_market.lemmas import LemmaMatcher  # noqa: E402
from german_job_market.skills import extract_skill_ids, load_taxonomy  # noqa: E402

TAXONOMY = load_taxonomy(Path(__file__).resolve().parents[1] / "configs/skill_taxonomy.toml")


@pytest.fixture(scope="module")
def matcher() -> LemmaMatcher:
    return LemmaMatcher(TAXONOMY)


def found(matcher: LemmaMatcher, text: str) -> set[str]:
    return next(matcher.extract_many([text]))


def test_inflected_forms_match_their_base_form_alias(matcher):
    text = "Sie haben ausgezeichnete Kommunikationsfähigkeiten."
    assert "communication" not in extract_skill_ids(text, TAXONOMY)  # the exact pass misses it
    assert "communication" in found(matcher, text)


def test_english_aliases_are_not_lemmatised_into_german_words(matcher):
    # "agile" would become "agil" and match a company describing itself as agile.
    assert "agile" not in found(matcher, "Wir sind ein agiles Familienunternehmen.")


def test_case_sensitive_aliases_stay_exact_only(matcher):
    # REST is case-sensitive so that the German word "Rest" is not the REST skill.
    assert "rest_api" not in found(matcher, "Den Rest erledigt das Team.")


def test_merge_keeps_taxonomy_order_and_never_drops_exact_matches(matcher):
    merged = matcher.merge(["python"], {"communication"})
    order = [skill.id for skill in TAXONOMY.skills]
    assert set(merged) == {"python", "communication"}
    assert merged == sorted(merged, key=order.index)
