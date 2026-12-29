import pandas as pd
import pytest

from playlistcleaner.models import Track
from playlistcleaner.processing import (
    add_title_groups,
    build_dataframe,
    date_key,
    deduplicate,
    mark_duplicate_titles,
    mark_duplicate_trans_titles,
    mark_initial_flags,
    mark_remastered,
    mark_version_duplicates,
    normalize_tracks,
)


def _track(
    path: str,
    title: str,
    *,
    artist: str = "Artist",
    album: str = "Album",
    date: str = "2020",
) -> Track:
    return Track(
        path=path,
        tags={
            "TITLE": title,
            "ARTIST": artist,
            "ALBUM": album,
            "DATE": date,
        },
    )


def _version_frame(rows: list[dict[str, object]]) -> pd.DataFrame:
    defaults: dict[str, object] = {
        "ARTIST": "artist",
        "title_group": 1,
        "flag": False,
        "is_remaster": 0,
        "is_live": 0,
        "date_key": "2020-01-01",
    }
    records: list[dict[str, object]] = []
    for row in rows:
        record = {**defaults, **row}
        record.setdefault("TITLE", "song")
        records.append(record)
    return pd.DataFrame.from_records(records)


def test_build_dataframe_adds_required_columns_and_keeps_untagged_rows() -> None:
    tracks = [
        _track("tagged.mp3", "Song"),
        Track(path="partial.mp3", tags={"TITLE": "No Album", "ARTIST": "Artist"}),
        Track(path="untagged.mp3", tags={}),
    ]

    df = build_dataframe(tracks)

    assert df["path"].tolist() == ["tagged.mp3", "partial.mp3", "untagged.mp3"]
    assert df["ALBUM"].isna().tolist() == [False, True, True]
    assert df["DATE"].isna().tolist() == [False, True, True]


def test_build_dataframe_adds_missing_required_columns_for_untagged_only_tracks() -> (
    None
):
    df = build_dataframe([Track(path="untagged.mp3", tags={})])

    assert df["path"].tolist() == ["untagged.mp3"]
    assert df[["TITLE", "ARTIST", "ALBUM", "DATE"]].isna().all().all()


def test_build_dataframe_handles_an_empty_playlist() -> None:
    df = build_dataframe([])

    assert df.empty
    assert df.columns.tolist() == ["TITLE", "ARTIST", "ALBUM", "DATE", "path"]


def test_normalize_tracks_normalizes_tags_and_adds_comparison_columns() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["Song (Live)", None],
            "ARTIST": ["Ａｒｔｉｓｔ", "Artist"],
            "ALBUM": ["Live Album", None],
            "DATE": [None, "2021"],
        }
    )

    result = normalize_tracks(df)

    assert result["TITLE"].tolist() == ["song (live)", ""]
    assert result["ARTIST"].tolist() == ["artist", "artist"]
    assert result["ALBUM"].tolist() == ["live album", ""]
    assert result["DATE"].tolist() == ["0000-00-00", "0000-00-00"]
    assert result["date_key"].tolist() == ["0000-01-01", "0000-01-01"]
    assert result["is_live"].tolist() == [1, 0]
    assert result["trans_title"].tolist() == ["song", ""]
    assert result["base_title"].tolist() == ["song", ""]


def test_normalize_tracks_treats_date_of_missing_title_as_missing() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["Song", "", ".", None],
            "ARTIST": ["Artist"] * 4,
            "ALBUM": ["Album"] * 4,
            "DATE": ["2021", "2020", "2019-05-06", "2018"],
        }
    )

    result = normalize_tracks(df)

    assert result["TITLE"].tolist() == ["song", "", "", ""]
    assert result["DATE"].tolist() == [
        "2021",
        "0000-00-00",
        "0000-00-00",
        "0000-00-00",
    ]
    assert result["date_key"].tolist() == [
        "2021-01-01",
        "0000-01-01",
        "0000-01-01",
        "0000-01-01",
    ]


def test_normalize_tracks_ignores_live_inside_words() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["Song"],
            "ARTIST": ["Artist"],
            "ALBUM": ["Olive"],
            "DATE": ["2020"],
        }
    )

    result = normalize_tracks(df)

    assert result["is_live"].tolist() == [0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2021-05-06", "2021-05-06"),
        ("2021", "2021-01-01"),
        ("2000", "2000-01-01"),
        ("0000-00-00", "0000-01-01"),
        ("0000", "0000-01-01"),
        ("", "0000-01-01"),
        ("2021-13-01", "0000-01-01"),
        ("2021-02-30", "0000-01-01"),
        ("unknown", "0000-01-01"),
        ("２０２１", "0000-01-01"),
        ("٢٠٢١", "0000-01-01"),
        ("２０２１-０５-０６", "0000-01-01"),
    ],
)
def test_date_key(value: str, expected: str) -> None:
    assert date_key(value) == expected


def test_add_title_groups_groups_exact_base_titles_in_stable_order() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["song live", "wind", "song", "windy lady", ""],
            "base_title": ["song", "wind", "song", "windylady", ""],
        }
    )

    result = add_title_groups(df)

    assert result["title_group"].tolist() == [1, 2, 1, 3, 4]
    assert "group_pattern" not in result.columns


def test_add_title_groups_gives_each_missing_title_its_own_group() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["", "", "song"],
            "base_title": ["", "", "song"],
        }
    )

    result = add_title_groups(df)

    assert result["title_group"].tolist() == [2, 3, 1]


def test_mark_initial_flags_flags_drama_cds_but_keeps_missing_titles() -> None:
    # normalize_tracks() 適用後の値を渡す（実際のパイプラインと同じ入力）。
    df = pd.DataFrame(
        {
            "ARTIST": ["ドラマcd", "artist", "ドラマcd"],
            "TITLE": ["drama", "song", ""],
        }
    )

    result = mark_initial_flags(df)

    assert result["flag"].tolist() == [True, False, False]


def test_deduplicate_flags_drama_cd_tracks() -> None:
    tracks = [
        _track("drama.mp3", "Drama", artist="ドラマCD"),
        _track("song.mp3", "Song"),
    ]

    result = deduplicate(tracks)

    flags = dict(zip(result["path"], result["flag"], strict=True))
    assert flags == {"drama.mp3": True, "song.mp3": False}


def test_mark_duplicate_titles_prefers_remaster_then_non_live_then_newer_date() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["song", "song", "song", "song", "other"],
            "ARTIST": ["artist"] * 5,
            "is_remaster": [0, 1, 1, 0, 0],
            "is_live": [0, 0, 1, 1, 0],
            "date_key": [
                "2024-01-01",
                "1990-01-01",
                "2022-01-01",
                "2025-01-01",
                "2020-01-01",
            ],
            "flag": [False] * 5,
        }
    )

    result = mark_duplicate_titles(df)

    assert result.sort_index()["flag"].tolist() == [True, False, True, True, False]


def test_mark_duplicate_titles_ignores_missing_titles() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["", ""],
            "ARTIST": ["artist", "artist"],
            "is_remaster": [0, 0],
            "is_live": [0, 0],
            "date_key": ["2020-01-01", "2020-01-01"],
            "flag": [False, False],
        }
    )

    result = mark_duplicate_titles(df)

    assert result["flag"].tolist() == [False, False]


def test_mark_version_duplicates_keeps_normal_versions_and_flags_others() -> None:
    df = _version_frame(
        [
            {"TITLE": "song", "date_key": "2020-01-01"},
            {"TITLE": "song (live)", "date_key": "2021-01-01"},
            {"TITLE": "song remix", "date_key": "2021-01-01"},
            {"TITLE": "song instrumental", "date_key": "2021-01-01"},
        ]
    )

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == [False, True, True, True]


@pytest.mark.parametrize(
    ("titles", "expected_flags"),
    [
        (["song", "song"], [False, False]),
        (["song karaoke", "song live"], [True, False]),
        (["song karaoke", "song remix"], [True, False]),
        (["song karaoke", "song karaoke 2"], [False, True]),
        (["song live", "song live 2"], [False, True]),
        (["song remix", "song edit"], [False, True]),
    ],
)
def test_mark_version_duplicates_applies_category_priority(
    titles: list[str], expected_flags: list[bool]
) -> None:
    df = _version_frame([{"TITLE": title} for title in titles])

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == expected_flags


def test_mark_version_duplicates_compares_within_same_artist_only() -> None:
    df = _version_frame(
        [
            {"TITLE": "song", "ARTIST": "artist a"},
            {"TITLE": "song instrumental", "ARTIST": "artist a"},
            {"TITLE": "song instrumental", "ARTIST": "artist b"},
        ]
    )

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == [False, True, False]


def test_mark_version_duplicates_treats_album_live_as_live_category() -> None:
    df = _version_frame(
        [
            {"TITLE": "song", "is_live": 0},
            {"TITLE": "song", "is_live": 1},
        ]
    )

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == [False, True]


def test_mark_version_duplicates_keeps_one_album_live_track_when_all_live() -> None:
    df = _version_frame(
        [
            {"TITLE": "paper doll", "is_live": 1, "date_key": "2020-01-01"},
            {"TITLE": "paper doll", "is_live": 1, "date_key": "2021-01-01"},
        ]
    )

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == [True, False]


def test_mark_version_duplicates_selects_by_remaster_live_date_and_input_order() -> (
    None
):
    df = _version_frame(
        [
            {
                "TITLE": "song remix",
                "is_remaster": 0,
                "is_live": 0,
                "date_key": "2020-01-01",
            },
            {
                "TITLE": "song edit",
                "is_remaster": 1,
                "is_live": 1,
                "date_key": "2020-01-01",
            },
            {
                "TITLE": "song mix",
                "is_remaster": 1,
                "is_live": 0,
                "date_key": "2019-01-01",
            },
            {
                "TITLE": "song version",
                "is_remaster": 1,
                "is_live": 0,
                "date_key": "2021-01-01",
            },
        ]
    )

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == [True, True, True, False]


def test_mark_version_duplicates_uses_input_order_for_ties() -> None:
    df = _version_frame(
        [
            {"TITLE": "song remix"},
            {"TITLE": "song edit"},
        ]
    )
    df.index = [5, 2]

    result = mark_version_duplicates(df)

    assert result.sort_index()["flag"].tolist() == [False, True]


def test_mark_version_duplicates_ignores_version_substrings() -> None:
    df = _version_frame(
        [
            {"TITLE": "every night"},
            {"TITLE": "every night [2012 new remaster]"},
            {"TITLE": "forever mine"},
            {"TITLE": "never grow old"},
        ]
    )

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == [False, False, False, False]


def test_mark_version_duplicates_excludes_already_flagged_and_missing_titles() -> None:
    df = _version_frame(
        [
            {"TITLE": "song", "flag": True},
            {"TITLE": "song live", "flag": False},
            {"TITLE": "song remix", "flag": False},
            {"TITLE": "", "flag": False},
        ]
    )

    result = mark_version_duplicates(df)

    assert result["flag"].tolist() == [True, True, False, False]


def test_mark_remastered_adds_remaster_column() -> None:
    df = pd.DataFrame({"TITLE": ["song", "song remastered", "other"]})

    result = mark_remastered(df)

    assert result["is_remaster"].tolist() == [0, 1, 0]


def test_mark_duplicate_trans_titles_flags_duplicates_by_priority() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["Song (Live)", "Song", "Other"],
            "ARTIST": ["Artist", "Artist", "Artist"],
            "trans_title": ["song", "song", "other"],
            "flag": [False, False, False],
            "is_remaster": [0, 0, 0],
            "is_live": [1, 0, 0],
            "date_key": ["2021-01-01", "2020-01-01", "2020-01-01"],
        }
    )

    result = mark_duplicate_trans_titles(df)

    flags = dict(zip(result["TITLE"], result["flag"], strict=True))
    assert flags == {"Song": False, "Song (Live)": True, "Other": False}


def test_mark_duplicate_trans_titles_ignores_missing_titles() -> None:
    df = pd.DataFrame(
        {
            "TITLE": ["", ""],
            "ARTIST": ["artist", "artist"],
            "trans_title": ["", ""],
            "flag": [False, False],
            "is_remaster": [0, 0],
            "is_live": [0, 0],
            "date_key": ["2020-01-01", "2020-01-01"],
        }
    )

    result = mark_duplicate_trans_titles(df)

    assert result["flag"].tolist() == [False, False]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("track1.mp3", False),
        ("track2.mp3", True),
        ("track3.mp3", True),
        ("track4.mp3", False),
    ],
)
def test_deduplicate_matches_the_expected_playlist_cleaning(
    path: str, expected: bool
) -> None:
    tracks = [
        _track("track1.mp3", "Song"),
        _track("track2.mp3", "Song"),
        _track("track3.mp3", "Song (Live)", album="Live Album", date="2021"),
        _track("track4.mp3", "Other"),
    ]

    result = deduplicate(tracks)

    flags = dict(zip(result["path"], result["flag"], strict=True))
    assert bool(flags[path]) is expected
    assert result["flag"].sum() == 2
    assert set(result.loc[~result["flag"], "path"]) == {"track1.mp3", "track4.mp3"}


def test_deduplicate_groups_by_exact_base_title() -> None:
    tracks = [
        _track("you.mp3", "You"),
        _track("you_live.mp3", "You (Live)"),
        _track("you_belong.mp3", "You Belong to Me"),
        _track("wind.mp3", "Wind", artist="Other"),
        _track("windy.mp3", "Windy Lady", artist="Other"),
    ]

    result = deduplicate(tracks).set_index("path")

    flags = result["flag"].to_dict()
    assert flags == {
        "you.mp3": False,
        "you_live.mp3": True,
        "you_belong.mp3": False,
        "wind.mp3": False,
        "windy.mp3": False,
    }
    groups = result["title_group"].astype(int).to_dict()
    assert groups["you.mp3"] == groups["you_live.mp3"]
    assert groups["you.mp3"] != groups["you_belong.mp3"]
    assert groups["wind.mp3"] != groups["windy.mp3"]


def test_deduplicate_compares_instrumentals_within_same_artist_only() -> None:
    tracks = [
        _track("reborn.mp3", "reborn", artist="山下達郎"),
        _track("reborn_karaoke.mp3", "reborn (original karaoke)", artist="セリ"),
        _track("same_artist.mp3", "same", artist="Artist A"),
        _track("same_artist_karaoke.mp3", "same (karaoke)", artist="Artist A"),
    ]

    result = deduplicate(tracks)

    flags = dict(zip(result["path"], result["flag"], strict=True))
    assert flags == {
        "reborn.mp3": False,
        "reborn_karaoke.mp3": False,
        "same_artist.mp3": False,
        "same_artist_karaoke.mp3": True,
    }


def test_deduplicate_keeps_missing_title_rows_separately() -> None:
    tracks = [
        _track("song.mp3", "Song"),
        Track(path="empty1.mp3", tags={}),
        Track(path="empty2.mp3", tags={}),
        Track(path="other.mp3", tags={"TITLE": "Other"}),
    ]

    result = deduplicate(tracks).set_index("path")

    assert not result["flag"].any()
    empty_rows = result.loc[["empty1.mp3", "empty2.mp3"]]
    assert empty_rows["TITLE"].tolist() == ["", ""]
    assert empty_rows["ARTIST"].tolist() == ["", ""]
    assert empty_rows["ALBUM"].tolist() == ["", ""]
    assert empty_rows["DATE"].tolist() == ["0000-00-00", "0000-00-00"]
    assert empty_rows["date_key"].tolist() == ["0000-01-01", "0000-01-01"]
    assert empty_rows["trans_title"].tolist() == ["", ""]
    assert empty_rows["base_title"].tolist() == ["", ""]
    empty_groups = empty_rows["title_group"].tolist()
    assert len(set(empty_groups)) == 2
    assert not set(empty_groups) & set(
        result.drop(index=["empty1.mp3", "empty2.mp3"])["title_group"]
    )
    assert "group_pattern" not in result.columns


def test_deduplicate_treats_date_of_missing_title_as_missing() -> None:
    tracks = [
        Track(path="empty.mp3", tags={"TITLE": "", "DATE": "2020"}),
    ]

    result = deduplicate(tracks).iloc[0]

    assert result["DATE"] == "0000-00-00"
    assert result["date_key"] == "0000-01-01"
    assert not bool(result["flag"])


def test_deduplicate_handles_an_empty_playlist() -> None:
    result = deduplicate([])

    assert result.empty
    assert {
        "TITLE",
        "ARTIST",
        "ALBUM",
        "DATE",
        "flag",
        "trans_title",
        "base_title",
        "title_group",
        "date_key",
        "path",
        "is_live",
        "is_remaster",
    } <= set(result.columns)
