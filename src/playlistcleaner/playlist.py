from collections.abc import Iterable
from os.path import relpath
from pathlib import Path
from shutil import move

import pandas as pd

FIXED_REPORT_COLUMNS = (
    "TITLE",
    "ARTIST",
    "ALBUM",
    "DATE",
    "flag",
    "trans_title",
    "base_title",
    "title_group",
)
INTERNAL_REPORT_COLUMNS = ("path", "is_live", "is_remaster")
DEFAULT_OUTPUT_DIR = Path("output")


def path_for_playlist(source: str | Path, playlist_path: Path) -> str:
    """プレイリストに記録するパスを返す。

    相対パスを計算できる場合は相対パス、計算できない場合は絶対パスを返す。
    """
    try:
        return relpath(source, playlist_path.parent)
    except ValueError:
        # Windows ではドライブが異なると relpath が ValueError を送出する。
        # Unix では異なるマウント間でも相対パスを計算できるため、通常はここに来ない。
        return str(source)


def read_playlist_lines(path: Path) -> list[str]:
    """M3U8 ファイルの行を改行付きで読み取る。

    先頭の BOM は取り除き、改行コードは読み取ったまま保持する。
    """
    with path.open(encoding="utf-8-sig", newline="") as file:
        return file.readlines()


def write_playlist_lines(path: Path, lines: Iterable[str]) -> None:
    """M3U8 ファイルへ行をそのまま書き出す。"""
    with path.open("w", encoding="utf-8", newline="") as file:
        file.writelines(lines)


def read_playlist(path: Path) -> list[str]:
    """M3U8 ファイルからコメント行と空行を除いた曲パスを読み取る。"""
    entries = [line.strip() for line in read_playlist_lines(path)]
    return [entry for entry in entries if entry and not entry.startswith("#")]


def report_columns(df: pd.DataFrame) -> list[str]:
    """レポート出力用の列順を返す。"""
    excluded = set(FIXED_REPORT_COLUMNS) | set(INTERNAL_REPORT_COLUMNS) | {"date_key"}
    other_columns = sorted(
        str(column) for column in df.columns if column not in excluded
    )
    return [*FIXED_REPORT_COLUMNS, *other_columns, *INTERNAL_REPORT_COLUMNS]


def write_report(
    df: pd.DataFrame, playlist_path: Path, output_dir: Path = DEFAULT_OUTPUT_DIR
) -> Path:
    """判定結果の TSV を出力する。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / f"{playlist_path.stem}.tsv"
    ordered = df[report_columns(df)].sort_values(["title_group", "flag"], kind="stable")
    ordered.to_csv(report_path, sep="\t", index=False)
    return report_path


def archive_playlist(playlist_path: Path) -> Path:
    """元のプレイリストを OLD_ 付きの名前へ移動する。"""
    archived_path = playlist_path.with_name(f"OLD_{playlist_path.name}")
    move(playlist_path, archived_path)
    return archived_path


def write_playlist(df: pd.DataFrame, playlist_path: Path) -> None:
    """残す曲だけを元のプレイリストへ書き込む。"""
    paths = df.sort_index().loc[~df["flag"], "path"].tolist()
    write_playlist_lines(playlist_path, (f"{path}\n" for path in paths))


def save_results(
    df: pd.DataFrame,
    playlist_path: Path,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> Path:
    """レポート出力、元プレイリストの退避、新プレイリストの書き込みを行う。"""
    report_path = write_report(df, playlist_path, output_dir=output_dir)
    archive_playlist(playlist_path)
    write_playlist(df, playlist_path)
    return report_path
