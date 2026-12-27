# ElfDisplay

[English](README.en.md)

Windows・macOS・Linux の画面の一部または NDI ソースを、小型 USB モニタ（Elfcast、`05ac:12ad`）に 30fps で映します。macOS には制限があります（[macOS](#macos) を参照）。

## 準備
- [uv](https://docs.astral.sh/uv/) を入れる

### Windows
- [Zadig](https://zadig.akeo.ie/) で `Elfcast`（USB ID `05AC 12AD`）に `WinUSB` を入れる（最初の 1 回だけ）

### macOS
- **macOS 27.2.1 では動作しません。** モニタは認識されますが、macOS が USB インターフェースの確保を拒否します（`sudo` でも、Chrome の WebUSB でも同じ）。ほかのバージョンでは未確認です。
- macOS の「画面収録」で、ターミナルまたは実行するアプリを許可する
- 初回のみ、USB デバイスへのアクセスに管理者権限が必要になる場合があります

### Linux
- X11 環境を推奨します（Wayland では画面の範囲選択や取得が制限される場合があります）
- 通常ユーザーで USB デバイスへアクセスできるよう、udev ルールなどを設定します。例:
  ```
  echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="05ac", ATTR{idProduct}=="12ad", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/99-elfcast.rules
  sudo udevadm control --reload-rules
  ```

## 使い方
Windows では `ElfDisplay.bat` をダブルクリックするか、次を実行します。macOS/Linux では次を実行します。
```
uv run elfdisplay.py
```
映したい範囲をドラッグすると始まります（縦横比は 240:296 に固定、Esc で取り消し）。Ctrl+C で止めます。

起動時に表示される `--region=X,Y,幅` を付けると、次から同じ範囲で始まります。
```
uv run elfdisplay.py --region=0,0,720
```

### NDI入力

利用可能な NDI ソースを一覧表示します。
```
uv run elfdisplay.py --list-ndi
```

NDI ソース名を指定して受信します。部分一致にも対応しています。
```
uv run elfdisplay.py --ndi="CAMERA"
```

ソース名を省略すると、最初に見つかったソースを使用します。
```
uv run elfdisplay.py --ndi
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
