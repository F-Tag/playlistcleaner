from __future__ import annotations

import base64
import os
import threading
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import av
import numpy as np
import pytest
import soundfile as sf
from numpy.typing import NDArray

from playlistcleaner import integrity
from playlistcleaner.integrity import (
    IntegrityFailure,
    InvalidJobsError,
    TargetDirectoryNotFoundError,
    TargetIsNotDirectoryError,
    check_directory,
    check_file,
    default_output_path,
    list_audio_files,
    normalize_extensions,
    resolve_job_count,
    write_path_list,
)

SAMPLE_RATE = 44100
FRAME_COUNT = 4410


def _stereo_samples(frame_count: int = FRAME_COUNT) -> NDArray[np.int16]:
    t = np.arange(frame_count, dtype=np.float64) / SAMPLE_RATE
    tone = (np.sin(2 * np.pi * 440 * t) * 0.4 * 32767).astype(np.int16)
    right = (tone // 2).astype(np.int16)
    return np.column_stack([tone, right])


def _write_audio(path: Path, *, format_name: str, subtype: str) -> Path:
    sf.write(path, _stereo_samples(), SAMPLE_RATE, format=format_name, subtype=subtype)
    return path


def _write_av_audio(
    path: Path,
    *,
    codec: str,
    format_name: str | None = None,
    frame_count: int = FRAME_COUNT,
) -> Path:
    samples = _stereo_samples(frame_count)
    if format_name is None:
        container = av.open(str(path), "w")
    else:
        container = av.open(str(path), "w", format=format_name)
    with container:
        stream = cast(
            av.audio.stream.AudioStream,
            container.add_stream(codec, rate=SAMPLE_RATE),
        )
        stream.codec_context.layout = "stereo"
        stream.codec_context.sample_rate = SAMPLE_RATE
        if codec == "alac":
            stream.codec_context.format = "s16p"
        frame = av.AudioFrame.from_ndarray(
            samples.T.reshape(1, -1),
            format="s16",
            layout="stereo",
        )
        frame.sample_rate = SAMPLE_RATE
        frame.pts = 0
        frame.time_base = Fraction(1, SAMPLE_RATE)
        packets = stream.encode(frame)
        packets += stream.encode(None)
        for packet in packets:
            container.mux(packet)
    return path


def _write_m4a(path: Path) -> Path:
    return _write_av_audio(path, codec="aac")


def _corrupt_md5(source: Path, destination: Path) -> Path:
    data = bytearray(source.read_bytes())
    data[26] ^= 0xFF  # FLAC の STREAMINFO にある MD5 署名の先頭バイト
    destination.write_bytes(data)
    return destination


@pytest.mark.parametrize(
    ("suffix", "format_name", "subtype"),
    [
        (".flac", "FLAC", "PCM_16"),
        (".flac", "FLAC", "PCM_24"),
        (".wav", "WAV", "PCM_16"),
        (".aiff", "AIFF", "PCM_16"),
        (".ogg", "OGG", "VORBIS"),
        (".mp3", "MP3", "MPEG_LAYER_III"),
    ],
)
def test_check_file_accepts_valid_audio(
    tmp_path: Path,
    suffix: str,
    format_name: str,
    subtype: str,
) -> None:
    path = _write_audio(
        tmp_path / f"tone{suffix}",
        format_name=format_name,
        subtype=subtype,
    )

    assert check_file(path) is None


def test_check_file_accepts_valid_m4a(tmp_path: Path) -> None:
    path = _write_m4a(tmp_path / "tone.m4a")

    assert check_file(path) is None


def test_check_file_accepts_valid_alac_m4a(tmp_path: Path) -> None:
    path = _write_av_audio(tmp_path / "tone.m4a", codec="alac")

    assert check_file(path) is None


def test_check_file_detects_truncated_alac_m4a(tmp_path: Path) -> None:
    path = _write_av_audio(tmp_path / "tone.m4a", codec="alac")
    truncated = tmp_path / "truncated.m4a"
    truncated.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

    reason = check_file(truncated)

    assert reason is not None
    assert reason.startswith("デコードに失敗しました")


def test_check_file_detects_truncated_m4a(tmp_path: Path) -> None:
    path = _write_m4a(tmp_path / "tone.m4a")
    truncated = tmp_path / "truncated.m4a"
    truncated.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

    reason = check_file(truncated)

    assert reason is not None
    assert reason.startswith("デコードに失敗しました")


@pytest.mark.parametrize("frame_count", [4410, 22050, 44100])
def test_check_file_accepts_valid_aac(tmp_path: Path, frame_count: int) -> None:
    path = _write_av_audio(
        tmp_path / "tone.aac",
        codec="aac",
        format_name="adts",
        frame_count=frame_count,
    )

    assert check_file(path) is None


def test_check_file_detects_truncated_aac(tmp_path: Path) -> None:
    path = _write_av_audio(
        tmp_path / "tone.aac",
        codec="aac",
        format_name="adts",
    )
    truncated = tmp_path / "truncated.aac"
    truncated.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

    reason = check_file(truncated)

    assert reason is not None
    assert reason.startswith("デコードに失敗しました")


@pytest.mark.parametrize("suffix", [".flac", ".mp3", ".m4a"])
def test_check_file_detects_flac_md5_mismatch_regardless_of_extension(
    tmp_path: Path, suffix: str
) -> None:
    source = _write_audio(
        tmp_path / "source.flac",
        format_name="FLAC",
        subtype="PCM_16",
    )
    corrupted = _corrupt_md5(source, tmp_path / f"corrupted{suffix}")

    assert check_file(corrupted) == "FLAC の MD5 が一致しません"


@pytest.mark.parametrize(
    ("suffix", "format_name", "subtype", "expected_reason"),
    [
        (".flac", "FLAC", "PCM_16", "デコードに失敗"),
        (".ogg", "OGG", "VORBIS", "デコードに失敗"),
        (".mp3", "MP3", "MPEG_LAYER_III", "フレーム数"),
        (".wav", "WAV", "PCM_16", "RIFF サイズ"),
        (".aiff", "AIFF", "PCM_16", "FORM サイズ"),
    ],
)
def test_check_file_detects_truncated_audio(
    tmp_path: Path,
    suffix: str,
    format_name: str,
    subtype: str,
    expected_reason: str,
) -> None:
    path = _write_audio(
        tmp_path / f"full{suffix}",
        format_name=format_name,
        subtype=subtype,
    )
    truncated = tmp_path / f"truncated{suffix}"
    truncated.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

    reason = check_file(truncated)

    assert reason is not None
    assert expected_reason in reason


@pytest.mark.parametrize("subtype", ["PCM_16", "PCM_24"])
def test_check_file_detects_flac_md5_mismatch(tmp_path: Path, subtype: str) -> None:
    source = _write_audio(
        tmp_path / "source.flac",
        format_name="FLAC",
        subtype=subtype,
    )
    corrupted = _corrupt_md5(source, tmp_path / "corrupted.flac")

    assert check_file(corrupted) == "FLAC の MD5 が一致しません"


def test_check_file_accepts_flac_without_md5(tmp_path: Path) -> None:
    source = _write_audio(
        tmp_path / "source.flac",
        format_name="FLAC",
        subtype="PCM_16",
    )
    data = bytearray(source.read_bytes())
    data[26:42] = b"\x00" * 16
    path = tmp_path / "no_md5.flac"
    path.write_bytes(data)

    assert check_file(path) is None


def test_check_file_detects_av_sample_count_mismatch(tmp_path: Path) -> None:
    source = _write_audio(
        tmp_path / "source.mp3",
        format_name="MP3",
        subtype="MPEG_LAYER_III",
    )
    truncated = tmp_path / "truncated.bin"
    truncated.write_bytes(source.read_bytes()[: source.stat().st_size // 2])

    reason = check_file(truncated)

    assert reason is not None
    assert "サンプル数" in reason


@pytest.mark.parametrize("suffix", [".flac", ".mp3", ".m4a"])
def test_check_file_rejects_non_audio(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"broken{suffix}"
    path.write_bytes(b"not audio at all")

    reason = check_file(path)

    assert reason is not None
    assert reason.startswith("デコードに失敗しました")


def test_check_file_rejects_file_without_audio_stream(tmp_path: Path) -> None:
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
        "+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    path = tmp_path / "image.bin"
    path.write_bytes(png)

    assert check_file(path) == "音声ストリームが見つかりません"


def test_expected_samples_returns_none_without_duration() -> None:
    stream = SimpleNamespace(
        time_base=None,
        duration=None,
        codec_context=SimpleNamespace(sample_rate=SAMPLE_RATE),
    )

    assert (
        integrity._expected_samples(cast(av.audio.stream.AudioStream, stream)) is None
    )


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"short", "WAV ヘッダーが途中で切れています"),
        (b"not a wav file at all", "WAV ヘッダーが不正です"),
    ],
)
def test_check_file_validates_wav_header(
    tmp_path: Path, content: bytes, expected: str
) -> None:
    path = tmp_path / "broken.wav"
    path.write_bytes(content)

    assert check_file(path) == expected


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"short", "AIFF ヘッダーが途中で切れています"),
        (b"not an aiff file!!!!", "AIFF ヘッダーが不正です"),
    ],
)
def test_check_file_validates_aiff_header(
    tmp_path: Path, content: bytes, expected: str
) -> None:
    path = tmp_path / "broken.aiff"
    path.write_bytes(content)

    assert check_file(path) == expected


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("rf64.wav", b"RF64\xff\xff\xff\xffWAVE"),
        ("large_size.wav", b"RIFF\xff\xff\xff\xffWAVE"),
        ("large_size.aiff", b"FORM\xff\xff\xff\xffAIFF"),
    ],
)
def test_check_file_falls_back_to_decode_for_large_container_sizes(
    tmp_path: Path, name: str, content: bytes
) -> None:
    path = tmp_path / name
    path.write_bytes(content)

    reason = check_file(path)

    assert reason is not None
    assert reason.startswith("デコードに失敗しました")


@pytest.mark.parametrize("suffix", [".wav", ".flac", ".m4a"])
def test_check_file_reports_unreadable_container(tmp_path: Path, suffix: str) -> None:
    reason = check_file(tmp_path / f"missing{suffix}")

    assert reason is not None
    assert reason.startswith("ファイルを読み込めません")


@pytest.mark.parametrize(
    "content",
    [
        b"fLaC",
        b"fLaC\x81\x00\x00\x22" + b"\x00" * 34,
        b"fLaC\x80\x00\x00\x10" + b"\x00" * 16,
        b"fLaC\x80\x00\x00\x22" + b"\x00" * 10,
    ],
)
def test_check_file_rejects_malformed_flac_header(
    tmp_path: Path, content: bytes
) -> None:
    path = tmp_path / "broken.flac"
    path.write_bytes(content)

    reason = check_file(path)

    assert reason is not None
    assert reason.startswith("デコードに失敗しました")


def test_normalize_extensions_normalizes_case_dots_and_duplicates() -> None:
    assert normalize_extensions([" MP3 ", ".flac", "mp3", ""]) == (".mp3", ".flac")


def test_default_output_path_uses_target_folder_name(tmp_path: Path) -> None:
    target = tmp_path / "music"

    assert default_output_path(target) == Path("output") / "corrupted" / "music.txt"


def test_default_output_path_falls_back_for_root() -> None:
    root = Path(Path.cwd().anchor)

    assert default_output_path(root) == Path("output") / "corrupted" / "root.txt"


def test_list_audio_files_is_recursive_and_sorted(tmp_path: Path) -> None:
    music = tmp_path / "music"
    nested = music / "nested"
    nested.mkdir(parents=True)
    upper = music / "a.flac"
    upper.write_bytes(b"x")
    lower = nested / "b.MP3"
    lower.write_bytes(b"x")
    ignored = music / "note.txt"
    ignored.write_text("x", encoding="utf-8")

    assert list_audio_files(music, extensions=("flac", "mp3")) == [
        upper.resolve(),
        lower.resolve(),
    ]


def test_check_directory_finds_corrupted_files_recursively(tmp_path: Path) -> None:
    music = tmp_path / "music"
    nested = music / "nested"
    nested.mkdir(parents=True)
    _write_audio(music / "a.flac", format_name="FLAC", subtype="PCM_16")
    _write_audio(nested / "B.MP3", format_name="MP3", subtype="MPEG_LAYER_III")
    source = _write_audio(
        nested / "source.flac",
        format_name="FLAC",
        subtype="PCM_16",
    )
    corrupted = _corrupt_md5(source, nested / "corrupted.flac")
    source.unlink()
    (nested / "note.txt").write_text("x", encoding="utf-8")

    result = check_directory(music, extensions=(".flac", "mp3"))

    assert result.checked == 3
    assert result.corrupted == (
        IntegrityFailure(path=corrupted.resolve(), reason="FLAC の MD5 が一致しません"),
    )


def test_check_directory_filters_by_extensions(tmp_path: Path) -> None:
    music = tmp_path / "music"
    music.mkdir()
    source = _write_audio(
        music / "corrupted.flac",
        format_name="FLAC",
        subtype="PCM_16",
    )
    _corrupt_md5(source, music / "corrupted.flac")
    _write_audio(music / "valid.mp3", format_name="MP3", subtype="MPEG_LAYER_III")

    result = check_directory(music, extensions=("mp3",))

    assert result.checked == 1
    assert result.corrupted == ()


def test_check_directory_returns_empty_result_for_no_matching_files(
    tmp_path: Path,
) -> None:
    music = tmp_path / "music"
    music.mkdir()

    result = check_directory(music, show_progress=True)

    assert result.checked == 0
    assert result.corrupted == ()


def test_check_directory_runs_checks_concurrently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    for name in ("a.flac", "b.flac"):
        (music / name).write_bytes(b"x")
    barrier = threading.Barrier(2, timeout=5)

    def fake_check_file(_path: Path) -> str | None:
        barrier.wait()
        return None

    monkeypatch.setattr(integrity, "check_file", fake_check_file)

    result = check_directory(music, jobs=2)

    assert result.checked == 2
    assert result.corrupted == ()


def test_check_directory_runs_with_multiple_workers(tmp_path: Path) -> None:
    music = tmp_path / "music"
    nested = music / "nested"
    nested.mkdir(parents=True)
    _write_audio(music / "a.flac", format_name="FLAC", subtype="PCM_16")
    _write_audio(nested / "b.flac", format_name="FLAC", subtype="PCM_16")
    source = _write_audio(
        nested / "source.flac",
        format_name="FLAC",
        subtype="PCM_16",
    )
    corrupted = _corrupt_md5(source, nested / "corrupted.flac")
    source.unlink()

    result = check_directory(music, jobs=2)

    assert result.checked == 3
    assert result.corrupted == (
        IntegrityFailure(path=corrupted.resolve(), reason="FLAC の MD5 が一致しません"),
    )


def test_check_directory_rejects_invalid_jobs(tmp_path: Path) -> None:
    music = tmp_path / "music"
    music.mkdir()

    with pytest.raises(InvalidJobsError, match="並列数は 1 以上"):
        check_directory(music, jobs=0)


def test_resolve_job_count_uses_explicit_value() -> None:
    assert resolve_job_count(3) == 3


def test_resolve_job_count_uses_cpu_count_when_omitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 4)

    assert resolve_job_count(None) == 4


def test_resolve_job_count_falls_back_when_cpu_count_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: None)

    assert resolve_job_count(None) == 1


def test_check_directory_rejects_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(
        TargetDirectoryNotFoundError, match="対象フォルダが見つかりません"
    ):
        check_directory(tmp_path / "missing")


def test_check_directory_rejects_file(tmp_path: Path) -> None:
    target = tmp_path / "music.txt"
    target.write_text("x", encoding="utf-8")

    with pytest.raises(TargetIsNotDirectoryError, match="対象フォルダではありません"):
        check_directory(target)


def test_write_path_list_creates_parent_and_writes_paths(tmp_path: Path) -> None:
    output = tmp_path / "reports" / "corrupted.txt"
    paths = [tmp_path / "日本語.flac", tmp_path / "b.mp3"]

    write_path_list(output, paths)

    assert output.read_text(encoding="utf-8").splitlines() == [str(p) for p in paths]
    assert output.read_bytes().endswith(b"\n")
    assert b"\r\n" not in output.read_bytes()


def test_write_path_list_creates_empty_file_for_no_paths(tmp_path: Path) -> None:
    output = tmp_path / "corrupted.txt"
    output.write_text("old\n", encoding="utf-8")

    write_path_list(output, [])

    assert output.read_bytes() == b""


def test_write_path_list_cleans_up_temp_file_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "corrupted.txt"

    def fake_replace(_self: Path, _target: Path) -> Path:
        message = "replace failed"
        raise OSError(message)

    monkeypatch.setattr(Path, "replace", fake_replace)

    with pytest.raises(OSError, match="replace failed"):
        write_path_list(output, [tmp_path / "a.flac"])

    assert list(tmp_path.iterdir()) == []
