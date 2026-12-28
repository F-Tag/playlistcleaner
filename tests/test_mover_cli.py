import io
import sys
from pathlib import Path

import pytest

from playlistcleaner import console, mover_cli
from playlistcleaner.playlist import path_for_playlist


def test_configure_output_encoding_skips_streams_without_reconfigure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stdout = io.StringIO()
    stderr = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)

    console.configure_output_encoding()

    assert sys.stdout is stdout
    assert sys.stderr is stderr


def test_build_parser_accepts_directories_and_flag() -> None:
    args = mover_cli.build_parser().parse_args(["old", "new", "--convert-absolute"])

    assert args.source_dir == Path("old")
    assert args.dest_dir == Path("new")
    assert args.convert_absolute is True


def test_build_parser_defaults_to_not_converting_absolute_paths() -> None:
    args = mover_cli.build_parser().parse_args(["old", "new"])

    assert args.convert_absolute is False


def test_main_prints_moved_files_and_warnings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    dest_dir = tmp_path / "dest"
    playlist = source_dir / "list.m3u8"
    playlist.write_bytes(b"#EXTM3U\r\nmissing.mp3\r\n")

    exit_code = mover_cli.main([str(source_dir), str(dest_dir)])

    captured = capsys.readouterr()
    destination = dest_dir / "list.m3u8"
    assert exit_code == 0
    assert captured.out == f"{playlist} -> {destination}\n"
    assert captured.err == (f"警告: {playlist}: 参照先が見つかりません: missing.mp3\n")
    assert destination.exists()


def test_main_converts_absolute_paths_with_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    audio = music / "song.mp3"
    audio.write_bytes(b"dummy")
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    dest_dir = tmp_path / "new" / "dest"
    playlist = source_dir / "list.m3u8"
    playlist.write_bytes(f"{audio}\n".encode())

    exit_code = mover_cli.main([str(source_dir), str(dest_dir), "--convert-absolute"])

    captured = capsys.readouterr()
    destination = dest_dir / "list.m3u8"
    assert exit_code == 0
    assert captured.out == f"{playlist} -> {destination}\n"
    assert captured.err == ""
    assert destination.read_text(encoding="utf-8").splitlines() == [
        path_for_playlist(audio, destination)
    ]


def test_main_reports_when_no_playlists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    dest_dir = tmp_path / "dest"

    exit_code = mover_cli.main([str(source_dir), str(dest_dir)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == "移動対象の .m3u8 ファイルはありません。\n"
    assert captured.err == ""


def test_main_reports_error_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    playlist = source_dir / "list.m3u8"
    playlist.write_bytes(b"#EXTM3U\n")

    exit_code = mover_cli.main([str(source_dir), str(source_dir)])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err.startswith("エラー: 移動元と移動先が同じ")
    assert playlist.exists()


def test_run_reports_os_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_move(*_args: object, **_kwargs: object) -> None:
        message = "disk full"
        raise OSError(message)

    monkeypatch.setattr(mover_cli, "move_playlists", fake_move)

    exit_code = mover_cli.run(Path("old"), Path("new"))

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == "エラー: disk full\n"
