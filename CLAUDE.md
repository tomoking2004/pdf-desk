# PDF Desk

PDF と画像を一つの机に並べ、ページ単位で並べ替えて書き出す Windows 用アプリ。決定の記録は `.ledger/`、使い方は `docs/usage.md`、構成は `docs/development.md`。

## 走らせる

conda 環境 `pdf-desk` の Python を使う。UTF-8 で動かす指定と、キャッシュをリポジトリの中に残さない指定を付ける。

```
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
python -m pytest -p no:cacheprovider
python -m ruff check --no-cache .
python -m pdf_desk                                    # 本物の窓
python -m pdf_desk --serve --port <n> --token <t>     # 窓なしのサーバ（画面の確認用）
```

- `PDF_DESK_DATA` で一時フォルダを指すと、設定とログが `%LOCALAPPDATA%\PDFDesk` でなくそこへ行く。確かめるときは必ず指し、利用者の設定を書き換えない。
- exe は `cmd /c "<フルパス>\build.bat" < nul` で作る（数分かかる）。出来上がりは `dist\PDFDesk.exe`、中間生成物は `%LOCALAPPDATA%\PDFDesk\build`。

## 画面を確かめる

画面を直したら、動かして見てから済みとする。

- 窓なしのサーバを立て、ヘッドレスの Edge で `http://127.0.0.1:<n>/#<t>` を開いて撮る。ダイアログは出ないので、`/api/open` に `paths`、`/api/export` と `/api/cutout` に `path` を渡す（どれも POST で、トークンは `X-Desk-Token` ヘッダに入れる）。
- 本物の窓は、環境変数 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=<n>` を付けて起こすと、同じ手で操作できる（ドロップは `Input.dispatchDragEvent`）。
- 窓を撮るときは `PrintWindow` でその窓だけを撮る。画面全体を写さない（利用者のほかの窓が写る）。
- 「送る」を確かめたら、作ったショートカット（`%APPDATA%\Microsoft\Windows\SendTo\PDF Desk.lnk`）を消して、元の状態に戻す。

## 書き方

- コードの注釈・docstring・識別子は英語。日本語を書いてよいのは、利用者に見せる文字列と、利用者の打つ文字を受ける正規表現だけ（`tests/test_language.py` が検査する）。利用者に見せる失敗は `UserError` で表し、何が起きたかを一文で伝える。理由か次にすることが分かるなら、二文目に添える。
- `pdf_desk/ui/style.css` の値は `:root` に定義し、規則はそれを参照する。`--desk` を変えたら `app.py` の `GROUND` も合わせる。
- 画面はビルド不要の ES モジュール。パッケージやバンドラを足さない。
- MuPDF はスレッド安全でない。文書に触れる所は `sources.LOCK` を握る。
- Python の行は 120 桁まで（全角は 2 桁に数える）。
