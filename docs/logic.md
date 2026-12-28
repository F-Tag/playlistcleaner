# 重複判定ロジックの現状

- 対象: `docs/logic-decisions.md` の A-2〜C-6 を反映した現在の実装
- 目的: 現行実装の挙動を整理する
- 実データの集計値: 旧実装（`8a2dfc1` に A-1 / A-5 を適用した状態）の記録であり、A-2〜C-6 の適用後は再集計していない。該当箇所はその旨を付記する

> 仕様決定の経緯と理由は [docs/logic-decisions.md](logic-decisions.md) を参照してください。

---

## 0. 要約

重複判定は次の順に適用します。

1. タグを読み取る（タグキーは大文字に統一。読み取れない曲は警告を出して空タグのまま続行する）
2. ドラマCDを除外する
3. タイトルとアーティストが完全一致する重複を、リマスター優先・非ライブ優先・新しい日付優先で1曲に絞る
4. `title_group` と `ARTIST` のグループごとに、通常版・別バージョン・ライブ版・インストゥルメンタルのカテゴリを並列に判定し、残す曲を決める
5. 変換後タイトルとアーティストが一致する重複を、リマスター優先・非ライブ優先・新しい日付優先で1曲に絞る
6. 判定結果 TSV と新しい M3U8 プレイリストを出力する（`--dry-run` では TSV だけを出力する）

現行の主な特徴は以下です。

- バージョン系ルールは、グループ内の全行を判定してから優先順位で残す曲を決めます。インストゥルメンタルも「通常版がなければ先頭1曲を残す」に統一しました。
- タイトルグループはベースタイトルの完全一致で決めます。順序非依存で推移的です。
- 日付は `date_key`（`YYYY-MM-DD`）に正規化してから比較します。
- 完全一致重複と変換後タイトル重複の優先順位は「リマスター → 非ライブ → 新しい日付」で統一しました。
- 判定結果 TSV は固定スキーマで出力し、名前のない index 列は含めません。

---

## 1. 全体フロー

### 1.1 処理の構成

```mermaid
flowchart TD
    U["ユーザー"] --> CLI["playlistcleaner<br/>path/to/list.m3u8"]
    CLI --> RP["playlist.read_playlist<br/>M3U8 を読み取る"]
    RP --> RT["metadata.read_tracks<br/>TagLib でタグを読み取る"]
    RT --> DD["processing.deduplicate<br/>重複判定パイプライン"]
    DD --> SR["playlist.save_results"]
    SR -->|通常実行| RPT["output/名前.tsv<br/>判定結果"]
    SR -->|通常実行| OLD["OLD_名前_YYYYMMDD-HHMMSS.m3u8<br/>元プレイリスト"]
    SR -->|通常実行| NEW["名前.m3u8<br/>残す曲だけ（UTF-8 BOM）"]
    SR -->|--dry-run| RPT
```

### 1.2 実行シーケンス

```mermaid
sequenceDiagram
    actor U as ユーザー
    participant CLI as cli.py
    participant PL as playlist.py
    participant MD as metadata.py
    participant PR as processing.py
    participant FS as ファイル

    U->>CLI: プレイリストのパス（--dry-run 任意）
    CLI->>PL: read_playlist(path)
    PL->>FS: M3U8 を読み込む（UTF-8、必要なら CP932）
    FS-->>PL: 行データ
    PL-->>CLI: 曲パスのリスト
    CLI->>MD: read_tracks(entries, playlist)
    MD->>FS: 音声ファイルのタグを読む
    FS-->>MD: TITLE / ARTIST / ALBUM / DATE など
    MD-->>CLI: Track のリスト（読み取りエラーは空タグで継続）
    CLI->>PR: deduplicate(tracks)
    PR-->>CLI: flag 付き DataFrame
    CLI->>PL: save_results(df, playlist, dry_run=...)
    PL->>FS: 一時ファイルに TSV を書き込む
    PL->>FS: 一時ファイルに新しい M3U8 を書き込む
    PL->>FS: 元ファイルを OLD_ 名へ移動
    PL->>FS: 一時ファイルを正式な場所へ移動
    PL-->>U: レポートのパス
```

`--dry-run` のときは、`save_results()` がレポート TSV を出力するところで終了し、元プレイリストの退避と新しいプレイリストの書き込みは行いません。

### 1.3 入出力

| 種別 | パス | 内容 |
|---|---|---|
| 入力 | 任意の `.m3u8` | 1行1パス。`#` で始まる行と空行は無視 |
| 出力1 | `output/<プレイリスト名>.tsv` | 全曲のタグと判定結果。`--dry-run` でも出力 |
| 出力2 | `OLD_<名前>_<YYYYMMDD-HHMMSS><拡張子>` | 元のプレイリストの退避。`--dry-run` では作らない |
| 出力3 | `<プレイリスト名>.m3u8` | `flag=False` の曲だけを元の順序で再出力。`--dry-run` では変更しない |

- 出力ディレクトリの既定値は、**カレントディレクトリからの相対パス** `output/` です。
- 入力は UTF-8（BOM 可）として読みます。`UnicodeDecodeError` になった場合は CP932 で読み直します。
- 新しいプレイリストは常に UTF-8（BOM 付き）で出力します。入力の BOM 有無にはよりません。
- 判定結果 TSV は UTF-8（BOM なし）です。
- 行頭が `#` の行は `#EXTINF` なども含めてコメントとして無視します。読み取り前後の空白を除いてから判定します。

---

## 2. データモデル

### 2.1 `Track`

```python
@dataclass(frozen=True)
class Track:
    path: str
    tags: Mapping[str, str]
```

- `path`: プレイリストに記録するパス。通常はプレイリストからの相対パス、計算できない場合（Windows の異なるドライブなど）は絶対パス。読み取りに失敗した曲は元のエントリ文字列をそのまま使います。
- `tags`: タグ名 → **最初の空でない値**。複数値のタグは2番目以降を捨てます。
- `metadata.read_track()` はタグキーを大文字に統一します。`title` と `TITLE` のように大文字化して同じキーになるタグが複数ある場合は、最初に現れた空でない値を使います。空の値は除きます。

### 2.2 DataFrame の列

| 列 | 生成元 | 意味 |
|---|---|---|
| `TITLE` | タグ | 正規化後のタイトル |
| `ARTIST` | タグ | 正規化後のアーティスト |
| `ALBUM` | タグ | 正規化後のアルバム |
| `DATE` | タグ | 年または日付の元表記。欠損時は `0000-00-00` |
| `date_key` | `normalize_tracks` | 比較用の日付キー（`YYYY-MM-DD`）。レポートには出力しない |
| `path` | `Track.path` | プレイリストに記録するパス |
| `flag` | 各ルール | `True` = 除外、`False` = 残す |
| `is_live` | `normalize_tracks` | `ALBUM` が `come along` または `live` を含むなら1 |
| `trans_title` | `normalize_tracks` | 括弧・副題などを除いた比較用タイトル（パート表記は残す） |
| `base_title` | `normalize_tracks` | 末尾のバージョン表記・年号を除いたタイトルグループ用のキー |
| `title_group` | `add_title_groups` | ベースタイトルごとのグループ番号 |
| `is_remaster` | `mark_remastered` | `TITLE` が `remaster` または `aufwachen` を含むなら1 |

- `group_pattern` 列は廃止しました。
- その他、音声ファイルに存在するタグ（`GENRE`、`TRACKNUMBER` など）はそのまま列になります。
- `date_key` の作り方は [5.3.3](#533-date_key-による日付比較) を参照してください。

### 2.3 行の取捨と読み取りエラー

`build_dataframe()` は、`ARTIST` と `ALBUM` の両方が欠損している行も含めてすべての曲を残します。必須列がない場合は列を追加し、値がないセルは正規化時に空文字や欠損値で埋めます。

- `ARTIST` のみ、または `ALBUM` のみ欠損している行は、空文字で残して判定対象にします。
- `TITLE` が欠損（正規化後に空文字）している行は重複判定の対象外とし、常に残します（`flag=False`）。
  - 単独の `title_group` を割り当て、他の空タイトル行や他の曲と同じグループにしません。
  - 完全一致重複・グループ評価・変換後タイトル重複のいずれの判定にも使いません。
  - `trans_title`・`base_title` は空文字、`DATE` は `0000-00-00`（`date_key` は `0000-01-01`）になります。
- 音声ファイルのタグ読み取りに失敗した曲は、例外で全体を止めず、警告を出して空タグの `Track` として続行します。
  - 対象は存在しないファイル、壊れたファイル、権限エラー、URL エントリなどです。
  - 警告は標準エラー出力に `警告: <曲のパス>: <エラー内容>` の形式で出します。
  - 読み取り終了時に `読み取りエラー: <件数> 件` を標準エラー出力に出します。
  - 読み取りに失敗した曲は空タグ行なので、上記の `TITLE` 欠損行と同じ扱いになります。新しいプレイリストには元のパスをそのまま残します。
- 続行／停止を切り替えるオプションは設けていません（常に続行します）。

---

## 3. 正規化

### 3.1 `normalize_text()`

`ARTIST`、`TITLE`、`ALBUM` に適用されます。

```mermaid
flowchart LR
    A["元の文字列"] --> B["NFKC 正規化"]
    B --> C["小文字化"]
    C --> D["記号を空白へ"]
    D --> E["連続空白を1つに"]
    E --> F["前後の空白を除去"]
```

置換対象の記号は次のとおりです。

```text
/ \ ^ $ * + ? . | ' " ・ , 、 。 ’
```

例:

| 入力 | 出力 |
|---|---|
| `Ａｒｔｉｓｔ` | `artist` |
| `Song (Live)` | `song (live)` |
| `Hello, World!` | `hello world!` |
| `ドラマCD` | `ドラマcd` |

- `!`、`&`、`#`、`%`、`:`、`;` は置換対象に含まれません。
- ハイフン、丸括弧、角括弧、波括弧はこの段階では残ります。
- `&` と `and`、`feat.` と `featuring` などの表記統一は行いません。

### 3.2 `simplify_title()`

`normalize_tracks()` は、`normalize_text()` で正規化済みの `TITLE` に `simplify_title()` を適用して `trans_title` を作ります。`normalize_text()` は小文字化し、`.` を含む記号を空白に置き換えます。

```mermaid
flowchart LR
    A["タイトル"] --> B["丸括弧を処理"]
    B --> C["角括弧を処理"]
    C --> D["波括弧を処理"]
    D --> E["ハイフン対の内容を除去"]
    E --> F["チルダ対の内容を除去"]
    F --> G["ハイフン・チルダ・空白を除去"]
```

括弧類（`()`・`[]`・`{}`）は、中身が前後の空白を除いて回数・パート表記に一致する場合だけ曲名の一部として残し、それ以外は中身ごと除去します。

- パート表記: `part` + 任意の区切り（空白・`.`）+ 数字またはローマ数字、または `#` + 数字
- 大文字小文字は区別しません。
- 例（正規化済みの文字列）: `(part 1)`、`(part 2)`、`[part ii]`、`(#1)`
  - 元の表記が `(part.2)` でも、`normalize_text()` で `.` が空白になるため、パイプラインでは `(part 2)` として扱われます。
- `simplify_title()` を単体で呼ぶ場合は `.` や大文字もそのまま残ります（例: `simplify_title("song (part.2)")` → `song(part.2)`、`simplify_title("song (Part 2)")` → `song(Part2)`）。パイプラインでは `normalize_text()` 後の文字列が渡されるため、大文字は残りません。

例:

| `TITLE` | `trans_title` |
|---|---|
| `First Luck -初めての幸運-` | `firstluck` |
| `First Luck ～初めての幸運～` | `firstluck` |
| `Paper Doll ~ This Could Be the Night` | `paperdollthiscouldbethenight` |
| `Mighty Smile (魔法の微笑)` | `mightysmile` |
| `Christmas Eve (English Version)` | `christmaseve` |
| `2000トンの雨 [2003 New Vocal Remix]` | `2000トンの雨` |
| `I Love You Part I` | `iloveyouparti` |
| `I Love You Part II` | `iloveyoupartii` |
| `song (part 1)` | `song(part1)` |
| `song (part 2)` | `song(part2)` |
| `song (part.2)` | `song(part2)` |
| `song [part ii]` | `song[partii]` |
| `song (#1)` | `song(#1)` |
| `song (live)` | `song` |

注意点:

- パート番号が異なる場合（`song (part 1)` と `song (part 2)`）、バージョン表記ではないため `trans_title` が異なり、ベースタイトルも別グループになります。
- `normalize_text()` で `.` が空白になるため、`song (part.2)` と `song (part 2)` はどちらも `trans_title` が `song(part2)` になります。同じアーティストの曲では、変換後タイトル重複として片方が除外されます。
- パート表記以外の括弧や `-...-`・`~...~` の副題は現状どおり除去されます。パート表記の判定に一致しない `(part)` や `(part 1 remix)` も除去されます。
- 入れ子の括弧、ASCII 以外のハイフン（en dash、em dash など）、`!`・`&` の記号統一は対象外です。

### 3.3 `base_title()`

タイトルグループ用のキー `base_title` を、正規化済みの `TITLE` から作ります。

手順:

1. 末尾からバージョン表記を取り除けるだけ取り除きます。
   - ライブ: `live`、`ライブ`
   - 別バージョン: `tv`、`short`、`singles?`、`remix(?:es)?`、`mix(?:es)?`、`wo`、`edit(?:ed)?`、`ver`、`style`、`another`、`versions?`、`recordings?`、`reprise`、`mode`、`ヴァージョン`、`バージョン`、`size`
   - インストゥルメンタル: `instrumentals?`、`without vocals?`、`backing track`、`karaoke`、`inst`、`off vocal`、`vocalless`、`カラオケ`、`ヴォーカルレス`
   - リマスター: `remaster(?:ed)?`
   - 末尾の4桁年号（`19xx` / `20xx`）も単独で取り除きます。年号以外の数字は単独では取り除きません（`song 2 live` → `song2`）。
   - 日本語の表記は空白なしで付いていても取り除きます（`曲名ライブ`、`曲名1982ヴァージョン`）。
   - ASCII の表記は語中では取り除きません（`songlive` はそのまま）。また、バージョン表記と年号が連続している場合はまとめて取り除きます（`song 2013 live version`、`song live 2013` → `song`）。
2. 残りを `simplify_title()` と同等に整形します（括弧・ハイフン対・チルダ対の除去、ハイフン・チルダ・空白の除去）。
3. 取り除いた結果が空になった場合は、元の `trans_title` をキーにします（`1999` のような年号だけの曲名など）。

例:

| `TITLE` | `base_title` |
|---|---|
| `song` / `song live` / `song (live)` / `song 2013 live version` | `song` |
| `song remix` / `song tv size` / `song instrumental` / `song 2013` | `song` |
| `song 2 live` | `song2` |
| `1999` | `1999` |
| `another day` | `anotherday` |
| `song live at budokan` | `songliveatbudokan` |
| `you belong to me` | `youbelongtome` |
| `windy lady` | `windylady` |
| `i want to live` | `iwantto` |
| `曲名ライブ` / `曲名1982ヴァージョン` | `曲名` |
| `1982ヴァージョン` | `1982ヴァージョン`（`trans_title` にフォールバック） |
| `song (part 2) live` | `song(part2)` |

既知の割り切り:

- `song live at budokan` のように、括弧なしでバージョン表記の後ろに語が続く場合は取りこぼして別グループになります。括弧付きなら `simplify_title()` で除去されます。
- `i want to live` のように末尾の語が曲名の一部の場合は削られます。
- 末尾の4桁年号を単独で除去するため、`song 2013` という別曲は `song` に併合されます。

---

## 4. タイトルグループ

### 4.1 目的

バージョン判定（インストゥルメンタル、ライブ、別バージョン）は、全曲を直接比較するのではなく、`title_group` と `ARTIST` の組を単位に分けてから比較します。

### 4.2 アルゴリズム

`normalize_tracks()` が各行の `base_title` を作り、`add_title_groups()` がベースタイトルの完全一致で `title_group` を割り当てます。

```mermaid
flowchart TD
    A["base_title を昇順に並べる<br/>（空でないタイトルの行）"] --> B["先頭から1, 2, ... とグループ番号を振る"]
    B --> C["TITLE が空の行には<br/>入力順に単独の番号を振る"]
    C --> D["各行に title_group を設定"]
```

擬似コード:

```python
bases = sorted({b for b, title in rows if title != ""})
group_numbers = {base: number for number, base in enumerate(bases, start=1)}
next_group = len(bases) + 1
for base, title in rows:
    if title == "":
        title_group = next_group
        next_group += 1
    else:
        title_group = group_numbers[base]
```

- ベースタイトルが完全一致する行だけを同じグループにします。
- グループ番号はベースタイトルの昇順で1から振ります。`TITLE` が空の行は、その後ろに続く番号を入力順に個別に割り当てます。
- `add_title_groups()` は行の並びを並び替えません。
- 以前の「直前の行との接頭辞比較」と `group_pattern` 列は廃止しました。

### 4.3 例

| タイトル | ベースタイトル | 結果 |
|---|---|---|
| `Song` / `Song Live` / `Song (Live)` / `Song 2013 Live Version` / `Song Remix` / `Song TV Size` / `Song Instrumental` | `song` | 同じグループ |
| `Song 2013` | `song` | 同じグループ（末尾の4桁年号を除去） |
| `1999` | `1999`（元の `trans_title` にフォールバック） | 年号だけの曲名はそのまま |
| `Another Day` | `anotherday` | そのまま（`Day` とは別） |
| `Song Live at Budokan` | `songliveatbudokan` | 別グループ（取りこぼし） |
| `You` / `You Belong to Me` | `you` / `youbelongtome` | 別グループ |
| `Wind` / `Windy Lady` | `wind` / `windylady` | 別グループ |
| `Song (Part 2)` / `Song (Part 1)` | `song(part2)` / `song(part1)` | 別グループ |

### 4.4 性質と限界

- **順序非依存・推移的**: 曲の並び順が変わってもグループは変わりません。
- **同一曲の集合ではない**: ベースタイトルが同じ別曲を巻き込むことがあります（`Song 2013` と `Song` など）。
- **取りこぼしがある**: バージョン表記の後ろに語が続く場合や、曲名の一部がバージョン表記と同じ語の場合は意図しないベースタイトルになり得ます。
- **グループ番号は曲の同一性を表さない**: レポートの並び順に使う番号です。曲の集合が変われば番号も変わります。

---

## 5. 判定パイプライン

### 5.1 ステージ一覧

```mermaid
flowchart TD
    A["Track のリスト"] --> B["build_dataframe<br/>全曲を DataFrame に変換"]
    B --> C["normalize_tracks<br/>正規化・date_key・trans_title・base_title"]
    C --> D["add_title_groups<br/>title_group 付与"]
    D --> E["mark_initial_flags<br/>ドラマCD"]
    E --> F["mark_remastered<br/>is_remaster 列を追加"]
    F --> G["mark_duplicate_titles<br/>完全一致重複"]
    G --> H["mark_version_duplicates<br/>グループごとの並列評価"]
    H --> I["mark_duplicate_trans_titles<br/>変換後タイトル重複"]
    I --> J["flag 付き DataFrame"]
```

| 順序 | 関数 | 対象 | グループキー | 主な条件 |
|---:|---|---|---|---|
| 1 | `mark_initial_flags` | 全行 | なし | `ARTIST == "ドラマCD"` かつ `TITLE` が空でない |
| 2 | `mark_remastered` | 全行 | なし | `remaster` / `aufwachen`（列追加のみ） |
| 3 | `mark_duplicate_titles` | `TITLE` が空でない行 | `TITLE`, `ARTIST` | 完全一致の2件目以降 |
| 4 | `mark_version_duplicates` | 未フラグかつ `TITLE` が空でない行 | `title_group`, `ARTIST` | カテゴリごとの並列評価 |
| 5 | `mark_duplicate_trans_titles` | `TITLE` が空でない行 | `trans_title`, `ARTIST` | 変換後タイトルの一致 |

### 5.2 フラグの単調性と評価対象

- `flag` は `mark_initial_flags` が全行を `False` で初期化し、その後は `True` にしか変わりません。一度除外された曲が後から復活することはありません。
- グループ評価（`mark_version_duplicates`）は、ドラマCD（`mark_initial_flags`）と完全一致重複（`mark_duplicate_titles`）で既に `flag=True` になった行と、`TITLE` が空の行を対象にしません。また、残す1曲を決める比較にも含めません。
- 変換後タイトル重複（`mark_duplicate_trans_titles`）は `flag=True` の行も並びには含めますが、`flag` 昇順で並べるため未フラグの行が優先され、すでに除外された行が復活することはありません。
- バージョン系のルール（インストゥルメンタル・別バージョン・ライブ版）は互いに逐次適用されません。同じグループの全行を並列に評価します。

### 5.3 各ステージの詳細

#### 5.3.1 `mark_initial_flags()` — ドラマCD

- 意図: `ARTIST` が `ドラマCD` の曲を除外する。
- 実装: `(ARTIST == DRAMA_CD_ARTIST) & (TITLE != "")` で `flag=True`。
- `DRAMA_CD_ARTIST` は `normalize_text("ドラマCD")` で生成するため、`normalize_tracks()` 後の `ドラマcd` と一致します（A-1）。
- `TITLE` が空の行は常に残すため、`ARTIST` が `ドラマCD` でも除外しません。
- 統合テスト `test_deduplicate_flags_drama_cd_tracks` が、パイプライン全体を通してドラマCDが除外されることを検証します。

#### 5.3.2 `mark_duplicate_titles()` — 完全一致重複

- 並び替え: `TITLE` 昇順、`is_remaster` 降順、`is_live` 昇順、`date_key` 降順（安定ソート）
- 判定: `TITLE` が空でない行のうち、`(TITLE, ARTIST)` の重複の**並び替え後の2件目以降**を `flag=True`
- 残す優先順位:
  1. リマスター（`is_remaster=1`）
  2. 非ライブ（`is_live=0`）
  3. `date_key` が新しい
  4. 同点なら元の入力順

```mermaid
flowchart LR
    A["TITLE 昇順"] --> B["is_remaster 降順<br/>リマスター優先"]
    B --> C["is_live 昇順<br/>非ライブ優先"]
    C --> D["date_key 降順<br/>新しい順"]
    D --> E["duplicated で<br/>先頭以外を flag"]
```

注意点:

- `is_remaster` は `mark_duplicate_titles` より前に作ります。リマスター版は新しい通常版より優先されます。
- 同じタイトル・アーティストでも、別録音・別演奏なら区別できません。音声指紋は使っていません。
- `TITLE` が空の行は判定対象外です。

#### 5.3.3 `date_key` による日付比較

`normalize_tracks()` が `DATE` から比較用の `date_key`（`YYYY-MM-DD`）を作ります。

| `DATE` の値 | `date_key` |
|---|---|
| `YYYY-MM-DD`（実在する日付） | そのまま |
| `YYYY` | `YYYY-01-01` |
| `0000-00-00`（欠損） | `0000-01-01`（最古） |
| 解釈できない値・`0000` で始まる日付 | `0000-01-01` |

- `2021` と `2021-01-01` は同じ日付として扱い、同じ年では実日付付きのほうが新しくなります。
- 年・日付として解釈する数字は ASCII の `0`〜`9` のみです。全角数字などは解釈できない値として `0000-01-01` にします。
- `TITLE` が正規化後に空の行は、`DATE` タグの有無や値によらず `DATE` を `0000-00-00`、`date_key` を `0000-01-01` にします（C-1）。
- `DATE` で並べるすべての箇所（`mark_duplicate_titles`、`mark_version_duplicates` の先頭1曲の選択、`mark_duplicate_trans_titles`）で `date_key` を使います。
- レポートの `DATE` 列は元の表記を維持し、`date_key` は出力しません。

#### 5.3.4 `mark_version_duplicates()` — バージョン系の並列評価

グループキーは `title_group` と `ARTIST` です（A-2・A-4）。評価対象は `flag=False` かつ `TITLE` が空でない行だけです。

**カテゴリ**

各行は次の順に判定し、最初に該当したカテゴリにします（下位カテゴリから先に判定します）。

| 判定順 | カテゴリ | 条件 | 優先度 |
|---:|---|---|---:|
| 1 | インストゥルメンタル | `TITLE` が `INSTRUMENTAL_PATTERN` に一致 | 4（最低） |
| 2 | 別バージョン | `TITLE` が `ALTERNATE_VERSION_PATTERN` に一致 | 2 |
| 3 | ライブ版 | `TITLE` が `LIVE_TITLE_PATTERN` に一致、または `is_live == 1`（アルバム由来） | 3 |
| 4 | 通常版 | いずれにも該当しない | 1（最高） |

**グループ内の扱い**

- グループ内に通常版が1曲でもあれば、通常版をすべて残し、バージョン系（別バージョン・ライブ版・インストゥルメンタル）をすべて除外します。
- 通常版がなければ、残っている中で最も優先度の高いカテゴリ（数値が最小のカテゴリ）を特定し、そのカテゴリの行だけを候補として先頭1曲だけ残します。下位カテゴリの行はすべて除外します。
  - 同一カテゴリ内の先頭1曲は `is_remaster` 降順 → `is_live` 昇順 → `date_key` 降順 → 元の入力順（index 昇順）で決めます。
- 通常版は1グループに複数残り得ます。通常版同士の重複は完全一致重複と変換後タイトル重複のステージで処理します。

```mermaid
flowchart TD
    A["未フラグ・TITLE ありの行を<br/>title_group + ARTIST でグループ化"] --> B["各行のカテゴリを判定"]
    B --> C{"通常版がある?"}
    C -->|はい| D["通常版をすべて残し<br/>バージョン系を除外"]
    C -->|いいえ| E["最も優先度の高いカテゴリを特定"]
    E --> F["そのカテゴリの行だけを候補に<br/>優先順位で先頭1曲を残し<br/>他は除外"]
```

**グループ構成ごとの結果（同一グループ・同一アーティスト）**

| グループ構成 | 結果 |
|---|---|
| 通常版 + カラオケ + ライブ | 通常版が残る |
| カラオケ + ライブ | ライブの先頭1曲が残る（カラオケは除外） |
| カラオケ + 別バージョン | 別バージョンの先頭1曲が残る |
| カラオケのみ | 先頭1曲だけ残る |
| ライブのみ | ライブの先頭1曲が残る |
| 別バージョンのみ | 別バージョンの先頭1曲が残る |
| 通常版のみ（複数） | 通常版をすべて残す（重複は完全一致・変換後タイトル重複で処理） |

注意点:

- インストゥルメンタルも他のバージョン系と同じく「通常版がなければ先頭1曲を残す」対象です（A-3）。全曲一致時に全曲残す例外はありません。
- 同じ `title_group` でも `ARTIST` が異なれば別グループとして評価します。別アーティストのボーカル版を理由にカラオケ版が除外されることはありません。
- グループ内の比較対象は未フラグの行だけです。すでに完全一致重複などで除外された行は、通常版であっても「通常版がある」と判定する材料に含めません。
- 全曲一致時に残すのは、明確な「最良版」ではなく上記の優先順位で選んだ1曲です。

#### 5.3.5 `mark_remastered()` — リマスター列

- `TITLE` が `remaster` / `remastered` / `aufwachen`（ASCII トークン境界付き）を含む場合に `is_remaster=1`。
- このステージ自体は `flag` を変更しません。
- `is_remaster` は完全一致重複・バージョン系の並列評価・変換後タイトル重複の並び替えで使われます。
- アルバム名の `remaster` は見ません。タイトルに `remaster` がないリマスター盤は `is_remaster=0` です。

#### 5.3.6 `mark_duplicate_trans_titles()` — 変換後タイトル重複

- 並び替え: `trans_title` 昇順、`flag` 昇順、`is_remaster` 降順、`is_live` 昇順、`date_key` 降順（安定ソート）
- 判定: `TITLE` が空でない行のうち、`(trans_title, ARTIST)` の重複の**並び替え後の2件目以降**を `flag=True`

```mermaid
flowchart LR
    A["trans_title<br/>昇順"] --> B["flag<br/>昇順<br/>未フラグ優先"]
    B --> C["is_remaster<br/>降順<br/>リマスター優先"]
    C --> D["is_live<br/>昇順<br/>非ライブ優先"]
    D --> E["date_key<br/>降順<br/>新しい順"]
    E --> F["duplicated で<br/>先頭以外を flag"]
```

注意点:

- `flag` が `is_remaster` より優先されます。すでに除外済みのリマスター版は復活しません。
- パート表記は `simplify_title()` で保護されるため、`song (part 1)` と `song (part 2)` は `trans_title` が異なり、このステージで重複とみなされません。
- `DATE` の比較には `date_key` を使います。
- `TITLE` が空の行は判定対象外です。
- 優先順位が同点の行の並びは、パイプラインでは前段 `mark_duplicate_titles` の `TITLE` 昇順を引き継ぎます（元のプレイリスト順ではありません）。単体で呼び出した場合は入力順です。

### 5.4 残す・除外するのまとめ

| ルール | グループキー | 残すもの | 除外するもの |
|---|---|---|---|
| ドラマCD | なし | `ARTIST` がドラマCDでない行、`TITLE` が空の行 | `ARTIST` がドラマCDで `TITLE` が空でない行 |
| 完全一致重複 | `TITLE`, `ARTIST` | リマスター → 非ライブ → 新しい `date_key` → 入力順の先頭 | それ以外の重複（`TITLE` が空の行は対象外） |
| インストゥルメンタル | `title_group`, `ARTIST` | 通常版があれば通常版。なければインストゥルメンタル以外の上位カテゴリ | 下位カテゴリの行（通常版がいればバージョン系すべて） |
| 別バージョン | `title_group`, `ARTIST` | 通常版があれば通常版。なければ別バージョンの先頭1曲 | 別バージョン（通常版がいれば通常版以外、いなければ先頭以外） |
| ライブ版（タイトル・アルバム） | `title_group`, `ARTIST` | 通常版があれば通常版。なければライブ版の先頭1曲 | ライブ版（通常版がいれば通常版以外、いなければ先頭以外） |
| 変換後タイトル重複 | `trans_title`, `ARTIST` | 未フラグ → リマスター → 非ライブ → 新しい `date_key` の先頭 | それ以外の重複（`TITLE` が空の行は対象外） |

### 5.5 実データでの除外内訳（旧実装時点・未再集計）

次の数値は旧実装（`8a2dfc1` に A-1 / A-5 を適用した状態）の実データ集計です。A-2〜C-6 の適用後は実データで再集計していません。並列評価へ移行したため、旧ステージ別の「新規除外」は現行の挙動とは対応しません。

| 旧ステージ | 新規除外（旧実装） | 累計除外（旧実装） |
|---|---:|---:|
| `mark_initial_flags` | 0 | 0 |
| `mark_duplicate_titles` | 124 | 124 |
| `mark_instrumentals` | 38 | 162 |
| `mark_live_versions` | 70 | 232 |
| `mark_alternate_versions` | 40 | 272 |
| `mark_remastered` | 0 | 272 |
| `mark_duplicate_trans_titles` | 33 | 305 |
| `mark_remaining_live_versions` | 2 | 307 |

旧実装では586曲中307曲を除外し、279曲を残しました。現行実装での件数は再集計が必要です。

### 5.6 最終的に残る曲の考え方

- 通常版がグループに1曲でも残っていれば、通常版はすべて残り、バージョン系は除外されます。
- 通常版がないグループでは、最も優先度の高いカテゴリから1曲だけ残ります。ライブ版・別バージョン・インストゥルメンタルしかない曲でも、グループに1曲しかなければその1曲が残ります。
- `TITLE` が空の行や読み取りに失敗した曲は、重複判定の対象外としてそのまま残ります。

---

## 6. 出力

### 6.1 判定結果 TSV

`write_report()` は `output/<プレイリスト名>.tsv` を出力します。

列の順序は固定的です（B-5）。

1. 固定列（この順）: `TITLE`、`ARTIST`、`ALBUM`、`DATE`、`flag`、`trans_title`、`base_title`、`title_group`
2. その他のタグ列: 列名の昇順。固定列・内部列と重複する列は含めない
3. 内部列（この順）: `path`、`is_live`、`is_remaster`

- 名前のない index 列は出力しません。
- `date_key` は比較専用の内部列なので出力しません。
- `group_pattern` 列はありません（`base_title` に置き換わりました）。
- `flag` は `True` / `False` の文字列として出力されます。
- 行の並び順: `title_group` 昇順、`flag` 昇順（同じグループ内では残す曲が先）。並び替えは安定ソートです。
- エンコーディングは UTF-8（BOM なし）です。

ヘッダー例:

```text
TITLE	ARTIST	ALBUM	DATE	flag	trans_title	base_title	title_group	GENRE	TRACKNUMBER	path	is_live	is_remaster
```

### 6.2 新しいプレイリスト

`write_playlist()` は元のプレイリストパスに、`flag=False` の曲だけを書き込みます。

- `df.sort_index()` で**入力時の順序**に戻してから書き込みます。
- 出力は `path` のみを1行1パスで並べたテキストで、各行は `\n` で終わります。
- ヘッダーはなく、パスのクォートも行いません（`playlist-mover` と同じ1行1パス扱い）。
- 出力は常に UTF-8（BOM 付き、`utf-8-sig`）です（C-5）。入力の BOM 有無にはよりません。
- 残す曲が0曲の場合も、BOM のみのファイルになります。
- 出力順はレポートの `title_group` 順ではなく、元のプレイリスト順です。
- `--dry-run` ではこの書き込みを行わず、元のプレイリストを変更しません。

### 6.3 元プレイリストの退避

`archive_playlist()` は、元のプレイリストを同じディレクトリの次の名前へ移動します（C-3）。

```text
OLD_<名前>_<YYYYMMDD-HHMMSS><拡張子>
```

- 例: `test.m3u8` → `OLD_test_20261227-153000.m3u8`
- 日時はローカル時刻です。
- 同じ秒に再実行して同名が既に存在する場合は、`OLD_test_20261227-153000-2.m3u8`、`-3` … と連番を付けます。既存ファイルは上書きしません。
- 単一プロセスでの実行を前提とし、複数プロセスが同時に退避する場合の競合は対象外です。

### 6.4 保存の順序と一時ファイル

`save_results()` は次の順に保存します（C-3）。

```mermaid
flowchart TD
    A["save_results"] --> B["レポート TSV を一時ファイルに書き出す"]
    B --> C["新しいプレイリストを一時ファイルに書き出す"]
    C --> D["元プレイリストを OLD_ 名へ移動"]
    D --> E["一時ファイルを正式な場所へ移動<br/>レポート → output/名前.tsv<br/>プレイリスト → 元のパス"]
```

- 一時ファイルは最終保存先と同じディレクトリに作り、`Path.replace()`（内部は `os.replace()`）で正式な場所へ移動します。
- 一時ファイルは通常のファイル作成と同じ権限（プロセスの umask 依存）で作ります。既存のレポートやプレイリストを置き換える場合は、元のファイルの権限を引き継ぎます。
- 1・2 の段階（一時ファイルへの書き出し）で失敗した場合は、元のプレイリストは変更せず、残っている一時ファイルを片付けます。
- 3 の後（4 の段階）で失敗した場合は、元のプレイリストは `OLD_` に残っているため復旧できます。完全なトランザクションではありませんが、元ファイルが失われることはありません。
- 失敗時は残っている一時ファイルを片付けます。
- `--dry-run` では `write_report()` だけを実行し、一時ファイル経由の保存・退避・新しいプレイリストの書き込みは行いません。

### 6.5 入力の文字コードとパスの扱い

- プレイリストは UTF-8（BOM 可）として読み込みます。`UnicodeDecodeError` になったら CP932 で読み直します（C-4）。
- タグを読めない行（http(s) URL、存在しないファイル、壊れたファイル、権限エラー、Unix で読んだ Windows のドライブパスなど）は、警告を出してその行をそのまま新しいプレイリストに残します（C-2）。
- Windows のパス（`E:\...`）を Unix で読む場合のパス変換は対象外で、読めない行として扱います。
- 入力パスが相対なら、プレイリストのディレクトリを基準に `resolve(strict=True)` します。存在しないファイルは読み取りエラーになります。
- 出力パスは、通常はプレイリストのディレクトリからの相対パスです。
- `relpath()` が `ValueError` を出す場合（Windows で異なるドライブなど）だけ、絶対パスを記録します。Unix では異なるマウント間でも `relpath()` が例外を出さないため、通常は相対パスのままです。
- パス計算は `playlist.path_for_playlist()` に共通化し、`metadata.read_track()` と `playlist-mover` の両方で使います。

---

## 7. 実データでの結果（旧実装時点の参考値）

この節の数値は、旧実装（`8a2dfc1` に A-1 / A-5 を適用した状態）で `test.m3u8` を集計した記録です。A-2〜C-6 を適用した現行実装では再集計していません。

### 7.1 基本集計（旧実装）

| 項目 | 値 |
|---|---:|
| 入力エントリ数 | 586 |
| タグ読み取り成功 | 586 |
| DataFrame 行数 | 586 |
| 欠落タグで落ちた行 | 0 |
| 除外 | 307 |
| 残存 | 279 |
| タイトルグループ数 | 271 |
| 除外が1曲もないグループ | 140 |
| 全曲除外されたグループ | 0 |
| 出力プレイリストの順序 | 入力順と一致 |

### 7.2 タイトルグループのサイズ（旧実装）

| グループサイズ | グループ数 |
|---:|---:|
| 1 | 137 |
| 2 | 62 |
| 3 | 27 |
| 4 | 18 |
| 5 | 10 |
| 6 | 7 |
| 7 | 5 |
| 8 | 2 |
| 9 | 2 |
| 11 | 1 |

### 7.3 日付の形式（旧実装）

| 形式 | 件数 |
|---|---:|
| `YYYY` | 322 |
| `YYYY-MM-DD` | 264（うち欠損の `0000-00-00` が1件） |

### 7.4 検証済みのこと

- リファクタリング前後（`8005ce8` と `aa8b223`）で、実プレイリストの出力がバイト単位で一致
- Windows でプレイリストが `C:`、音楽が `E:` にある場合も、絶対パスへのフォールバックで実行可能
- Ubuntu CI で lint、型チェック、テスト、セキュリティ検査が成功
- A-1 / A-5 の修正前後で、実プレイリストの最終結果（除外307曲・残存279曲）が一致
- A-5 の修正により、`ALTERNATE_VERSION_PATTERN` の誤一致9種類（`every night`、`forever mine`、`joy to the world` など）が解消
- A-2〜C-6 の適用後は、実データでの件数を再集計していない

---

## 8. 見直し項目の決定と現状

各項目の詳細な仕様は [docs/logic-decisions.md](logic-decisions.md) を参照してください。A-1 と A-5 は以前に対応済みで、残る項目もすべて実装しました。

### 8.1 優先度A: 判定結果に直接影響する項目

| ID | 項目 | 現状 |
|---|---|---|
| A-1 | ドラマCD判定が実質無効 | `DRAMA_CD_ARTIST = normalize_text("ドラマCD")` で正規化後の値と比較するよう修正済み |
| A-2 | インストゥルメンタル判定がアーティストを無視 | 並列評価のグループキーを `title_group` + `ARTIST` に統一 |
| A-3 | 全曲一致時の扱いがルールごとに不統一 | 並列評価に統合し、通常版がなければ最上位カテゴリの先頭1曲を残すよう統一 |
| A-4 | タイトルグループが推移的でない | ベースタイトルの完全一致によるグループ化に変更（`base_title`、`group_pattern` は廃止） |
| A-5 | 正規表現が部分一致する | `_token()` による ASCII トークン境界を導入済み |

### 8.2 優先度B: 判定の一貫性・説明可能性

| ID | 項目 | 現状 |
|---|---|---|
| B-1 | `DATE` が文字列で比較される | `date_key`（`YYYY-MM-DD`）に正規化して比較 |
| B-2 | 完全一致重複だけリマスター優先を持たない | `mark_remastered` を前倒しし、`is_remaster` 降順 → `is_live` 昇順 → `date_key` 降順に統一 |
| B-3 | `simplify_title()` が情報を落としすぎる可能性 | パート表記 `(part 1)`・`[part ii]`・`(#1)` などの括弧を残すよう変更 |
| B-4 | ルールの適用順と「未フラグ行だけを見る」挙動 | `mark_version_duplicates` でグループごとに並列評価。ドラマCD・完全一致重複で除外済みの行は評価対象外 |
| B-5 | 出力契約がデバッグ寄り | 固定列・その他タグ列（昇順）・内部列の順に出力。index 列なし、`date_key`・`group_pattern` は出力しない |

### 8.3 優先度C: 堅牢性・運用

| ID | 項目 | 現状 |
|---|---|---|
| C-1 | タグ欠損・タグ名の大文字小文字 | タグキーを大文字化し、欠損行も残す。`TITLE` が空の行は単独グループで常に残す |
| C-2 | 1ファイルのエラーで全体が止まる | `metadata.read_tracks()` で例外を捕捉し、空タグの `Track` として続行。警告と件数を標準エラーへ表示 |
| C-3 | `OLD_` の衝突と非トランザクション | タイムスタンプ付きの `OLD_` 名（衝突時は連番）に変更し、一時ファイル経由で保存 |
| C-4 | 入力形式の前提 | UTF-8 で読めない場合は CP932 にフォールバック。読めない行は C-2 と同様に空タグで残す |
| C-5 | 出力のエンコーディング・クォート | 新しいプレイリストは常に UTF-8 BOM 付き。パスのクォートは行わない |
| C-6 | dry-run がない | `--dry-run` を追加。レポート TSV の出力だけを行い、退避とプレイリスト書き換えを行わない |

---

## 9. 用語

| 用語 | 意味 |
|---|---|
| 完全一致重複 | 正規化後の `TITLE` と `ARTIST` が一致する重複 |
| 変換後タイトル重複 | `simplify_title()` 後の `trans_title` と `ARTIST` が一致する重複 |
| ベースタイトル | 末尾のバージョン表記・年号を除いた、タイトルグループ用のキー（`base_title`） |
| タイトルグループ | ベースタイトルが完全一致する行の集まり（`title_group`） |
| 通常版 | インストゥルメンタル・別バージョン・ライブ版のいずれにも該当しない曲 |
| バージョン系 | インストゥルメンタル・別バージョン・ライブ版の総称 |
| ライブ版（タイトル） | `TITLE` に `live` または `ライブ` を含む曲 |
| ライブ版（アルバム） | `ALBUM` に `come along` または `live` を含む曲（`is_live=1`） |
| 別バージョン | `ALTERNATE_VERSION_PATTERN` に一致する曲 |
| インストゥルメンタル | `INSTRUMENTAL_PATTERN` に一致する曲 |
| リマスター | `TITLE` に `remaster` / `remastered` / `aufwachen` を含む曲 |

---

## 10. 付録

### 10.1 パターン一覧

ASCII のトークンには `_token()` により `(?<![a-z0-9_])…(?![a-z0-9_])` が付きます。日本語のトークンには付けません。

| 定数 | トークン | 適用先 |
|---|---|---|
| `LIVE_ALBUM_PATTERN` | `come along`, `live` | `ALBUM` |
| `LIVE_TITLE_PATTERN` | `live`, `ライブ` | `TITLE` |
| `INSTRUMENTAL_PATTERN` | `instrumentals?`, `without vocals?`, `backing track`, `karaoke`, `inst`, `off vocal`, `vocalless`, `カラオケ`, `ヴォーカルレス` | `TITLE` |
| `ALTERNATE_VERSION_PATTERN` | `tv`, `short`, `singles?`, `remix(?:es)?`, `mix(?:es)?`, `wo`, `edit(?:ed)?`, `ver`, `style`, `another`, `versions?`, `recordings?`, `reprise`, `mode`, `ヴァージョン`, `バージョン` | `TITLE` |
| `REMASTER_PATTERN` | `remaster(?:ed)?`, `aufwachen` | `TITLE` |
| `_TRAILING_VERSION`（`base_title` 用） | 上記に `size` を加えた語、`size`、末尾の4桁年号（`19xx` / `20xx`） | `TITLE` の末尾 |

### 10.2 パイプライン擬似コード

```python
def deduplicate(tracks):
    df = build_dataframe(tracks)
    df = normalize_tracks(df)  # 正規化、date_key、trans_title、base_title
    df = add_title_groups(df)
    df = mark_initial_flags(df)
    df = mark_remastered(df)
    df = mark_duplicate_titles(df)
    df = mark_version_duplicates(df)
    return mark_duplicate_trans_titles(df)
```

### 10.3 実データ集計の条件

- 入力: `test.m3u8`（586曲、UTF-8 BOM、CRLF）
- 音楽ファイル: `E:\SynologyDrive\music` 配下
- Python 3.12、pandas 3.1.1、pytaglib、numpy、tqdm
- 旧実装の集計は `processing.py` の各ステージを順に適用し、ステージごとの `flag` の差分を数えたもの
- 「新規除外」は、そのステージで初めて `flag=True` になった曲数
- A-2〜C-6 の適用後の数値は未再集計
