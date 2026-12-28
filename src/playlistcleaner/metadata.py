import sys
from collections.abc import Sequence
from pathlib import Path

import taglib
from tqdm import tqdm

from playlistcleaner.models import Track
from playlistcleaner.playlist import path_for_playlist


def _uppercase_tags(tags: dict[str, list[str]]) -> dict[str, str]:
    """タグキーを大文字に統一し、同じキーでは最初の空でない値を使う。"""
    normalized: dict[str, str] = {}
    for key, values in tags.items():
        if not values:
            continue
        value = values[0]
        if value == "":
            continue
        normalized_key = key.upper()
        if normalized_key not in normalized:
            normalized[normalized_key] = value
    return normalized


def read_track(path: str | Path, playlist_path: Path) -> Track:
    """音声ファイルからタグを読み取り、プレイリストに記録するパスを付与する。"""
    source = Path(path)
    if not source.is_absolute():
        source = (playlist_path.parent / source).resolve(strict=True)

    with taglib.File(source, save_on_exit=False) as song:
        tags = _uppercase_tags(song.tags)

    return Track(path=path_for_playlist(source, playlist_path), tags=tags)


def read_tracks(
    paths: Sequence[str], playlist_path: Path, *, show_progress: bool = True
) -> list[Track]:
    """プレイリスト内の全曲のタグを読み取り、失敗した曲は空タグで続行する。"""
    tracks: list[Track] = []
    error_count = 0

    for path in tqdm(paths, desc="read music metadata", disable=not show_progress):
        try:
            tracks.append(read_track(path, playlist_path))
        except Exception as error:
            error_count += 1
            sys.stderr.write(f"警告: {path}: {error}\n")
            tracks.append(Track(path=path, tags={}))

    sys.stderr.write(f"読み取りエラー: {error_count} 件\n")
    return tracks
