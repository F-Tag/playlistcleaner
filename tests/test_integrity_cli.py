from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from playlistcleaner import integrity_cli
from playlistcleaner.integrity import DEFAULT_EXTENSIONS

SAMPLE_RATE = 44100
FRAME_COUNT = 4410


def _write_valid_flac(path: Path) -> Path:
    t = np.arange(FRAME_COUNT, dtype=np.float64) / SAMPLE_RATE
    tone = (np.sin(2 * np.pi * 440 * t) * 0.4 * 32767).astype(np.int16)
    samples = np.column_stack([tone, (tone // 2).astype(np.int16)])
    sf.write(path, samples, SAMPLE_RATE, format="FLAC", subtype="PCM_16")
    return path


def _write_corrupted_flac(path: Path) -> Path:
    _write_valid_flac(path)
    data = bytearray(path.read_bytes())
    data[26] ^= 0xFF
    path.write_bytes(data)
    return path


def _write_valid_wav(path: Path) -> Path:
    t = np.arange(FRAME_COUNT, dtype=np.float64) / SAMPLE_RATE
    tone = (np.sin(2 * np.pi * 440 * t) * 0.4 * 32767).astype(np.int16)
    samples = np.column_stack([tone, (tone // 2).astype(np.int16)])
    sf.write(path, samples, SAMPLE_RATE, format="WAV", subtype="PCM_16")
    return path


def test_configure_output_encoding_skips_streams_without_reconfigure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stdout = io.StringIO()
    stderr = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)

    integrity_cli.configure_output_encoding()

    assert sys.stdout is stdout
    assert sys.stderr is stderr


def test_build_parser_uses_default_extensions() -> None:
    args = integrity_cli.build_parser().parse_args(["music", "corrupted.txt"])

    assert args.target_dir == Path("music")
    assert args.output_file == Path("corrupted.txt")
    assert args.extensions == DEFAULT_EXTENSIONS


def test_build_parser_allows_omitting_output_file() -> None:
    args = integrity_cli.build_parser().parse_args(["music"])

    assert args.target_dir == Path("music")
    assert args.output_file is None


def test_build_parser_accepts_jobs() -> None:
    args = integrity_cli.build_parser().parse_args(["music", "--jobs", "2"])

    assert args.jobs == 2


def test_parse_jobs_accepts_positive_integer() -> None:
    assert integrity_cli.parse_jobs("4") == 4


@pytest.mark.parametrize("value", ["abc", "0", "-1"])
def test_parse_jobs_rejects_invalid_value(value: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError, match="並列数"):
        integrity_cli.parse_jobs(value)


def test_build_parser_accepts_custom_extensions() -> None:
    args = integrity_cli.build_parser().parse_args(
        ["music", "corrupted.txt", "--extensions", "FLAC, .mp3,flac"]
    )

    assert args.extensions == (".flac", ".mp3")


def test_build_parser_rejects_empty_extensions() -> None:
    with pytest.raises(SystemExit):
        integrity_cli.build_parser().parse_args(
            ["music", "corrupted.txt", "--extensions", " , "]
        )


def test_main_writes_corrupted_paths_and_prints_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    _write_valid_flac(music / "valid.flac")
    corrupted = _write_corrupted_flac(music / "corrupted.flac")
    output = tmp_path / "reports" / "corrupted.txt"

    exit_code = integrity_cli.main([str(music), str(output)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert output.read_text(encoding="utf-8").splitlines() == [str(corrupted.resolve())]
    assert captured.out == (
        f"破損: {corrupted.resolve()}: FLAC の MD5 が一致しません\n"
        f"検査: 2 件、破損: 1 件、出力: {output}\n"
    )
    assert captured.err == ""


def test_main_uses_default_output_path_when_omitted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    music = tmp_path / "music"
    music.mkdir()
    corrupted = _write_corrupted_flac(music / "corrupted.flac")
    expected = Path("output") / "corrupted" / "music.txt"

    exit_code = integrity_cli.main([str(music)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert (tmp_path / expected).read_text(encoding="utf-8").splitlines() == [
        str(corrupted.resolve())
    ]
    assert captured.out == (
        f"破損: {corrupted.resolve()}: FLAC の MD5 が一致しません\n"
        f"検査: 1 件、破損: 1 件、出力: {expected}\n"
    )
    assert captured.err == ""


def test_main_creates_empty_output_when_no_corruption(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    _write_valid_flac(music / "valid.flac")
    output = tmp_path / "corrupted.txt"

    exit_code = integrity_cli.main([str(music), str(output)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert output.read_bytes() == b""
    assert captured.out == f"検査: 1 件、破損: 0 件、出力: {output}\n"
    assert captured.err == ""


def test_main_applies_extension_filter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    _write_valid_flac(music / "valid.flac")
    _write_valid_wav(music / "truncated.wav")
    wav = music / "truncated.wav"
    wav.write_bytes(wav.read_bytes()[:100])
    output = tmp_path / "corrupted.txt"

    exit_code = integrity_cli.main([str(music), str(output), "--extensions", "flac"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert output.read_bytes() == b""
    assert captured.out == f"検査: 1 件、破損: 0 件、出力: {output}\n"
    assert captured.err == ""


def test_main_reports_target_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "corrupted.txt"

    exit_code = integrity_cli.main([str(tmp_path / "missing"), str(output)])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err.startswith("エラー: 対象フォルダが見つかりません")
    assert not output.exists()


def test_run_reports_os_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_check_directory(*_args: object, **_kwargs: object) -> None:
        message = "disk full"
        raise OSError(message)

    monkeypatch.setattr(integrity_cli, "check_directory", fake_check_directory)

    exit_code = integrity_cli.run(tmp_path, tmp_path / "corrupted.txt")

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == "エラー: disk full\n"
