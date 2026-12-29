import argparse
from collections.abc import Sequence
from pathlib import Path

from playlistcleaner.console import configure_output_encoding
from playlistcleaner.metadata import read_tracks
from playlistcleaner.playlist import DEFAULT_OUTPUT_DIR, read_playlist, save_results
from playlistcleaner.processing import deduplicate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="playlistcleaner",
        description="M3U8 プレイリストから重複している曲を整理します。",
    )
    parser.add_argument("playlist", type=Path, help="整理する M3U8 プレイリスト")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="判定結果のレポートだけを出力し、プレイリストを変更しない",
    )
    return parser


def run(
    playlist: Path,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    dry_run: bool = False,
) -> Path:
    """プレイリストを読み込み、重複を除外して保存する。"""
    entries = read_playlist(playlist)
    tracks = read_tracks(entries, playlist)
    df = deduplicate(tracks)
    return save_results(df, playlist, output_dir=output_dir, dry_run=dry_run)


def main(argv: Sequence[str] | None = None) -> None:
    configure_output_encoding()
    args = build_parser().parse_args(argv)
    run(args.playlist, dry_run=args.dry_run)
