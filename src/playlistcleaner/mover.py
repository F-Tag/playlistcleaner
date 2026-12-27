from dataclasses import dataclass
from pathlib import Path
from shutil import move

from playlistcleaner.playlist import (
    path_for_playlist,
    read_playlist_lines,
    write_playlist_lines,
)

PLAYLIST_SUFFIX = ".m3u8"


class MoveError(ValueError):
    """プレイリストの移動で発生するエラー。"""


class SourceDirectoryNotFoundError(MoveError):
    """元フォルダが見つからない。"""

    def __init__(self, source_dir: Path) -> None:
        super().__init__(f"元フォルダが見つかりません: {source_dir}")


class SourceIsNotDirectoryError(MoveError):
    """元フォルダがディレクトリではない。"""

    def __init__(self, source_dir: Path) -> None:
        super().__init__(f"元フォルダではありません: {source_dir}")


class DestinationIsNotDirectoryError(MoveError):
    """移動先がディレクトリではない。"""

    def __init__(self, dest_dir: Path) -> None:
        super().__init__(f"移動先がフォルダではありません: {dest_dir}")


class SameDirectoryError(MoveError):
    """移動元と移動先が同じフォルダ。"""

    def __init__(self) -> None:
        super().__init__("移動元と移動先が同じフォルダです")


@dataclass(frozen=True)
class MovedPlaylist:
    """移動したプレイリストの移動元と移動先。"""

    source: Path
    destination: Path


@dataclass(frozen=True)
class MissingReference:
    """参照先が見つからなかった相対パス。"""

    playlist: Path
    entry: str


@dataclass(frozen=True)
class MoveResult:
    """プレイリストの移動結果と警告。"""

    moved: tuple[MovedPlaylist, ...]
    warnings: tuple[MissingReference, ...]


def validate_directories(source_dir: Path, dest_dir: Path) -> None:
    """移動元と移動先のフォルダを検証する。"""
    if not source_dir.exists():
        raise SourceDirectoryNotFoundError(source_dir)
    if not source_dir.is_dir():
        raise SourceIsNotDirectoryError(source_dir)
    if dest_dir.exists() and not dest_dir.is_dir():
        raise DestinationIsNotDirectoryError(dest_dir)
    if source_dir.resolve() == dest_dir.resolve():
        raise SameDirectoryError


def list_playlists(source_dir: Path) -> list[Path]:
    """元フォルダ直下の M3U8 ファイルをファイル名順に返す。"""
    return sorted(
        path
        for path in source_dir.iterdir()
        if path.is_file() and path.suffix.lower() == PLAYLIST_SUFFIX
    )


def _unique_destination(dest_dir: Path, name: str, taken: set[Path]) -> Path:
    """既存ファイルや予定済みの移動先と衝突しない移動先パスを返す。"""
    candidate = dest_dir / name
    if not candidate.exists() and candidate not in taken:
        return candidate

    source_name = Path(name)
    index = 2
    while True:
        candidate = dest_dir / f"{source_name.stem}-{index}{source_name.suffix}"
        if not candidate.exists() and candidate not in taken:
            return candidate
        index += 1


def _is_url(entry: str) -> bool:
    return entry.lower().startswith(("http://", "https://"))


def _split_line_ending(line: str) -> tuple[str, str]:
    body = line.rstrip("\r\n")
    return body, line[len(body) :]


def rewrite_playlist_lines(
    playlist_path: Path,
    destination: Path,
    *,
    convert_absolute: bool = False,
) -> tuple[list[str], list[str]]:
    """行のパスを移動先からの相対パスへ書き換える。

    書き換えた行の一覧と、参照先が見つからなかった相対パスの一覧を返す。
    """
    new_lines: list[str] = []
    missing_entries: list[str] = []
    for line in read_playlist_lines(playlist_path):
        body, ending = _split_line_ending(line)
        entry = body.strip()
        if not entry or entry.startswith("#") or _is_url(entry):
            new_lines.append(line)
            continue

        entry_path = Path(entry)
        if entry_path.is_absolute():
            if not convert_absolute:
                new_lines.append(line)
                continue
            source = entry_path.resolve()
        else:
            source = (playlist_path.parent / entry_path).resolve()
            if not source.is_file():
                missing_entries.append(entry)

        new_entry = path_for_playlist(source, destination)
        new_lines.append(f"{new_entry}{ending}")
    return new_lines, missing_entries


def move_playlists(
    source_dir: Path,
    dest_dir: Path,
    *,
    convert_absolute: bool = False,
) -> MoveResult:
    """元フォルダ直下の M3U8 を移動先へ移し、記載されたパスを書き換える。"""
    validate_directories(source_dir, dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    taken: set[Path] = set()
    plans: list[tuple[Path, Path, list[str], list[str]]] = []
    for playlist_path in list_playlists(source_dir):
        destination = _unique_destination(dest_dir, playlist_path.name, taken)
        taken.add(destination)
        new_lines, missing_entries = rewrite_playlist_lines(
            playlist_path, destination, convert_absolute=convert_absolute
        )
        plans.append((playlist_path, destination, new_lines, missing_entries))

    moved: list[MovedPlaylist] = []
    warnings: list[MissingReference] = []
    for playlist_path, destination, new_lines, missing_entries in plans:
        move(playlist_path, destination)
        write_playlist_lines(destination, new_lines)
        moved.append(MovedPlaylist(source=playlist_path, destination=destination))
        warnings.extend(
            MissingReference(playlist=playlist_path, entry=entry)
            for entry in missing_entries
        )
    return MoveResult(moved=tuple(moved), warnings=tuple(warnings))
