# 駐禁マップアプリ（Claude Code 引き継ぎ一式）

天白区周辺で、合法的に路上駐車できる可能性が高い道路をスマホ地図に色分け表示するアプリの材料一式。

## 中身

| パス | 内容 |
| --- | --- |
| `PLAN.md` | 実装プラン。Claude Code への指示文も末尾近くにある |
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

## データ更新

どちらのデータも毎月更新される。新しい版をダウンロードして `data/` を差し替え、パイプラインを再実行する。`data/` は git に入れないこと。
