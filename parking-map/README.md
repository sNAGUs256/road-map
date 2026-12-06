# 駐禁マップアプリ（Claude Code 引き継ぎ一式）

天白区周辺で、合法的に路上駐車できる可能性が高い道路をスマホ地図に色分け表示するアプリの材料一式。

## 中身

| パス | 内容 |
| --- | --- |
| `PLAN.md` | 実装プラン。Claude Code への指示文も末尾近くにある |
| `config.yaml` | エリア（範囲とデータの置き場所）と、距離などのパラメータ |
| `pipeline/` | フェーズ1の前処理（JARTIC＋道路縁 → `web/parking_<エリア>.json`） |
| `web/` | フェーズ2のスマホ向けWebアプリ（Leaflet、ビルド不要） |
| `prototype/prototype_pipeline.py` | 動作確認済みの試作パイプライン（JARTIC＋道路縁 → GeoJSON）。単体で動く |
| `data/jartic/aichi_kisei.csv` | JARTIC 交通規制情報（愛知県、2026年12月版、Shift_JIS、約363MB） |
| `data/fgd/` | 基盤地図情報 道路縁・道路構成線（メッシュ 523657・523750、2026年10月版） |
| `reference/*.webp` | チャットで作った確認用の地図（駐禁の分布、道幅による候補） |

## 始め方

1. このフォルダを Claude Code で開く
2. `PLAN.md` の「Claude Codeへの指示文」のコードブロックをそのまま貼る

試作だけ動かしたいとき:

```
pip install pandas numpy shapely
cd prototype
python prototype_pipeline.py --jartic ../data/jartic/aichi_kisei.csv --gml ../data/fgd/FG-GML-523657-RdEdg-20261001-0001.xml ../data/fgd/FG-GML-523750-RdEdg-20261001-0001.xml --out parking.geojson
```

1〜2分で `parking.geojson`（約50MB、5m区間ごと）ができる。

## 前処理を動かす（フェーズ1）

`data/` に JARTIC の CSV と基盤地図情報の GML を置いてから、このフォルダで次を実行する。

```
pip install -r requirements.txt
python pipeline/run_all.py
```

データがそろっているエリアごとに `web/parking_<エリア>.json` ができ、エリアの一覧 `web/areas.json` も更新される（アプリ専用の詰めた形式。説明は `pipeline/export.py` の先頭）。
エリアを1つだけ処理するときは `python pipeline/run_all.py --area otsu` のように指定する。途中結果は `data/cache/` に Parquet で保存されるので、
`config.yaml` の距離などを変えたときは `python pipeline/run_all.py --from 3` で道幅の推定から再実行すれば、CSVを読み直さずに済む（途中結果は `data/cache/<エリア>/`）。

| ステップ | スクリプト | やること |
| --- | --- | --- |
| 1 | `load_jartic.py` | CSV から範囲内・必要な規制だけを取り出す |
| 2 | `load_edges.py` | GML から「真幅道路」の道路縁を取り出す |
| 3 | `estimate_width.py` | 5mおきにレイを飛ばして道幅を測る（一番時間がかかる）。あわせて `corners.py` で交差点の角・曲がり角を探す |
| 4 | `classify.py` | 5m区間ごとに 駐禁・交差点付近 などを判定する。交差点の角から8m以内は、データがなくても「交差点付近」にする（法律で5m以内は駐停車禁止） |
| 5 | `export.py` | 同じ判定・ほぼ同じ道幅の区間をつないで `parking.json` に書き出す |

## アプリを見る（フェーズ2）

`web/` はファイルを開くだけではデータを読めないので、ローカルサーバーで開く。

```
cd web
python -m http.server 8000
```

ブラウザで http://localhost:8000 を開く。スマホの現在地は HTTPS（GitHub Pages など）でないと取れない。

## エリアを追加する

1. `config.yaml` の `areas:` に、エリア名・表示名・JARTIC の CSV・基盤地図情報のメッシュ・範囲（bbox）を書く
2. その県の JARTIC の CSV を `data/jartic/` に、範囲を含むメッシュの道路縁（RdEdg）を `data/fgd/` に置く
3. `python pipeline/run_all.py --area <エリア名>` を実行し、できた `web/parking_<エリア名>.json` と `web/areas.json` をコミットする

アプリは現在地が入っているエリアを自動で読み込む。⚙ の設定パネルからも切り替えられる。
公開サイトなので、範囲は市や区のまとまりくらいの広さにする（狭いと場所を特定されやすい）。

## データ更新

どちらのデータも毎月更新される。新しい版をダウンロードして `data/` を差し替え、パイプラインを再実行する。`data/` は git に入れないこと。
