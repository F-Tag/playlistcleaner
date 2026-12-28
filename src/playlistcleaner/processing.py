import re
from collections.abc import Sequence
from datetime import date

import pandas as pd

from playlistcleaner.models import Track
from playlistcleaner.normalization import (
    ALTERNATE_VERSION_PATTERN,
    INSTRUMENTAL_PATTERN,
    LIVE_ALBUM_PATTERN,
    LIVE_TITLE_PATTERN,
    REMASTER_PATTERN,
    base_title,
    normalize_text,
    simplify_title,
)

REQUIRED_COLUMNS = ("TITLE", "ARTIST", "ALBUM", "DATE")
DEDUP_SORT_COLUMNS = ["trans_title", "flag", "is_remaster", "is_live", "date_key"]
DEDUP_SORT_ASCENDING = [True, True, False, True, False]
DRAMA_CD_ARTIST = normalize_text("ドラマCD")
DATE_MISSING = "0000-00-00"
DATE_KEY_MISSING = "0000-01-01"
CATEGORY_NORMAL = 1
CATEGORY_ALTERNATE = 2
CATEGORY_LIVE = 3
CATEGORY_INSTRUMENTAL = 4
_YEAR_PATTERN = re.compile(r"([0-9]{4})")
_DATE_PATTERN = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")


def build_dataframe(tracks: Sequence[Track]) -> pd.DataFrame:
    """曲データからタグを列に持つ DataFrame を構築する。"""
    records = [{**track.tags, "path": track.path} for track in tracks]
    if records:
        df = pd.DataFrame.from_records(records)
    else:
        df = pd.DataFrame(columns=[*REQUIRED_COLUMNS, "path"])

    for column in REQUIRED_COLUMNS:
        if column not in df.columns:
            df[column] = None

    return df.copy()


def date_key(value: str) -> str:
    """DATE を比較用の YYYY-MM-DD 形式に正規化する。"""
    if match := _YEAR_PATTERN.fullmatch(value):
        return f"{match.group(1)}-01-01"

    if match := _DATE_PATTERN.fullmatch(value):
        if match.group(1) == "0000":
            return DATE_KEY_MISSING
        try:
            date.fromisoformat(value)
        except ValueError:
            return DATE_KEY_MISSING
        return value

    return DATE_KEY_MISSING


def normalize_tracks(df: pd.DataFrame) -> pd.DataFrame:
    """比較用の正規化列とライブ判定列を追加する。"""
    df = df.copy()

    for column in ("ARTIST", "TITLE", "ALBUM"):
        df[column] = df[column].fillna("").map(normalize_text)

    df["DATE"] = df["DATE"].fillna(DATE_MISSING)
    df.loc[df["TITLE"] == "", "DATE"] = DATE_MISSING
    df["date_key"] = df["DATE"].map(date_key)
    df["is_live"] = df["ALBUM"].str.contains(LIVE_ALBUM_PATTERN, regex=True).astype(int)
    df["trans_title"] = df["TITLE"].map(simplify_title)
    df["base_title"] = df["TITLE"].map(base_title)
    return df


def add_title_groups(df: pd.DataFrame) -> pd.DataFrame:
    """ベースタイトルが完全一致する行に同じグループ番号を付与する。

    TITLE が空の行には、他の行と共有しないグループ番号を割り当てる。
    """
    df = df.copy()
    bases = sorted(
        {
            base
            for base, title in zip(df["base_title"], df["TITLE"], strict=True)
            if title != ""
        }
    )
    group_numbers = {base: number for number, base in enumerate(bases, start=1)}
    next_group = len(bases) + 1
    title_groups: list[int] = []

    for base, title in zip(df["base_title"], df["TITLE"], strict=True):
        if title == "":
            title_groups.append(next_group)
            next_group += 1
        else:
            title_groups.append(group_numbers[base])

    df["title_group"] = title_groups
    return df


def mark_initial_flags(df: pd.DataFrame) -> pd.DataFrame:
    """ドラマCDを除外対象として初期フラグを設定する。"""
    df = df.copy()
    df["flag"] = (df["ARTIST"] == DRAMA_CD_ARTIST) & (df["TITLE"] != "")
    return df


def mark_remastered(df: pd.DataFrame) -> pd.DataFrame:
    """リマスター版を識別する列を追加する。"""
    df = df.copy()
    df["is_remaster"] = (
        df["TITLE"].str.contains(REMASTER_PATTERN, regex=True).astype(int)
    )
    return df


def mark_duplicate_titles(df: pd.DataFrame) -> pd.DataFrame:
    """タイトルとアーティストが完全一致する重複曲にフラグを立てる。"""
    df = df.sort_values(
        ["TITLE", "is_remaster", "is_live", "date_key"],
        ascending=[True, False, True, False],
        kind="stable",
    ).copy()
    with_title = df[df["TITLE"] != ""]
    df.loc[with_title.index[with_title.duplicated(("TITLE", "ARTIST"))], "flag"] = True
    return df


def _category_priorities(group: pd.DataFrame) -> pd.Series:
    priorities = pd.Series(CATEGORY_NORMAL, index=group.index, dtype="int64")
    live = group["TITLE"].str.contains(LIVE_TITLE_PATTERN, regex=True) | (
        group["is_live"] == 1
    )
    priorities[live] = CATEGORY_LIVE
    alternate = group["TITLE"].str.contains(ALTERNATE_VERSION_PATTERN, regex=True)
    priorities[alternate] = CATEGORY_ALTERNATE
    instrumental = group["TITLE"].str.contains(INSTRUMENTAL_PATTERN, regex=True)
    priorities[instrumental] = CATEGORY_INSTRUMENTAL
    return priorities


def mark_version_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """グループ内のバージョン違いを並列に評価して除外フラグを立てる。"""
    df = df.copy()
    candidates = df[~df["flag"] & (df["TITLE"] != "")]

    for _, group in candidates.groupby(["title_group", "ARTIST"]):
        priorities = _category_priorities(group)
        best_priority = int(priorities.min())
        top = group[priorities == best_priority]

        if best_priority == CATEGORY_NORMAL:
            keep = top.index
        else:
            ordered = top.sort_index(kind="stable").sort_values(
                ["is_remaster", "is_live", "date_key"],
                ascending=[False, True, False],
                kind="stable",
            )
            keep = ordered.index[:1]

        df.loc[group.index.difference(keep), "flag"] = True

    return df


def sort_for_deduplication(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values(
        DEDUP_SORT_COLUMNS, ascending=DEDUP_SORT_ASCENDING, kind="stable"
    )


def mark_duplicate_trans_titles(df: pd.DataFrame) -> pd.DataFrame:
    """変換後タイトルとアーティストが同じ曲にフラグを立てる。"""
    df = sort_for_deduplication(df).copy()
    with_title = df[df["TITLE"] != ""]
    df.loc[
        with_title.index[with_title.duplicated(("trans_title", "ARTIST"))], "flag"
    ] = True
    return sort_for_deduplication(df)


def deduplicate(tracks: Sequence[Track]) -> pd.DataFrame:
    """曲データに重複判定パイプラインを適用する。"""
    df = build_dataframe(tracks)
    df = normalize_tracks(df)
    df = add_title_groups(df)
    df = mark_initial_flags(df)
    df = mark_remastered(df)
    df = mark_duplicate_titles(df)
    df = mark_version_duplicates(df)
    return mark_duplicate_trans_titles(df)
