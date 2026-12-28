import secrets
import stat
from collections.abc import Iterable
from datetime import datetime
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


def _now() -> datetime:
    return datetime.now()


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
    UTF-8 として読めない場合は CP932 で読み直す。
    """
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            return file.readlines()
    except UnicodeDecodeError:
        with path.open(encoding="cp932", newline="") as file:
            return file.readlines()


def write_playlist_lines(
    path: Path, lines: Iterable[str], *, encoding: str = "utf-8"
) -> None:
    """M3U8 ファイルへ行をそのまま書き出す。"""
    with path.open("w", encoding=encoding, newline="") as file:
        if encoding == "utf-8-sig":
            # 空の入力でも BOM を書き出すため、空文字を1回書き込む。
            file.write("")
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


def _write_report_file(df: pd.DataFrame, path: Path) -> None:
    ordered = df[report_columns(df)].sort_values(["title_group", "flag"], kind="stable")
    ordered.to_csv(path, sep="\t", index=False)


def write_report(
    df: pd.DataFrame, playlist_path: Path, output_dir: Path = DEFAULT_OUTPUT_DIR
) -> Path:
    """判定結果の TSV を出力する。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / f"{playlist_path.stem}.tsv"
    _write_report_file(df, report_path)
    return report_path


def archive_playlist(playlist_path: Path) -> Path:
    """元のプレイリストをタイムスタンプ付きの OLD_ 名へ移動する。"""
    timestamp = _now().strftime("%Y%m%d-%H%M%S")
    archived_path = playlist_path.with_name(
        f"OLD_{playlist_path.stem}_{timestamp}{playlist_path.suffix}"
    )
    number = 2
    while archived_path.exists():
        archived_path = playlist_path.with_name(
            f"OLD_{playlist_path.stem}_{timestamp}-{number}{playlist_path.suffix}"
        )
        number += 1

    move(playlist_path, archived_path)
    return archived_path


def write_playlist(df: pd.DataFrame, playlist_path: Path) -> None:
    """残す曲だけを元のプレイリストへ UTF-8 BOM 付きで書き込む。"""
    paths = df.sort_index().loc[~df["flag"], "path"].tolist()
    write_playlist_lines(
        playlist_path,
        (f"{path}\n" for path in paths),
        encoding="utf-8-sig",
    )


def _temporary_path(directory: Path, target_name: str) -> Path:
    while True:
        temp_path = directory / f".{target_name}.{secrets.token_hex(8)}.tmp"
        try:
            with temp_path.open("x"):
                return temp_path
        except FileExistsError:
            continue


def _existing_mode(path: Path) -> int | None:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return None


def _replace_file(source: Path, target: Path, mode: int | None) -> None:
    if mode is not None:
        source.chmod(mode)
    source.replace(target)


def save_results(
    df: pd.DataFrame,
    playlist_path: Path,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    dry_run: bool = False,
) -> Path:
    """レポート出力、元プレイリストの退避、新プレイリストの書き込みを行う。

    `dry_run=True` のときはレポート出力だけを行う。
    レポートと新しいプレイリストは一時ファイルに書き出してから正式な場所へ移す。
    """
    if dry_run:
        return write_report(df, playlist_path, output_dir=output_dir)

    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / f"{playlist_path.stem}.tsv"
    report_temp: Path | None = None
    playlist_temp: Path | None = None

    try:
        report_temp = _temporary_path(output_dir, report_path.name)
        playlist_temp = _temporary_path(playlist_path.parent, playlist_path.name)
        _write_report_file(df, report_temp)
        write_playlist(df, playlist_temp)
        report_mode = _existing_mode(report_path)
        playlist_mode = _existing_mode(playlist_path)
        archive_playlist(playlist_path)
        _replace_file(report_temp, report_path, report_mode)
        _replace_file(playlist_temp, playlist_path, playlist_mode)
    finally:
        for temp_path in (report_temp, playlist_temp):
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    return report_path
