import os
import secrets
import stat
from datetime import datetime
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


def test_read_playlist_falls_back_to_cp932(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_bytes("#EXTM3U\r\n曲名.mp3\r\n".encode("cp932"))

    assert read_playlist(playlist) == ["曲名.mp3"]
    assert read_playlist_lines(playlist) == ["#EXTM3U\r\n", "曲名.mp3\r\n"]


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


@pytest.fixture
def _fixed_now(monkeypatch: pytest.MonkeyPatch) -> None:
    timestamp = datetime(2026, 12, 27, 15, 30, 0)

    def fake_now() -> datetime:
        return timestamp

    monkeypatch.setattr(playlist_module, "_now", fake_now)


def test_now_returns_a_datetime() -> None:
    assert isinstance(playlist_module._now(), datetime)


@pytest.mark.usefixtures("_fixed_now")
def test_archive_playlist_moves_file_to_timestamped_old_name(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("content", encoding="utf-8")

    archived = archive_playlist(playlist)

    assert archived == tmp_path / "OLD_list_20261227-153000.m3u8"
    assert not playlist.exists()
    assert archived.read_text(encoding="utf-8") == "content"


@pytest.mark.usefixtures("_fixed_now")
def test_archive_playlist_adds_number_when_timestamped_name_exists(
    tmp_path: Path,
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("content", encoding="utf-8")
    existing = tmp_path / "OLD_list_20261227-153000.m3u8"
    existing.write_text("first", encoding="utf-8")
    second = tmp_path / "OLD_list_20261227-153000-2.m3u8"
    second.write_text("second", encoding="utf-8")

    archived = archive_playlist(playlist)

    assert archived == tmp_path / "OLD_list_20261227-153000-3.m3u8"
    assert archived.read_text(encoding="utf-8") == "content"
    assert existing.read_text(encoding="utf-8") == "first"
    assert second.read_text(encoding="utf-8") == "second"


def test_write_playlist_writes_unflagged_paths_in_original_order_with_bom(
    tmp_path: Path,
) -> None:
    playlist = tmp_path / "list.m3u8"
    df = pd.DataFrame(
        {"path": ["first.mp3", "drop.mp3", "last.mp3"], "flag": [False, True, False]},
        index=[2, 0, 1],
    )

    write_playlist(df, playlist)

    assert playlist.read_bytes() == "\ufefflast.mp3\nfirst.mp3\n".encode()
    assert playlist.read_text(encoding="utf-8-sig").splitlines() == [
        "last.mp3",
        "first.mp3",
    ]


def test_write_playlist_writes_bom_when_no_tracks_remain(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"
    df = pd.DataFrame({"path": ["drop.mp3"], "flag": [True]})

    write_playlist(df, playlist)

    assert playlist.read_bytes() == b"\xef\xbb\xbf"


def test_temporary_path_retries_when_candidate_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tokens = iter(["same", "same", "other"])

    def fake_token_hex(_length: int) -> str:
        return next(tokens)

    monkeypatch.setattr(secrets, "token_hex", fake_token_hex)

    first = playlist_module._temporary_path(tmp_path, "list.m3u8")
    second = playlist_module._temporary_path(tmp_path, "list.m3u8")

    assert first == tmp_path / ".list.m3u8.same.tmp"
    assert second == tmp_path / ".list.m3u8.other.tmp"
    assert first.exists()
    assert second.exists()


@pytest.mark.usefixtures("_fixed_now")
def test_save_results_writes_report_archives_and_replaces_playlist(
    tmp_path: Path,
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")

    report = save_results(_dataframe(), playlist, output_dir=tmp_path / "out")

    assert report.exists()
    assert playlist.read_bytes() == "\ufeffkeep.mp3\n".encode()
    assert (tmp_path / "OLD_list_20261227-153000.m3u8").read_text(encoding="utf-8") == (
        "drop.mp3\nkeep.mp3\n"
    )
    leftovers = [path for path in tmp_path.rglob("*") if path.suffix == ".tmp"]
    assert leftovers == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions only")
@pytest.mark.usefixtures("_fixed_now")
def test_save_results_preserves_existing_file_permissions(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")
    playlist.chmod(0o640)
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    report = output_dir / "list.tsv"
    report.write_text("previous", encoding="utf-8")
    report.chmod(0o600)

    save_results(_dataframe(), playlist, output_dir=output_dir)

    assert stat.S_IMODE(playlist.stat().st_mode) == 0o640
    assert stat.S_IMODE(report.stat().st_mode) == 0o600


@pytest.mark.usefixtures("_fixed_now")
def test_save_results_uses_default_output_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")

    report = save_results(_dataframe(), playlist)

    assert report == Path("output") / "list.tsv"
    assert report.exists()
    assert (tmp_path / "OLD_list_20261227-153000.m3u8").exists()


def test_save_results_dry_run_writes_only_report(tmp_path: Path) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")
    output_dir = tmp_path / "out"

    report = save_results(_dataframe(), playlist, output_dir=output_dir, dry_run=True)

    assert report == output_dir / "list.tsv"
    written = pd.read_csv(report, sep="\t")
    assert written["path"].tolist() == ["keep.mp3", "drop.mp3"]
    assert written.columns.tolist() == report_columns(_dataframe())
    assert playlist.read_text(encoding="utf-8") == "drop.mp3\nkeep.mp3\n"
    assert list(tmp_path.glob("OLD_*")) == []
    assert [path for path in tmp_path.rglob("*") if path.suffix == ".tmp"] == []


def test_save_results_cleans_up_when_report_temp_creation_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")
    output_dir = tmp_path / "out"

    def fail_temporary_path(_directory: Path, _target_name: str) -> Path:
        message = "cannot create temp"
        raise OSError(message)

    monkeypatch.setattr(playlist_module, "_temporary_path", fail_temporary_path)

    with pytest.raises(OSError, match="cannot create temp"):
        save_results(_dataframe(), playlist, output_dir=output_dir)

    assert playlist.read_text(encoding="utf-8") == "drop.mp3\nkeep.mp3\n"
    assert list(tmp_path.glob("OLD_*")) == []
    assert list(output_dir.iterdir()) == []
    assert [path for path in tmp_path.rglob("*") if path.suffix == ".tmp"] == []


def test_save_results_removes_report_temp_when_playlist_temp_creation_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    real_temporary_path = playlist_module._temporary_path

    def fail_playlist_temp(directory: Path, target_name: str) -> Path:
        if target_name == playlist.name:
            message = "cannot create temp"
            raise OSError(message)
        return real_temporary_path(directory, target_name)

    monkeypatch.setattr(playlist_module, "_temporary_path", fail_playlist_temp)

    with pytest.raises(OSError, match="cannot create temp"):
        save_results(_dataframe(), playlist, output_dir=output_dir)

    assert playlist.read_text(encoding="utf-8") == "drop.mp3\nkeep.mp3\n"
    assert list(tmp_path.glob("OLD_*")) == []
    assert list(output_dir.iterdir()) == []
    assert [path for path in tmp_path.rglob("*") if path.suffix == ".tmp"] == []


def test_save_results_keeps_original_when_writing_new_playlist_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")
    output_dir = tmp_path / "out"

    def fail_write(*_args: object, **_kwargs: object) -> None:
        message = "disk full"
        raise OSError(message)

    monkeypatch.setattr(playlist_module, "write_playlist", fail_write)

    with pytest.raises(OSError, match="disk full"):
        save_results(_dataframe(), playlist, output_dir=output_dir)

    assert playlist.read_text(encoding="utf-8") == "drop.mp3\nkeep.mp3\n"
    assert list(tmp_path.glob("OLD_*")) == []
    assert list(output_dir.iterdir()) == []
    assert [path for path in tmp_path.rglob("*") if path.suffix == ".tmp"] == []


def test_save_results_keeps_original_when_archive_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")
    output_dir = tmp_path / "out"

    def fail_archive(_playlist: Path) -> Path:
        message = "archive failed"
        raise OSError(message)

    monkeypatch.setattr(playlist_module, "archive_playlist", fail_archive)

    with pytest.raises(OSError, match="archive failed"):
        save_results(_dataframe(), playlist, output_dir=output_dir)

    assert playlist.read_text(encoding="utf-8") == "drop.mp3\nkeep.mp3\n"
    assert list(output_dir.iterdir()) == []
    assert [path for path in tmp_path.rglob("*") if path.suffix == ".tmp"] == []


@pytest.mark.usefixtures("_fixed_now")
def test_save_results_keeps_archived_original_when_replacing_playlist_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    playlist = tmp_path / "list.m3u8"
    playlist.write_text("drop.mp3\nkeep.mp3\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    real_replace = os.replace

    def fail_playlist_replace(
        source: str | os.PathLike[str], target: str | os.PathLike[str]
    ) -> None:
        if Path(target) == playlist:
            message = "replace failed"
            raise OSError(message)
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", fail_playlist_replace)

    with pytest.raises(OSError, match="replace failed"):
        save_results(_dataframe(), playlist, output_dir=output_dir)

    archived = tmp_path / "OLD_list_20261227-153000.m3u8"
    assert archived.read_text(encoding="utf-8") == "drop.mp3\nkeep.mp3\n"
    assert not playlist.exists()
    assert (output_dir / "list.tsv").exists()
    assert [path for path in tmp_path.rglob("*") if path.suffix == ".tmp"] == []
