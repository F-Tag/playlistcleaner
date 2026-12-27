# 作業方針書: docs/logic-decisions.md の実装

- ブランチ: `feature/logic-decisions`
- 対象: `docs/logic-decisions.md` の A-2〜C-6
- 進捗: `docs/todo.md` を更新し、区切りごとにコミット・push する
- 実装完了後: この文書を削除し、参照用の内容は `docs/logic.md` と `README.md` に移す

## 実装の順序

1. 正規化（A-4 のベースタイトル抽出、B-3 のパート表記保護）と判定パイプライン（A-2・A-3・B-1・B-2・B-4）
2. レポート出力（B-5）
3. タグキーと欠損行（C-1）
4. 読み取りエラーの続行（C-2）
5. 入出力・保存（C-3・C-4・C-5）
6. `--dry-run`（C-6）
7. `docs/logic.md`・`README.md` の更新、方針書の削除

## 判断の記録

- B-3 のパート表記は、括弧内（前後空白を除く）が `part` + 任意の区切り（空白・`.`）+ 数字またはローマ数字、または `#` + 数字に一致する場合に保護する。括弧の種類は `()`・`[]`・`{}` を対象にする。
- A-4 のベースタイトル抽出は、正規化済みタイトルの末尾からバージョン表記と末尾の4桁年号を取り除けるだけ繰り返し取り除き、その結果に `simplify_title()` を適用する。空になれば元の `trans_title` にフォールバックする。
- B-4 の並列評価では、`flag` が既に立っている行（ドラマCD・完全一致重複）と `TITLE` が空の行を評価対象から外す。同一カテゴリ内の先頭1曲は `is_remaster` 降順、`is_live` 昇順、`date_key` 降順、元の入力順（index 昇順）で選ぶ。
- C-1 の「`TITLE` 欠損行は常に残す」を優先し、ドラマCD判定でも `TITLE` が空の行は除外しない。`TITLE` 欠損行は入力順に単独の `title_group` を割り当てる。
- C-2 の読み取りエラーは `metadata.read_tracks()` で捕捉し、`Track(path=元のエントリ, tags={})` を生成する。警告は `警告: <パス>: <エラー>`、件数は `読み取りエラー: <件数> 件` を標準エラーへ出す。日本語表示のため CLI の `main()` で標準出力・標準エラーを UTF-8 に設定する（`console.py` に共通化）。
- C-5 の BOM 付き出力は新しいプレイリスト（`write_playlist()`）だけに適用し、`playlist-mover` が使う `write_playlist_lines()` の既定は UTF-8（BOM なし）のままにする。パスのクォートは行わない（`playlist-mover` 実装時の「1行1パス」に合わせる）。
- C-3 の一時ファイルは最終保存先と同じディレクトリに作り、`os.replace()` で移動する。失敗時は残っている一時ファイルを片付ける。退避後の失敗では元プレイリストが `OLD_` に残る。
- `docs/logic.md` の実データ集計値は旧実装時点の記録であり、この環境に実データがないため再集計しない。再集計していないことを明記する。

## 確認

- `uv run pre-commit run --all-files`
- `uv run pytest --cov --cov-report=term-missing`
- `uv run bandit -c pyproject.toml -r src`
- `uv run pip-audit --progress-spinner off --skip-editable`
