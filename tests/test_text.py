import pytest

from docwise import text


def test_invisible_characters_are_dropped() -> None:
    assert text.clean("Re\u200bfund\u202e s\U000e0041\u00ad here\x07") == "Refund s here"


def test_line_endings_and_ligatures_are_normalised() -> None:
    assert text.clean("a\r\nb\rc \ufb01ring") == "a\nb\nc firing"


@pytest.mark.parametrize(
    ("paragraph", "sentences"),
    [
        ("One. Two! Three?", ["One.", "Two!", "Three?"]),
        (
            "Tools, e.g. Sponges, are free. Bring a towel.",
            ["Tools, e.g. Sponges, are free.", "Bring a towel."],
        ),
        ("Ask Dr. Reed. £5 a visit.", ["Ask Dr. Reed.", "£5 a visit."]),
        ("It costs £3.50 a bag.", ["It costs £3.50 a bag."]),
        ("No full stop", ["No full stop"]),
        ("", []),
    ],
)
def test_sentences(paragraph: str, sentences: list[str]) -> None:
    assert text.split_sentences(paragraph) == sentences


def test_terms_are_stemmed_and_leave_out_filler() -> None:
    assert text.terms("How much are the firings?") == text.terms("firing")
    assert text.terms("What is it?") == []


def test_possessives_and_apostrophes() -> None:
    assert text.words("Tanner's yard, members’ work") == ["tanner", "yard", "members", "work"]


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("delivry", "delivery"),
        ("brithday", "birthday"),
        ("membrship", "membership"),
        ("hiring", None),
        ("cat", None),
    ],
)
def test_nearest_word(typed: str, meant: str | None) -> None:
    assert text.near(typed, {"delivery", "birthday", "membership", "firing", "can"}) == meant


def test_long_words_may_have_two_slips_and_short_ones_only_one() -> None:
    assert text.near("persnalisd", {"personalised"}) == "personalised"
    assert text.near("shlvs", {"shelves"}) is None


def test_synonyms_work_both_ways() -> None:
    table = text.synonyms()
    assert text.stem("price") in table[text.stem("cost")]
    assert text.stem("cost") in table[text.stem("price")]
