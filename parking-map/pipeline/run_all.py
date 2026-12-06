"""パイプラインを最初から最後まで順に実行する

使い方（parking-map/ フォルダで）:
  pip install -r requirements.txt
  python pipeline/run_all.py                       # データがそろっている全エリア
  python pipeline/run_all.py --area otsu           # 大津だけ
  python pipeline/run_all.py --area tenpaku --from 3   # 天白区を、ステップ3（道幅の推定）から

ステップ（中間ファイルはエリアごとに data/cache/<エリア>/ に置く）:
  1 load_jartic     JARTIC CSV → jartic.parquet
  2 load_edges      基盤地図情報 GML → edges.parquet
  3 estimate_width  道幅の推定 → widths.parquet
  4 classify        規制の判定 → classified.parquet
  5 export          つないで web/parking_<エリア>.json に書き出し、web/areas.json を更新
"""
import argparse
import time

import classify
import common
import estimate_width
import export
import load_edges
import load_jartic
from common import AREAS, CONFIG, p

STEPS = [load_jartic, load_edges, estimate_width, classify, export]


def has_inputs():
    """今のエリアの入力データ（JARTIC の CSV と GML）がそろっているか"""
    return p(CONFIG["jartic_csv"]).exists() and bool(load_edges.gml_paths())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--area", help=f"エリア名（{', '.join(AREAS)}）。省略するとデータがそろっている全エリア")
    ap.add_argument("--from", dest="start", type=int, default=1, help="何番目のステップから始めるか（1〜5）")
    a = ap.parse_args()

    t_all = time.time()
    for key in ([a.area] if a.area else AREAS):
        common.set_area(key)
        print(f"===== {CONFIG['name']}（{key}）=====")
        # エリアを名指ししていないときは、データがないエリアを飛ばす
        # （名指ししたときは、そのまま進めて load_jartic などに置き場所を案内させる）
        if not a.area and a.start == 1 and not has_inputs():
            print("  入力データがないので飛ばします（config.yaml の jartic_csv・fgd_gml を確認）\n")
            continue
        if not a.area and a.start > 1 and not (p(CONFIG["cache_dir"]) / key / "edges.parquet").exists():
            print("  まだ一度も処理していないので飛ばします（--from なしで実行してください）\n")
            continue
        for n, mod in enumerate(STEPS, 1):
            if n < a.start:
                continue
            t = time.time()
            mod.main()
            print(f"  （ステップ{n} {time.time() - t:.1f}秒）\n")
    print(f"完了：合計 {time.time() - t_all:.1f}秒")


if __name__ == "__main__":
    main()
