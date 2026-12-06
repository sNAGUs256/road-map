"""パイプラインを最初から最後まで順に実行する

使い方（parking-map/ フォルダで）:
  pip install -r requirements.txt
  python pipeline/run_all.py              # 全部
  python pipeline/run_all.py --from 3     # ステップ3（道幅の推定）から。パラメータを変えて再実行するとき用

ステップ:
  1 load_jartic     JARTIC CSV → data/cache/jartic.parquet
  2 load_edges      基盤地図情報 GML → data/cache/edges.parquet
  3 estimate_width  道幅の推定 → data/cache/widths.parquet
  4 classify        規制の判定 → data/cache/classified.parquet
  5 export          つないで web/parking.geojson に書き出し
"""
import argparse
import time

import classify
import estimate_width
import export
import load_edges
import load_jartic

STEPS = [load_jartic, load_edges, estimate_width, classify, export]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=int, default=1, help="何番目のステップから始めるか（1〜5）")
    a = ap.parse_args()
    t_all = time.time()
    for n, mod in enumerate(STEPS, 1):
        if n < a.start:
            continue
        t = time.time()
        mod.main()
        print(f"  （ステップ{n} {time.time() - t:.1f}秒）\n")
    print(f"完了：合計 {time.time() - t_all:.1f}秒")


if __name__ == "__main__":
    main()
