import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path

from playlistcleaner.integrity import (
    DEFAULT_EXTENSIONS,
    IntegrityError,
    check_directory,
    default_output_path,
    normalize_extensions,
    write_path_list,
)


def configure_output_encoding() -> None:
    """標準出力と標準エラーを UTF-8 で書き出せるようにする。"""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


def parse_extensions(value: str) -> tuple[str, ...]:
    """カンマ区切りの拡張子を正規化する。"""
    extensions = normalize_extensions(value.split(","))
    if not extensions:
        message = "拡張子を1つ以上指定してください"
        raise argparse.ArgumentTypeError(message)
    return extensions


def parse_jobs(value: str) -> int:
    """並列数を正の整数として解釈する。"""
    try:
        jobs = int(value)
    except ValueError:
        message = "並列数は整数で指定してください"
        raise argparse.ArgumentTypeError(message) from None
    if jobs < 1:
        message = "並列数は 1 以上で指定してください"
        raise argparse.ArgumentTypeError(message)
    return jobs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audio-integrity-check",
        description=(
            "フォルダ内の音楽ファイルを検査し、破損したファイルのパス一覧を書き出します。"
        ),
    )
    parser.add_argument(
        "target_dir",
        type=Path,
        help="検査する音楽フォルダ（サブフォルダも対象）",
    )
    parser.add_argument(
        "output_file",
        type=Path,
        nargs="?",
        default=None,
        help=(
            "破損したファイルのパス一覧を書き出すファイル"
            "（省略時は output/corrupted/<対象フォルダ名>.txt）"
        ),
    )
    parser.add_argument(
        "--extensions",
        type=parse_extensions,
        default=DEFAULT_EXTENSIONS,
        metavar="EXT1,EXT2",
        help=(
            "検査する拡張子をカンマ区切りで指定する"
            f"（既定: {','.join(DEFAULT_EXTENSIONS)}）"
        ),
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=parse_jobs,
        default=None,
        metavar="N",
        help="並列で検査するワーカー数（省略時は CPU コア数）",
    )
    return parser


def run(
    target_dir: Path,
    output_file: Path | None = None,
    *,
    extensions: Sequence[str] = DEFAULT_EXTENSIONS,
    jobs: int | None = None,
    show_progress: bool = False,
) -> int:
    """音楽ファイルを検査し、破損したファイルのパス一覧を書き出す。"""
    try:
        destination = (
            output_file if output_file is not None else default_output_path(target_dir)
        )
        result = check_directory(
            target_dir,
            extensions=extensions,
            jobs=jobs,
            show_progress=show_progress,
        )
        write_path_list(
            destination,
            (failure.path for failure in result.corrupted),
        )
    except (IntegrityError, OSError) as error:
        sys.stderr.write(f"エラー: {error}\n")
        return 1

    for failure in result.corrupted:
        sys.stdout.write(f"破損: {failure.path}: {failure.reason}\n")
    sys.stdout.write(
        f"検査: {result.checked} 件、破損: {len(result.corrupted)} 件、"
        f"出力: {destination}\n"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    configure_output_encoding()
    args = build_parser().parse_args(argv)
    return run(
        args.target_dir,
        args.output_file,
        extensions=args.extensions,
        jobs=args.jobs,
        show_progress=sys.stderr.isatty(),
    )
