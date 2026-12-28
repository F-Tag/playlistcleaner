import io
import sys


def configure_output_encoding() -> None:
    """標準出力と標準エラーを UTF-8 で書き出せるようにする。"""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
