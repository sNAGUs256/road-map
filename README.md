# 一時停止 取り締まりマップ

一時停止違反の取り締まりを受けやすい交差点を地図に表示するアプリ（開発中）。
プロジェクトの背景・方針・データの説明は `CLAUDE.md` にまとめてある。

## 始め方
1. このフォルダをClaude Codeで開く
2. 最初の指示の例：
   「CLAUDE.mdを読んで、ロードマップの2（OpenStreetMapから交差点の特徴量を作る）から始めて。
   まずは野並周辺で、目撃地点2か所と周りの交差点の特徴を比べたい」

## 事故データの再集計
```
pip install pandas numpy scipy requests
python scripts/build_accident_spots.py
```
