import re

import pytest

from playlistcleaner.normalization import (
    ALTERNATE_VERSION_PATTERN,
    INSTRUMENTAL_PATTERN,
    LIVE_ALBUM_PATTERN,
    LIVE_TITLE_PATTERN,
    REMASTER_PATTERN,
    base_title,
    normalize_text,
    simplify_title,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Hello, World", "hello world"),
        ("ＡＢＣ　ＤＥＦ", "abc def"),
        ("  Multiple   Spaces  ", "multiple spaces"),
        ("foo・bar、baz", "foo bar baz"),
        ("Don't Stop", "don t stop"),
    ],
)
def test_normalize_text(value: str, expected: str) -> None:
    assert normalize_text(value) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("song (live)", "song"),
        ("song [remix]", "song"),
        ("song {edit}", "song"),
        ("song -tv size-", "song"),
        ("song ~short~", "song"),
        ("song", "song"),
        ("song (part 1)", "song(part1)"),
        ("song (part 2)", "song(part2)"),
        ("song (part.2)", "song(part.2)"),
        ("song [part ii]", "song[partii]"),
        ("song {part 3}", "song{part3}"),
        ("song (#1)", "song(#1)"),
        ("song (Part 2)", "song(Part2)"),
        ("song (part)", "song"),
        ("song (part 1 remix)", "song"),
        ("song (part 0)", "song(part0)"),
        ("song (#a)", "song"),
    ],
)
def test_simplify_title(title: str, expected: str) -> None:
    assert simplify_title(title) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("song", "song"),
        ("song (live)", "song"),
        ("song live", "song"),
        ("song live version", "song"),
        ("song 2013 live version", "song"),
        ("song live 2013", "song"),
        ("song remix", "song"),
        ("song tv size", "song"),
        ("song instrumental", "song"),
        ("song 2013", "song"),
        ("song 2 live", "song2"),
        ("1999", "1999"),
        ("another day", "anotherday"),
        ("song live at budokan", "songliveatbudokan"),
        ("you belong to me", "youbelongtome"),
        ("windy lady", "windylady"),
        ("i want to live", "iwantto"),
        ("曲名ライブ", "曲名"),
        ("曲名1982ヴァージョン", "曲名"),
        ("1982ヴァージョン", "1982ヴァージョン"),
        ("song (part 2) live", "song(part2)"),
        ("song remastered", "song"),
        ("", ""),
    ],
)
def test_base_title_removes_trailing_version_expressions(
    title: str, expected: str
) -> None:
    assert base_title(title) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("live", True),
        ("song [live]", True),
        ("ライブ", True),
        ("曲名ライブ版", True),
        ("olive", False),
        ("alive", False),
        ("delivery", False),
        ("outlive", False),
    ],
)
def test_live_title_pattern_requires_token_boundaries(
    value: str, expected: bool
) -> None:
    assert bool(re.search(LIVE_TITLE_PATTERN, value)) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("come along", True),
        ("come along 3", True),
        ("live album", True),
        ("olive", False),
        ("delivery", False),
    ],
)
def test_live_album_pattern_requires_token_boundaries(
    value: str, expected: bool
) -> None:
    assert bool(re.search(LIVE_ALBUM_PATTERN, value)) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("instrumental", True),
        ("instrumentals", True),
        ("song inst", True),
        ("song inst.", True),
        ("karaoke", True),
        ("off vocal", True),
        ("without vocals", True),
        ("without vocal", True),
        ("backing track", True),
        ("vocalless", True),
        ("1982カラオケ", True),
        ("ヴォーカルレス", True),
        ("instant crush", False),
        ("without you", False),
        ("backing", False),
    ],
)
def test_instrumental_pattern_requires_token_boundaries(
    value: str, expected: bool
) -> None:
    assert bool(re.search(INSTRUMENTAL_PATTERN, value)) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("tv size", True),
        ("tv用インスト", True),
        ("short version", True),
        ("single", True),
        ("singles", True),
        ("remix", True),
        ("remixes", True),
        ("1st mix", True),
        ("another version", True),
        ("edited version", True),
        ("master ver.", True),
        ("1982ヴァージョン", True),
        ("バージョン", True),
        ("every night", False),
        ("forever mine", False),
        ("never grow old", False),
        ("overture", False),
        ("joy to the world", False),
        ("please let me wonder", False),
        ("secret lover", False),
        ("edition", False),
        ("model", False),
    ],
)
def test_alternate_version_pattern_requires_token_boundaries(
    value: str, expected: bool
) -> None:
    assert bool(re.search(ALTERNATE_VERSION_PATTERN, value)) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("remaster", True),
        ("remastered", True),
        ("2020 remaster", True),
        ("aufwachen", True),
        ("premaster", False),
        ("remastering", False),
    ],
)
def test_remaster_pattern_requires_token_boundaries(value: str, expected: bool) -> None:
    assert bool(re.search(REMASTER_PATTERN, value)) is expected
