# playlistcleaner

M3U8 プレイリストの整理や音楽ファイルの破損検査を行う CLI ツールです。

## 必要要件

- Python 3.11 以上
- [uv](https://docs.astral.sh/uv/)
- [TagLib](https://taglib.org/)（`pytaglib` が利用するネイティブライブラリ）

## セットアップ

```sh
uv sync
uv run pre-commit install
```

## 使い方

```sh
uv run playlistcleaner path/to/playlist.m3u8
```

または、モジュールとして実行できます。

```sh
uv run python -m playlistcleaner path/to/playlist.m3u8
```

判定結果だけを確認したい場合は、`--dry-run` を付けます。

```sh
uv run playlistcleaner path/to/playlist.m3u8 --dry-run
```

- `output/<プレイリスト名>.tsv` に判定結果を出力します。`--dry-run` でも出力します。
- 元のプレイリストは `OLD_<プレイリスト名>_<YYYYMMDD-HHMMSS>.m3u8` に退避されます（例: `OLD_list_20261227-153000.m3u8`）。同じ名前が既にある場合は `-2`、`-3` … と連番を付けます。
- 重複と判定されなかった曲だけを含む新しいプレイリストを生成します。出力は常に UTF-8（BOM 付き）です。
- `--dry-run` ではレポート TSV の出力だけを行い、元のプレイリストの退避と新しいプレイリストの書き込みは行いません。
- 入力プレイリストは UTF-8（BOM 可）として読み込みます。UTF-8 として読めない場合は CP932 で読み直します。
- タグを読み取れない曲は、標準エラー出力に `警告: <曲のパス>: <エラー内容>` を出して空のタグのまま続行し、最後に `読み取りエラー: <件数> 件` を表示します。読み取れなかった曲と `TITLE` のない曲は重複判定の対象外として残します。
- 判定結果 TSV は、固定列（`TITLE`、`ARTIST`、`ALBUM`、`DATE`、`flag`、`trans_title`、`base_title`、`title_group`）、その他のタグ列（列名の昇順）、内部列（`path`、`is_live`、`is_remaster`）の順で出力します。index 列は含みません。
- 相対パスを計算できない場合（Windows でプレイリストと音楽が異なるドライブにある場合など）は、絶対パスで記録します。
- 判定の詳しい仕様は [docs/logic.md](docs/logic.md) を参照してください。

## M3U8 プレイリストの移動

フォルダ直下の M3U8 プレイリストを別のフォルダへ移動し、記載されたパスを新しい位置に合わせて書き換えます。

```sh
uv run playlist-mover path/to/source path/to/destination
```

- `source` 直下の `.m3u8` ファイルだけを移動します（サブフォルダは探索しません）。
- コメント行・空行・行順・改行コードは保持し、相対パス行だけを書き換えます。http(s) URL と絶対パスは既定ではそのまま残します。
- `--convert-absolute` を付けると、絶対パス行も移動先からの相対パスに変換します。
- 移動先に同名ファイルがある場合は、`<名前>-2.m3u8`、`<名前>-3.m3u8` … と連番を付けます。
- 移動先フォルダがなければ作成します。移動元と移動先が同じフォルダの場合はエラーで終了します。
- 相対パスの参照先が見つからない場合は警告を出し、パスは計算して書き換えて移動します。

## 音楽ファイルの破損検査

フォルダ内の音楽ファイルを読み取り、破損しているファイルの絶対パスをファイルへ書き出します。音声ファイルの内容は変更しません。

```sh
uv run audio-integrity-check path/to/music
uv run audio-integrity-check path/to/music path/to/corrupted.txt
```

- `path/to/music` 配下をサブフォルダまで再帰的に検査します。
- 出力ファイルは省略できます。省略時は `output/corrupted/<対象フォルダ名>.txt` に書き出します。
- 複数のファイルは並列で検査します。ワーカー数は `-j` / `--jobs` で指定でき、省略時は CPU コア数を使います。
- 対象拡張子は既定で `.aac`, `.aif`, `.aiff`, `.flac`, `.m4a`, `.mp3`, `.oga`, `.ogg`, `.opus`, `.wav` です。`--extensions flac,mp3` のようにカンマ区切りで変更できます（先頭のドットは省略可、大文字・小文字は区別しません）。
- 検査方法は形式によって次のように変えています。
  - FLAC: 全フレームをデコードし、STREAMINFO の MD5 署名と照合します。MD5 署名が未設定のファイルや、16/24/32 bit 以外のファイルはデコードだけを確認します。
  - WAV / AIFF: ヘッダーに記録されたサイズが実際のファイルサイズを超えていないか確認したうえで、全フレームをデコードし、ヘッダーのフレーム数と読み取れたフレーム数が一致するか確認します。
  - MP3 / Ogg Vorbis / Opus: 全フレームをデコードし、ヘッダーのフレーム数と読み取れたフレーム数が一致するか確認します。
  - M4A（AAC / ALAC）など: PyAV（FFmpeg）でエラーを検出する設定にして全サンプルをデコードし、コンテナに記録されたサンプル数と一致するか確認します。
  - AAC（ADTS）などサンプル数がメタデータとして記録されない形式: PyAV（FFmpeg）で全サンプルをデコードし、デコードエラーがないか確認します。
- 検出できる破損の範囲は形式によって異なります。FLAC は MD5 署名がある場合に音声データの破損も検出できますが、チェックサムを持たない形式（MP3 / WAV / AIFF / Ogg / AAC / ALAC など）では、切り詰め・ヘッダー破損・デコードエラー・フレーム数やサンプル数の不一致は検出できても、音声データの一部が壊れているだけの破損は検出できない場合があります。FLAC でも MD5 署名が未設定・非対応ビット深度の場合はデコードのみの確認になります。
- デコードには Python パッケージの `soundfile` と `PyAV` を使うため、外部の `ffmpeg` や `flac` コマンドは不要です。
- 出力ファイルには、破損を検出したファイルの絶対パスを UTF-8（LF 改行、1 行 1 パス）で書き出します。破損が 0 件の場合は空のファイルを作成します。出力先のフォルダがなければ作成します。
- 破損したファイルが見つかった場合も、検査が完了すれば終了コード 0 で終了します。対象フォルダがない場合や書き出しに失敗した場合は 1 で終了します。

## プロジェクト構成

```text
.
├── .github/                  # CI / CodeQL / Dependency Review / Dependabot
├── archive/                  # メンテナンス対象外の旧スクリプト
├── src/
│   └── playlistcleaner/
│       ├── __init__.py
│       ├── __main__.py
│       ├── cli.py            # CLI エントリポイント
│       ├── console.py        # 標準出力・標準エラーのエンコーディング設定
│       ├── integrity.py      # 音楽ファイルの破損検査
│       ├── integrity_cli.py  # audio-integrity-check の CLI エントリポイント
│       ├── metadata.py       # 音声ファイルのタグ読み取り
│       ├── models.py         # データモデル
│       ├── mover.py          # M3U8 プレイリストの移動とパス書き換え
│       ├── mover_cli.py      # playlist-mover の CLI エントリポイント
│       ├── normalization.py  # 表記ゆれの正規化
│       ├── playlist.py       # M3U8 入出力・レポート出力
│       └── processing.py     # 重複判定パイプライン
├── docs/
│   ├── logic.md              # 重複判定ロジックの現状
│   └── logic-decisions.md    # 判定ロジックの仕様決定と理由
├── tests/
├── .pre-commit-config.yaml
├── pyproject.toml
├── uv.lock
└── README.md
```

## 開発

```sh
uv run pre-commit run --all-files
uv run ruff check .
uv run ruff format .
uv run mypy
uv run bandit -c pyproject.toml -r src
uv run pip-audit --progress-spinner off --skip-editable
uv run zizmor .github/workflows
uv run pytest --cov --cov-report=term-missing
```

pre-commit では ruff・mypy・ファイル整形のフックを実行します。
型チェックは mypy の strict モードで実行します。
テストはカバレッジ付きで実行でき、90% を下回ると失敗します。

CI では以下を検証します。

- pre-commit による lint・format・型チェック
- pytest とカバレッジ（Job Summary に表示）
- bandit・pip-audit によるセキュリティ検査
- zizmor による GitHub Actions の監査
- PR の依存変更に対する Dependency Review

`duplicates.vbs` は foobar2000 用の旧スクリプトとして `archive/` に保管しています。
