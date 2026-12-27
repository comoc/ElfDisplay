# ELFMonitor

Windows の画面の一部を切り出して、小型 USB モニタ（Elfcast、`05ac:12ad`）に 30fps で映します。

## 準備
- [Zadig](https://zadig.akeo.ie/) で `Elfcast`（USB ID `05AC 12AD`）に `WinUSB` を入れる（最初の 1 回だけ）
- [uv](https://docs.astral.sh/uv/) を入れる

## 使い方
`ELFMonitor.bat` をダブルクリックするか、次を実行します。
```
uv run elfmonitor.py
```
映したい範囲をドラッグすると始まります（縦横比は 240:296 に固定、Esc で取り消し）。Ctrl+C で止めます。

起動時に表示される `--region=X,Y,幅` を付けると、次から同じ範囲で始まります。
```
uv run elfmonitor.py --region=0,0,720
```

- 座標は物理ピクセルです。
- モニタを使えるのは 1 つのプログラムだけです。Chrome の送信ページは閉じてください。
- モニタが外れたときは待機し、つなぎ直すと自動で再開します。起動時にはモニタをつないでおいてください。
- 止めたあとも、最後の絵がモニタに残ります。

## テスト
```
uv run pytest
```

通信の仕様は [msonrm/elf-monitor](https://github.com/msonrm/elf-monitor) を参考にしました。`golden.txt` は、同リポジトリの `make_golden.js` の出力です。
