"""Unit tests for prompt construction (pure data, no API)."""

from app import prompts


def test_prefilter_system_names_the_game():
    system = prompts.build_prefilter_system("Dixit")
    assert "Dixit" in system
    assert "en_alcance" in system


def test_prefilter_guides_against_false_ambiguity():
    system = prompts.build_prefilter_system("Dixit")
    # Regression: questions that do not mention the game were classified as
    # `ambigua` because the prefilter did not know which game was in play.
    assert "aunque no nombre el juego" in system
    assert "NO uses ambigua solo porque la frase sea corta" in system


def test_system_block_contains_title_and_glossary():
    block = prompts.build_system_block("Catan", ["carretera", "ciudad"])
    assert len(block) == 1
    assert set(block[0]) == {"type", "text"}
    assert block[0]["type"] == "text"
    assert "Catan" in block[0]["text"]
    assert "carretera" in block[0]["text"]



