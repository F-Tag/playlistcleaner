from pathlib import Path

import pytest

from playlistcleaner.mover import (
    MissingReference,
    MovedPlaylist,
    move_playlists,
)
from playlistcleaner.playlist import path_for_playlist


def test_move_playlists_rewrites_relative_paths_and_keeps_other_lines(
    tmp_path: Path,
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    audio = music / "song.mp3"
    audio.write_bytes(b"dummy")
    missing_audio = music / "missing.mp3"
    absolute_audio = tmp_path / "absolute.mp3"
    absolute_audio.write_bytes(b"dummy")
    source_dir = tmp_path / "old"
    source_dir.mkdir()
    dest_dir = tmp_path / "new" / "playlists"
    playlist = source_dir / "list.m3u8"
    playlist.write_bytes(
        (
            "#EXTM3U\r\n"
            "#EXTINF:1,Artist - Song\r\n"
            "../music/song.mp3\r\n"
            "\r\n"
            "https://example.com/stream\r\n"
            "HTTP://example.com/other\r\n"
            f"{absolute_audio}\r\n"
            "../music/missing.mp3"
        ).encode()
    )

    result = move_playlists(source_dir, dest_dir)

    destination = dest_dir / "list.m3u8"
    assert not playlist.exists()
    assert result.moved == (MovedPlaylist(source=playlist, destination=destination),)
    assert result.warnings == (
        MissingReference(playlist=playlist, entry="../music/missing.mp3"),
    )
    assert (
        destination.read_bytes()
        == (
            "#EXTM3U\r\n"
            "#EXTINF:1,Artist - Song\r\n"
            f"{path_for_playlist(audio, destination)}\r\n"
            "\r\n"
            "https://example.com/stream\r\n"
            "HTTP://example.com/other\r\n"
            f"{absolute_audio}\r\n"
            f"{path_for_playlist(missing_audio, destination)}"
        ).encode()
    )


def test_move_playlists_only_moves_m3u8_files_in_source_directory(
    tmp_path: Path,
) -> None:
    source_dir = tmp_path / "source"
    nested_dir = source_dir / "nested"
    nested_dir.mkdir(parents=True)
    top = source_dir / "a.M3U8"
    top.write_bytes(b"#EXTM3U\n")
    nested = nested_dir / "b.m3u8"
    nested.write_bytes(b"#EXTM3U\n")
    other = source_dir / "c.txt"
    other.write_text("x", encoding="utf-8")
    dest_dir = tmp_path / "dest"

    result = move_playlists(source_dir, dest_dir)

    assert result.moved == (MovedPlaylist(source=top, destination=dest_dir / "a.M3U8"),)
    assert result.warnings == ()
    assert (dest_dir / "a.M3U8").read_bytes() == b"#EXTM3U\n"
    assert not top.exists()
    assert nested.exists()
    assert other.exists()
    assert not (dest_dir / "b.m3u8").exists()
    assert not (dest_dir / "c.txt").exists()


def test_move_playlists_adds_suffix_when_destination_exists(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    playlist = source_dir / "list.m3u8"
    playlist.write_bytes(b"#EXTM3U\n")
    (dest_dir / "list.m3u8").write_text("existing\n", encoding="utf-8")
    (dest_dir / "list-2.m3u8").write_text("existing2\n", encoding="utf-8")

    result = move_playlists(source_dir, dest_dir)

    destination = dest_dir / "list-3.m3u8"
    assert result.moved == (MovedPlaylist(source=playlist, destination=destination),)
    assert (dest_dir / "list.m3u8").read_text(encoding="utf-8") == "existing\n"
    assert (dest_dir / "list-2.m3u8").read_text(encoding="utf-8") == "existing2\n"
    assert destination.read_bytes() == b"#EXTM3U\n"


def test_move_playlists_reserves_planned_destinations(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    first = source_dir / "a-2.m3u8"
    first.write_bytes(b"#EXTM3U\n")
    second = source_dir / "a.m3u8"
    second.write_bytes(b"#EXTM3U\n")
    (dest_dir / "a.m3u8").write_text("existing\n", encoding="utf-8")

    result = move_playlists(source_dir, dest_dir)

    assert result.moved == (
        MovedPlaylist(source=first, destination=dest_dir / "a-2.m3u8"),
        MovedPlaylist(source=second, destination=dest_dir / "a-3.m3u8"),
    )
    assert (dest_dir / "a.m3u8").read_text(encoding="utf-8") == "existing\n"
    assert (dest_dir / "a-2.m3u8").read_bytes() == b"#EXTM3U\n"
    assert (dest_dir / "a-3.m3u8").read_bytes() == b"#EXTM3U\n"


def test_move_playlists_converts_absolute_paths_when_requested(
    tmp_path: Path,
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    audio = music / "song.mp3"
    audio.write_bytes(b"dummy")
    source_dir = tmp_path / "old"
    source_dir.mkdir()
    dest_dir = tmp_path / "new" / "playlists"
    playlist = source_dir / "list.m3u8"
    playlist.write_bytes(f"{audio}\n".encode())

    result = move_playlists(source_dir, dest_dir, convert_absolute=True)

    destination = dest_dir / "list.m3u8"
    assert result.moved == (MovedPlaylist(source=playlist, destination=destination),)
    assert result.warnings == ()
    assert destination.read_text(encoding="utf-8").splitlines() == [
        path_for_playlist(audio, destination)
    ]


def test_move_playlists_creates_destination_and_handles_no_playlists(
    tmp_path: Path,
) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    dest_dir = tmp_path / "new" / "dest"

    result = move_playlists(source_dir, dest_dir)

    assert result.moved == ()
    assert result.warnings == ()
    assert dest_dir.is_dir()


def test_move_playlists_rejects_missing_source(tmp_path: Path) -> None:
    dest_dir = tmp_path / "dest"

    with pytest.raises(ValueError, match="元フォルダが見つかりません"):
        move_playlists(tmp_path / "missing", dest_dir)

    assert not dest_dir.exists()


def test_move_playlists_rejects_source_file(tmp_path: Path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("x", encoding="utf-8")

    with pytest.raises(ValueError, match="元フォルダではありません"):
        move_playlists(source, tmp_path / "dest")


def test_move_playlists_rejects_destination_file(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    dest = tmp_path / "dest.txt"
    dest.write_text("x", encoding="utf-8")

    with pytest.raises(ValueError, match="移動先がフォルダではありません"):
        move_playlists(source_dir, dest)


def test_move_playlists_rejects_same_directory(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    playlist = source_dir / "list.m3u8"
    playlist.write_bytes(b"#EXTM3U\n")

    with pytest.raises(ValueError, match="移動元と移動先が同じ"):
        move_playlists(source_dir, source_dir)

    assert playlist.exists()
