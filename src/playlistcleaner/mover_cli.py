import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path

from playlistcleaner.mover import MoveError, move_playlists


def configure_output_encoding() -> None:
    """標準出力と標準エラーを UTF-8 で書き出せるようにする。"""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="playlist-mover",
        description="フォルダ直下の M3U8 プレイリストを移動し、記載されたパスを書き換えます。",
    )
    parser.add_argument(
        "source_dir", type=Path, help="M3U8 プレイリストがある元フォルダ"
    )
    parser.add_argument("dest_dir", type=Path, help="プレイリストの移動先フォルダ")
    parser.add_argument(
        "--convert-absolute",
        action="store_true",
        help="絶対パスの行も移動先からの相対パスに変換する",
    )
    return parser


def run(
    source_dir: Path,
    dest_dir: Path,
    *,
    convert_absolute: bool = False,
) -> int:
    """プレイリストを移動し、結果と警告を表示する。"""
    try:
        result = move_playlists(source_dir, dest_dir, convert_absolute=convert_absolute)
    except (MoveError, OSError) as error:
        sys.stderr.write(f"エラー: {error}\n")
        return 1

    if not result.moved:
        sys.stdout.write("移動対象の .m3u8 ファイルはありません。\n")
    for moved in result.moved:
        sys.stdout.write(f"{moved.source} -> {moved.destination}\n")
    for warning in result.warnings:
        sys.stderr.write(
            f"警告: {warning.playlist}: 参照先が見つかりません: {warning.entry}\n"
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    configure_output_encoding()
    args = build_parser().parse_args(argv)
    return run(
        args.source_dir,
        args.dest_dir,
        convert_absolute=args.convert_absolute,
    )
