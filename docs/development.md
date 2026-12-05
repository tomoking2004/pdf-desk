# 開発

PDF Desk をソースから動かす手順、exe の作り方、コードの構成。アプリの紹介は、[README](../README.md) にある。

## ソースから動かす

conda 環境 `pdf-desk` を作り、依存パッケージを入れて、リポジトリの直下で起動する。

```
conda create -n pdf-desk -c conda-forge python=3.13
conda activate pdf-desk
pip install pillow pymupdf pywebview pytest ruff
python -m pdf_desk
```

テストは `python -m pytest`、書き方の検査は `python -m ruff check .` で走らせる（どちらもリポジトリの直下で）。設定とログの置き場は、環境変数 `PDF_DESK_DATA` でほかのフォルダに替えられる。

## exe を作る

`build.bat` をダブルクリックすると、数分で `dist\PDFDesk.exe` ができる。conda（Anaconda・Miniconda・Miniforge のどれか）が必要で、PATH と、ホームフォルダの直下の `anaconda3`・`miniconda3`・`miniforge3` から探す。conda 環境 `pdf-desk` を使い、無ければ作る。中間生成物は、リポジトリの外（`%LOCALAPPDATA%\PDFDesk\build`）に置く。

## 構成

画面は WebView2（pywebview）に映す HTML/CSS とビルド不要の JavaScript、PDF の処理は PyMuPDF。画面と処理は、この PC の中だけで待ち受ける HTTP サーバ（`127.0.0.1`、起動のたびに変わるトークン付き）でつながる。

```
build.bat             単体の exe を作る
pyproject.toml        依存パッケージと、pytest・ruff の設定
scripts/
  build.ps1           build.bat の中身
  make_icon.py        アイコン（icon.ico）を icon.svg と icon-small.svg から作る
pdf_desk/
  __init__.py         アプリの名前と版の番号（APP_NAME、__version__）
  __main__.py         起動点（python -m pdf_desk、exe）
  app.py              アプリの本体：サーバと窓
  server.py           画面のファイルを配り、画面からの依頼を受ける
  service.py          画面が頼めること（開く・書き出す・切り出す…）
  sources.py          机に載ったファイル
  export.py           書き出し（PDF・画像・SVG、分割、パスワード）
  cutout.py           ページの一部の切り出し
  figures.py          ページの中の図を見つける
  windows.py          Windows への頼みごと（使用中のファイル、エクスプローラー、明暗の設定、「送る」、窓の枠・アイコン・位置）
  settings.py         次の起動まで覚えておくこと
  errors.py           利用者に伝える失敗
  ui/                 画面（index.html、style.css、js/、アイコン）
tests/                処理とサーバのテストと、コードで日本語を書く場所の検査
```
