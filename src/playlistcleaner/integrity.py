from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np
import soundfile as sf
from numpy.typing import NDArray
from tqdm import tqdm

BLOCK_FRAMES = 65536
FLAC_MD5_BIT_DEPTHS = frozenset({16, 24, 32})
SOUNDFILE_EXTENSIONS = frozenset(
    {
        ".aif",
        ".aiff",
        ".flac",
        ".mp3",
        ".oga",
        ".ogg",
        ".opus",
        ".wav",
    }
)
DEFAULT_EXTENSIONS = (
    ".aac",
    ".aif",
    ".aiff",
    ".flac",
    ".m4a",
    ".mp3",
    ".oga",
    ".ogg",
    ".opus",
    ".wav",
)
DEFAULT_OUTPUT_DIR = Path("output") / "corrupted"
ESTIMATED_DURATION_FORMATS = frozenset({"aac", "loas"})


class IntegrityError(ValueError):
    """音楽ファイルの破損検査で発生するエラー。"""


class TargetDirectoryNotFoundError(IntegrityError):
    """検査対象のフォルダが見つからない。"""

    def __init__(self, target_dir: Path) -> None:
        super().__init__(f"対象フォルダが見つかりません: {target_dir}")


class TargetIsNotDirectoryError(IntegrityError):
    """検査対象がフォルダではない。"""

    def __init__(self, target_dir: Path) -> None:
        super().__init__(f"対象フォルダではありません: {target_dir}")


class InvalidJobsError(IntegrityError):
    """並列数が 1 未満、または不正。"""

    def __init__(self, jobs: int) -> None:
        super().__init__(f"並列数は 1 以上で指定してください: {jobs}")


@dataclass(frozen=True)
class IntegrityFailure:
    """破損を検出したファイルと理由。"""

    path: Path
    reason: str


@dataclass(frozen=True)
class IntegrityResult:
    """破損検査の結果。"""

    checked: int
    corrupted: tuple[IntegrityFailure, ...]


@dataclass(frozen=True)
class FlacStreamInfo:
    """FLAC の STREAMINFO から取り出した検査用の情報。"""

    bits_per_sample: int
    md5_signature: bytes


def normalize_extensions(extensions: Iterable[str]) -> tuple[str, ...]:
    """拡張子を小文字のドット付き形式にそろえ、重複を除く。"""
    normalized: list[str] = []
    for extension in extensions:
        ext = extension.strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = f".{ext}"
        if ext not in normalized:
            normalized.append(ext)
    return tuple(normalized)


def validate_target_directory(target_dir: Path) -> None:
    """検査対象のフォルダを検証する。"""
    if not target_dir.exists():
        raise TargetDirectoryNotFoundError(target_dir)
    if not target_dir.is_dir():
        raise TargetIsNotDirectoryError(target_dir)


def list_audio_files(
    target_dir: Path, extensions: Iterable[str] = DEFAULT_EXTENSIONS
) -> list[Path]:
    """対象フォルダ以下の音声ファイルを絶対パスの昇順で返す。"""
    allowed = set(normalize_extensions(extensions))
    return sorted(
        path.resolve()
        for path in target_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in allowed
    )


def resolve_job_count(jobs: int | None) -> int:
    """並列数を返す。None なら CPU コア数を使う。"""
    if jobs is None:
        return os.cpu_count() or 1
    if jobs < 1:
        raise InvalidJobsError(jobs)
    return jobs


def default_output_path(target_dir: Path) -> Path:
    """出力ファイルを省略したときの出力先を返す。"""
    folder_name = target_dir.resolve().name or "root"
    return DEFAULT_OUTPUT_DIR / f"{folder_name}.txt"


def _read_flac_streaminfo(path: Path) -> FlacStreamInfo | None:
    with path.open("rb") as file:
        if file.read(4) != b"fLaC":
            return None
        header = file.read(4)
        if len(header) != 4:
            return None
        block_type = header[0] & 0x7F
        length = int.from_bytes(header[1:4], "big")
        if block_type != 0 or length != 34:
            return None
        data = file.read(34)
    if len(data) != 34:
        return None
    packed = int.from_bytes(data[10:18], "big")
    bits_per_sample = ((packed >> 36) & 0x1F) + 1
    return FlacStreamInfo(
        bits_per_sample=bits_per_sample,
        md5_signature=data[18:34],
    )


def _check_riff_container(path: Path) -> str | None:
    file_size = path.stat().st_size
    with path.open("rb") as file:
        header = file.read(12)
    if len(header) < 12:
        return "WAV ヘッダーが途中で切れています"
    if header[:4] == b"RF64":
        return None
    if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        return "WAV ヘッダーが不正です"
    declared_size = int.from_bytes(header[4:8], "little")
    if declared_size != 0xFFFFFFFF and declared_size + 8 > file_size:
        return "RIFF サイズがファイルサイズを超えています"
    return None


def _check_form_container(path: Path) -> str | None:
    file_size = path.stat().st_size
    with path.open("rb") as file:
        header = file.read(12)
    if len(header) < 12:
        return "AIFF ヘッダーが途中で切れています"
    if header[:4] != b"FORM" or header[8:12] not in (b"AIFF", b"AIFC"):
        return "AIFF ヘッダーが不正です"
    declared_size = int.from_bytes(header[4:8], "big")
    if declared_size != 0xFFFFFFFF and declared_size + 8 > file_size:
        return "FORM サイズがファイルサイズを超えています"
    return None


def _should_verify_flac_md5(info: FlacStreamInfo | None) -> bool:
    return (
        info is not None
        and info.bits_per_sample in FLAC_MD5_BIT_DEPTHS
        and any(info.md5_signature)
    )


def _flac_pcm_bytes(samples: NDArray[np.int32], bits_per_sample: int) -> bytes:
    """FLAC の MD5 計算に使うリトルエンディアンの PCM バイト列を返す。"""
    byte_count = bits_per_sample // 8
    shift = 32 - bits_per_sample
    values = samples.astype(np.int32, copy=False) >> shift
    little_endian = values.astype("<i4", copy=False)
    return little_endian.view(np.uint8).reshape(-1, 4)[:, :byte_count].tobytes()


def _check_with_soundfile(
    path: Path, flac_info: FlacStreamInfo | None = None
) -> str | None:
    hasher = (
        hashlib.md5(usedforsecurity=False)
        if _should_verify_flac_md5(flac_info)
        else None
    )
    try:
        with sf.SoundFile(path) as audio:
            expected_frames = int(audio.frames)
            total_frames = 0
            while True:
                block = audio.read(
                    BLOCK_FRAMES,
                    dtype="int32" if hasher is not None else "int16",
                    always_2d=True,
                )
                frame_count = len(block)
                if frame_count == 0:
                    break
                total_frames += frame_count
                if hasher is not None and flac_info is not None:
                    hasher.update(_flac_pcm_bytes(block, flac_info.bits_per_sample))
    except (sf.SoundFileError, OSError) as error:
        return f"デコードに失敗しました: {error}"
    if expected_frames > 0 and total_frames != expected_frames:
        return (
            "読み取れたフレーム数がヘッダーの宣言と一致しません"
            f"（{total_frames}/{expected_frames}）"
        )
    if (
        hasher is not None
        and flac_info is not None
        and hasher.digest() != flac_info.md5_signature
    ):
        return "FLAC の MD5 が一致しません"
    return None


def _expected_samples(stream: av.audio.stream.AudioStream) -> int | None:
    time_base = stream.time_base
    duration = stream.duration
    sample_rate = stream.codec_context.sample_rate
    if time_base is None or duration is None or not sample_rate:
        return None
    return round(float(duration * time_base * sample_rate))


def _check_with_av(path: Path) -> str | None:
    try:
        with av.open(str(path), options={"err_detect": "explode"}) as container:
            format_name = container.format.name
            streams = container.streams.audio
            if not streams:
                return "音声ストリームが見つかりません"
            stream = streams[0]
            expected_samples = _expected_samples(stream)
            total_samples = 0
            for frame in container.decode(audio=0):
                total_samples += frame.samples
    except (av.FFmpegError, OSError) as error:
        return f"デコードに失敗しました: {error}"
    verify_sample_count = format_name not in ESTIMATED_DURATION_FORMATS
    if (
        verify_sample_count
        and expected_samples is not None
        and total_samples != expected_samples
    ):
        return (
            "読み取れたサンプル数がヘッダーの宣言と一致しません"
            f"（{total_samples}/{expected_samples}）"
        )
    return None


def check_file(path: Path) -> str | None:
    """音声ファイルを検査し、破損していれば理由を、正常なら None を返す。"""
    suffix = path.suffix.lower()
    try:
        flac_info = _read_flac_streaminfo(path)
        if flac_info is not None:
            return _check_with_soundfile(path, flac_info)
        if suffix not in SOUNDFILE_EXTENSIONS:
            return _check_with_av(path)
        container_error: str | None = None
        if suffix == ".wav":
            container_error = _check_riff_container(path)
        elif suffix in {".aif", ".aiff"}:
            container_error = _check_form_container(path)
        if container_error is not None:
            return container_error
        return _check_with_soundfile(path)
    except OSError as error:
        return f"ファイルを読み込めません: {error}"


def _check_files(files: list[Path], workers: int) -> Iterator[tuple[Path, str | None]]:
    if workers == 1 or len(files) <= 1:
        for path in files:
            yield path, check_file(path)
        return
    max_workers = min(workers, len(files))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        yield from zip(files, executor.map(check_file, files), strict=True)


def check_directory(
    target_dir: Path,
    *,
    extensions: Iterable[str] = DEFAULT_EXTENSIONS,
    jobs: int | None = None,
    show_progress: bool = False,
) -> IntegrityResult:
    """対象フォルダ以下の音声ファイルを検査する。"""
    validate_target_directory(target_dir)
    workers = resolve_job_count(jobs)
    files = list_audio_files(target_dir, extensions)
    corrupted: list[IntegrityFailure] = []
    for path, reason in tqdm(
        _check_files(files, workers),
        total=len(files),
        desc="check audio integrity",
        disable=not show_progress,
    ):
        if reason is not None:
            corrupted.append(IntegrityFailure(path=path, reason=reason))
    return IntegrityResult(checked=len(files), corrupted=tuple(corrupted))


def write_path_list(output_file: Path, paths: Iterable[Path]) -> None:
    """パス一覧を UTF-8・LF 改行で出力ファイルへ書き出す。"""
    output_file.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=output_file.parent,
        prefix=f".{output_file.name}.",
        suffix=".tmp",
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
            file.writelines(f"{path}\n" for path in paths)
        temp_path.replace(output_file)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
