"""ステップ3：道路縁の上に5mおきに点を取り、向かいの道路縁までの距離（道幅）を測る

やり方（レイキャスト）：
  点から、道路縁に垂直な方向（法線）の両側へ最大 ray_m の線（レイ）を伸ばし、
  ぶつかった道路縁のうち「ほぼ平行（parallel_deg 以内）」で一番近いものまでの距離を道幅とする。
  交差する道路の縁は平行でないので無視される。

  入力：data/cache/<エリア>/edges.parquet
  出力：data/cache/<エリア>/widths.parquet
    edge_id, k（その縁の何番目の点か）, d0, d1（5m区間の始点・終点。縁の始点からの距離）,
    w（道幅 m。向かいの縁が見つからず測れなかったら NaN）,
    mx, my（道路の中央付近の点。規制の判定に使う。道幅を測れなかったら道路縁の上の点）,
    corner（道路の中央の点が、交差点の角・曲がり角から近ければ True。corners.py 参照）
"""
import math

import numpy as np
import pandas as pd
from shapely.geometry import LineString
from shapely.strtree import STRtree

import corners
import load_edges
from common import CONFIG, area_from_args, cache


def direction(line, d, L):
    """線上の距離 d の地点での向き（単位ベクトル）。前後1mの点から求める"""
    p1, p2 = line.interpolate(max(d - 1, 0)), line.interpolate(min(d + 1, L))
    dx, dy = p2.x - p1.x, p2.y - p1.y
    n = math.hypot(dx, dy)
    return (0.0, 0.0) if n == 0 else (dx / n, dy / n)


def estimate(edges):
    step, ray_len = CONFIG["step_m"], CONFIG["ray_m"]
    cosmax = math.cos(math.radians(CONFIG["parallel_deg"]))
    tree = STRtree(edges)  # 近くの道路縁をすばやく探すための索引
    recs = []
    for i, e in enumerate(edges):
        L = e.length
        for k, d in enumerate(np.arange(step / 2, L, step)):
            pt = e.interpolate(d)
            tx, ty = direction(e, d, L)
            if tx == 0 and ty == 0:
                continue
            nx, ny = -ty, tx  # 法線（線に垂直な向き）
            best = None       # (距離, 向き +1/-1)
            for sgn in (1, -1):
                ray = LineString([(pt.x + sgn * nx * .3, pt.y + sgn * ny * .3),
                                  (pt.x + sgn * nx * ray_len, pt.y + sgn * ny * ray_len)])
                for j in tree.query(ray):
                    if j == i:
                        continue
                    o = edges[j]
                    hit = ray.intersection(o)
                    if hit.is_empty:
                        continue
                    # 複数点でぶつかったら一番近い点を使う
                    hp = hit if hit.geom_type == "Point" else min(
                        getattr(hit, "geoms", [hit]), key=lambda g: g.distance(pt))
                    ox, oy = direction(o, o.project(hp), o.length)
                    if (ox == 0 and oy == 0) or abs(tx * ox + ty * oy) < cosmax:
                        continue  # 平行でない縁（交差道路など）は無視
                    dist = pt.distance(hp)
                    if best is None or dist < best[0]:
                        best = (dist, sgn)
            if best is None:
                # 向かいの縁が見つからない（広すぎる道、湖や川沿いで片側に縁がない、交差点の口など）。
                # 道幅は分からないが、駐禁・交差点付近かどうかは判定できるので残しておく
                recs.append((i, k, max(d - step / 2, 0), min(d + step / 2, L), np.nan, pt.x, pt.y))
                continue
            w, sgn = best
            recs.append((i, k, max(d - step / 2, 0), min(d + step / 2, L), w,
                         pt.x + sgn * nx * w / 2, pt.y + sgn * ny * w / 2))
    df = pd.DataFrame(recs, columns=["edge_id", "k", "d0", "d1", "w", "mx", "my"])

    # 交差点の角・曲がり角の付近か（道路の中央の点で判定するので、T字路の向かい側も入る）
    cpts = corners.corner_points(edges, corners.find(edges))
    df["corner"] = corners.flag_near(df["mx"].values, df["my"].values, df["w"].fillna(0).values,
                                     cpts, CONFIG["corner_buf_m"])
    return df


def main():
    edges = load_edges.load()
    print(f"[estimate_width] 道路縁 {len(edges)} 本を計測中…")
    df = estimate(edges)
    out = cache("widths.parquet")
    df.to_parquet(out, index=False)
    print(f"[estimate_width] サンプル {len(df)} 点 → {out}")
    print(f"[estimate_width] うち道幅を測れなかった点 {int(df['w'].isna().sum())} 点（規制があるときだけ表示する）")
    print(f"[estimate_width] うち交差点の角・曲がり角の付近 {int(df['corner'].sum())} 点")
    print("道幅の分布（m）:", df["w"].describe(percentiles=[.1, .25, .5, .75, .9]).round(2).to_dict())


if __name__ == "__main__":
    area_from_args()
    main()
