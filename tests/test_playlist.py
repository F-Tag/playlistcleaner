from pathlib import Path

import pandas as pd
import pytest

from playlistcleaner import playlist as playlist_module
from playlistcleaner.playlist import (
    archive_playlist,
    path_for_playlist,
    read_playlist,
    read_playlist_lines,
    report_columns,
    save_results,
    write_playlist,
    write_playlist_lines,
    write_report,
)


def _dataframe() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "path": ["drop.mp3", "keep.mp3"],
            "TITLE": ["Drop", "Keep"],
            "ARTIST": ["Artist", "Artist"],
            "ALBUM": ["Album", "Album"],
            "DATE": ["2020", "2020"],
            "flag": [True, False],
            "trans_title": ["drop", "keep"],
            "base_title": ["drop", "keep"],
            "title_group": [2, 1],
            "date_key": ["2020-01-01", "2020-01-01"],
            "is_live": [0, 0],
            "is_remaster": [0, 0],
            "TRACKNUMBER": ["2", "1"],
            "GENRE": ["Pop", "Rock"],
        }
    )


def test_path_for_playlist_returns_relative_path(tmp_path: Path) -> None:
    source = tmp_path / "music" / "song.mp3"
    playlist = tmp_path / "lists" / "list.m3u8"

    assert path_for_playlist(source, playlist) == str(Path("..") / "music" / "song.mp3")


def test_path_for_playlist_falls_back_to_absolute_path_on_different_drives(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "song.mp3"
    playlist = tmp_path / "list.m3u8"
    seen: dict[str, object] = {}

    def fake_relpath(path: str | Path, start: str | Path = ".") -> str:
        seen["path"] = path
        seen["start"] = start
        raise ValueError

    monkeypatch.setattr(playlist_module, "relpath", fake_relpath)

    assert path_for_playlist(source, playlist) == str(source)
    assert seen == {"path": source, "start": playlist.parent}


def test_read_playlist_lines_keeps_comments_blank_lines_and_line_endings(
    tmp_path: Path,
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_bytes(
        "\ufeff#EXTM3U\r\nfirst.mp3\r\n\r\n  # comment\nlast.mp3".encode()
    )

    assert read_playlist_lines(playlist) == [
        "#EXTM3U\r\n",
        "first.mp3\r\n",
        "\r\n",
        "  # comment\n",
        "last.mp3",
    ]


def test_write_playlist_lines_writes_lines_as_is(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"

    write_playlist_lines(playlist, ["#EXTM3U\r\n", "first.mp3\r\n", "last.mp3"])

    assert playlist.read_bytes() == b"#EXTM3U\r\nfirst.mp3\r\nlast.mp3"


def test_read_playlist_skips_comments_blank_lines_and_bom(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text(
        "\ufeff#EXTM3U\nfirst.mp3\n\n  # comment\n second.mp3 \n",
        encoding="utf-8",
    )

    assert read_playlist(playlist) == ["first.mp3", "second.mp3"]


def test_read_playlist_returns_empty_list_for_empty_file(tmp_path: Path) -> None:
    playlist = tmp_path / "empty.m3u8"
    playlist.write_bytes(b"")

    assert read_playlist(playlist) == []


def test_report_columns_returns_stable_schema() -> None:
    assert report_columns(_dataframe()) == [
        "TITLE",
        "ARTIST",
        "ALBUM",
        "DATE",
        "flag",
        "trans_title",
        "base_title",
        "title_group",
        "GENRE",
        "TRACKNUMBER",
        "path",
        "is_live",
        "is_remaster",
    ]


def test_write_report_creates_sorted_tsv(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"

    report = write_report(_dataframe(), playlist, output_dir=tmp_path / "out")

    assert report == tmp_path / "out" / "list.tsv"
    written = pd.read_csv(report, sep="\t")
    assert written.columns.tolist() == report_columns(_dataframe())
    assert written["path"].tolist() == ["keep.mp3", "drop.mp3"]
    assert written["flag"].tolist() == [False, True]
    assert report.read_text(encoding="utf-8").splitlines()[0] == (
        "TITLE\tARTIST\tALBUM\tDATE\tflag\ttrans_title\tbase_title\ttitle_group"
        "\tGENRE\tTRACKNUMBER\tpath\tis_live\tis_remaster"
    )


def test_archive_playlist_moves_file_to_old_name(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("content", encoding="utf-8")

    archived = archive_playlist(playlist)

    assert archived == tmp_path / "OLD_list.m3u8"
    assert not playlist.exists()
    assert archived.read_text(encoding="utf-8") == "content"


def test_write_playlist_writes_unflagged_paths_in_original_order(
    tmp_path: Path,
) -> None:
    playlist = tmp_path / "list.m3u8"
    df = pd.DataFrame(
        {"path": ["first.mp3", "drop.mp3", "last.mp3"], "flag": [False, True, False]},
        index=[2, 0, 1],
    )

    write_playlist(df, playlist)

    assert playlist.read_text(encoding="utf-8").splitlines() == [
        "last.mp3",
        "first.mp3",
    ]


def test_save_results_writes_report_archives_and_replaces_playlist(
    tmp_path: Path,
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")

    report = save_results(_dataframe(), playlist, output_dir=tmp_path / "out")

    assert report.exists()
    assert playlist.read_text(encoding="utf-8").splitlines() == ["keep.mp3"]
    assert (tmp_path / "OLD_list.m3u8").read_text(encoding="utf-8") == (
        "drop.mp3\nkeep.mp3\n"
    )


def test_save_results_uses_default_output_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")

    report = save_results(_dataframe(), playlist)

    assert report == Path("output") / "list.tsv"
    assert report.exists()
