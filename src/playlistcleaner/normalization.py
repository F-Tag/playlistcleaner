import re
from unicodedata import normalize

_ASCII_WORD = "a-z0-9_"


def _token(pattern: str) -> str:
    """ASCII 英数字の語中一致を防ぐ前後の境界を付ける。

    対象の文字列は `normalize_text()` で小文字化済みであることを前提とする。
    この関数は ASCII のトークンにだけ使い、日本語のトークンには境界を付けない。
    """
    return rf"(?<![{_ASCII_WORD}])(?:{pattern})(?![{_ASCII_WORD}])"


LIVE_ALBUM_PATTERN = _token("come along|live")
LIVE_TITLE_PATTERN = f"{_token('live')}|ライブ"
INSTRUMENTAL_PATTERN = (
    f"{_token('instrumentals?|without vocals?|backing track|karaoke|inst|off vocal|vocalless')}"
    "|カラオケ|ヴォーカルレス"
)
ALTERNATE_VERSION_PATTERN = (
    f"{_token('tv|short|singles?|remix(?:es)?|mix(?:es)?|wo|edit(?:ed)?|ver|style|another|versions?|recordings?|reprise|mode')}"
    "|ヴァージョン|バージョン"
)
REMASTER_PATTERN = _token("remaster(?:ed)?|aufwachen")

_ASCII_VERSION_TOKENS = "|".join(
    (
        "live",
        "tv",
        "short",
        "singles?",
        "remix(?:es)?",
        "mix(?:es)?",
        "wo",
        "edit(?:ed)?",
        "ver",
        "style",
        "another",
        "versions?",
        "recordings?",
        "reprise",
        "mode",
        "size",
        "instrumentals?",
        "without vocals?",
        "backing track",
        "karaoke",
        "inst",
        "off vocal",
        "vocalless",
        "remaster(?:ed)?",
    )
)
_JAPANESE_VERSION_TOKENS = "|".join(
    ("ライブ", "ヴァージョン", "バージョン", "カラオケ", "ヴォーカルレス")
)
_TRAILING_VERSION = re.compile(
    rf"\s*(?:(?<![{_ASCII_WORD}])(?:{_ASCII_VERSION_TOKENS})"
    rf"|(?:{_JAPANESE_VERSION_TOKENS})"
    r"|(?<!\d)(?:19|20)\d{2})\s*$"
)

_PUNCTUATION = re.compile("[\\/\\^$*+?.|'\"・,、。’]")
_SPACES = re.compile(" +")
_PARENTHESES = re.compile(r"\((.*?)\)")
_BRACKETS = re.compile(r"\[(.*?)\]")
_BRACES = re.compile(r"\{(.*?)\}")
_DASHES = re.compile(r"\-.*?\-")
_TILDES = re.compile(r"\~.*?\~")
_ROMAN_NUMERAL = (
    r"(?=[ivxlcdm]+$)m{0,4}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
)
_PART_NOTATION = re.compile(
    rf"(?:part[ .]*(?:\d+|{_ROMAN_NUMERAL})|#\d+)", re.IGNORECASE
)


def normalize_text(value: str) -> str:
    """タグ比較用に文字列を正規化する。"""
    value = normalize("NFKC", value).lower()
    value = _PUNCTUATION.sub(" ", value)
    value = _SPACES.sub(" ", value)
    return value.strip(" ")


def _keep_or_remove_brackets(match: re.Match[str]) -> str:
    content = match.group(1).strip()
    if _PART_NOTATION.fullmatch(content):
        return match.group(0)
    return ""


def simplify_title(title: str) -> str:
    """括弧書きやバージョン表記を除いた比較用タイトルを返す。"""
    for pattern in (_PARENTHESES, _BRACKETS, _BRACES):
        title = pattern.sub(_keep_or_remove_brackets, title)
    for pattern in (_DASHES, _TILDES):
        title = pattern.sub("", title)
    return title.replace("-", "").replace("~", "").replace(" ", "")


def base_title(title: str) -> str:
    """バージョン表記を除いたタイトルグループ用のベースタイトルを返す。"""
    remaining = title
    while True:
        stripped = _TRAILING_VERSION.sub("", remaining, count=1)
        if stripped == remaining:
            break
        remaining = stripped

    simplified = simplify_title(remaining)
    if simplified:
        return simplified
    return simplify_title(title)
