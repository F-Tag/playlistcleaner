# TODO

最終更新: 2026-12-27

作業の区切りごとに状態を更新し、コミットと push を行う。

## 進行中: M3U8 移動スクリプト（playlist-mover）

方針: [docs/work-policy-playlist-mover.md](work-policy-playlist-mover.md)

- [x] 作業方針書を作成する
- [x] リポジトリ全体の TODO 一覧を作成する
- [ ] 共通関数を切り出す（`path_for_playlist()`・M3U8 入出力）
- [ ] 共通関数のテストを追加・更新する（`test_metadata.py` の別ドライブのテストを移す）
- [ ] `playlist-mover` のコア処理（`mover.py`）を実装する
- [ ] `playlist-mover` の CLI（`mover_cli.py`）を追加し、`pyproject.toml` に登録する
- [ ] 移動処理と CLI のテストを追加する
- [ ] `README.md` を更新する
- [ ] 全チェック（pre-commit・pytest・mypy・ruff・bandit）を通す
- [ ] 実装完了後に変更をコミットして push する

完了したら、次の「docs/logic-decisions.md の実装」に進む。

## 未着手: docs/logic-decisions.md の実装

実装後に対応する `docs/logic.md` とテストも更新する。

### タイトルグループ・判定

- [ ] A-2 インストゥルメンタル判定に `ARTIST` を追加する
- [ ] A-3 全曲一致時は先頭1曲を残す
- [ ] A-4 タイトルグループはベースタイトルの完全一致で決める

### 重複判定・出力

- [ ] B-1 `DATE` の比較を日付キーに正規化する
- [ ] B-2 完全一致重複にリマスター優先を追加する
- [ ] B-3 `simplify_title()` はパート表記を保護する
- [ ] B-4 ルールの適用を並列評価に移行する
- [ ] B-5 判定結果 TSV を安定スキーマにする

### 入力・エラー・保存

- [ ] C-1 タグキーを大文字に統一し、欠損行も残す
- [ ] C-2 読み取りエラーは記録して続行する
- [ ] C-3 元プレイリストの退避はタイムスタンプ付き・一時ファイル経由で保存する
- [ ] C-4 入力の文字コードと読めない行（CP932 フォールバック。共通関数の変更で対応する）
- [ ] C-5 新しいプレイリストは常に UTF-8 BOM 付きで出力する（共通関数の変更で対応する）
- [ ] C-6 `--dry-run` を追加する

### ドキュメント

- [ ] 実装後に `docs/logic.md` を `docs/logic-decisions.md` の仕様に合わせて更新する
- [ ] `README.md` の使い方と構成を、追加・変更したコマンドやオプション（`--dry-run` など）に合わせて更新する

## 完了

- [x] 重複判定ロジックの仕様決定（`docs/logic-decisions.md`、A-2〜C-6）
- [x] `docs/logic-decisions.md` を決定事項中心に再構成し推敲する
