"""調査用：指定した地点の周りの道路縁と、見つけた「角」を GeoJSON に書き出す

灰色（交差点付近）にならない交差点の原因を調べるためのもの。
先に run_all.py を一度実行して data/cache/<エリア>/edges.parquet を作っておくこと。
エリアは、地点が範囲に入っているものを自動で選ぶ。

使い方（parking-map/ フォルダで）:
  python pipeline/debug_area.py 35.1234 136.9876
  → data/debug_area.geojson ができる（数十KB）

書き出すもの:
  kind=edge     道路縁（edge_id, 長さ）
  kind=corner   見つけた角の位置（how=bend：線が曲がっている / how=join：線どうしのつなぎ目）
  kind=end      道路縁の端点（gap_m：一番近い別の道路縁までの距離。0.5mより大きいと「つながっていない」扱い）
"""
import argparse
import json
import re
from collections import Counter

import numpy as np
from shapely.geometry import LineString, Point

import corners
import load_edges
import common
from common import AREAS, CONFIG, cache, in_bbox, lonlat, xy

# 種別を問わず、すべての道路縁（RdEdg）の座標と種別を取り出す
PAT_ALL = re.compile(r"<RdEdg .*?<gml:posList>(.*?)</gml:posList>.*?<type>(.*?)</type>", re.S)


def raw_types_near(lat, lon, r):
    """GML を直接読んで、地点の近くにある道路縁の種別ごとの本数を数える（真幅道路以外も）"""
    c = Point(xy(lon, lat))
    cnt = Counter()
    for f in load_edges.gml_paths():
        for pos, typ in PAT_ALL.findall(open(f, encoding="utf-8").read()):
            v = [float(t) for t in pos.split()]
            pts = [xy(v[i + 1], v[i]) for i in range(0, len(v) - 1, 2)]  # GML は「緯度 経度」
            g = LineString(pts) if len(pts) >= 2 else Point(pts[0])
            if g.distance(c) <= r:
                cnt[typ] += 1
    return cnt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lat", type=float)
    ap.add_argument("lon", type=float)
    ap.add_argument("--r", type=float, default=80, help="半径（m）")
    a = ap.parse_args()

    for key in AREAS:  # 地点が入っているエリアを探す
        common.set_area(key)
        if in_bbox(a.lon, a.lat):
            break
    else:
        raise SystemExit(f"({a.lat}, {a.lon}) はどのエリアの範囲にも入っていません。"
                         "緯度・経度の順で入れたか、config.yaml の bbox を確認してください。")
    print(f"エリア：{CONFIG['name']}（{CONFIG['area']}）")

    print("GML を直接見て、近くの道路縁を種別ごとに数えています…")
    for typ, n in raw_types_near(a.lat, a.lon, a.r).most_common():
        print(f"  {typ}: {n} 本")

    edges = load_edges.load()
    c = Point(xy(a.lon, a.lat))
    # 角の判定には隣の線も要るので、少し広めに取る
    ids = [i for i, e in enumerate(edges) if e.distance(c) <= a.r + 30]
    sub = [edges[i] for i in ids]
    win, deg = CONFIG["corner_window_m"], CONFIG["corner_deg"]
    ends = corners.junction_ends(sub, win, deg)

    feats = []
    add = lambda geom_type, coords, **props: feats.append(
        {"type": "Feature", "properties": props, "geometry": {"type": geom_type, "coordinates": coords}})

    for k, (i, e) in enumerate(zip(ids, sub)):
        if e.distance(c) > a.r:
            continue
        add("LineString", [lonlat(x, y) for x, y in e.coords], kind="edge", edge_id=i, length_m=round(e.length, 1))
        for d in corners.bends(e, win, deg):
            q = e.interpolate(d)
            add("Point", lonlat(q.x, q.y), kind="corner", how="bend", edge_id=i)
        for d in ends.get(k, []):
            q = e.interpolate(d)
            add("Point", lonlat(q.x, q.y), kind="corner", how="join", edge_id=i)
        for at in (e.coords[0], e.coords[-1]):
            P = Point(at)
            gap = min((o.distance(P) for j, o in enumerate(sub) if j != k), default=np.inf)
            add("Point", lonlat(*at), kind="end", edge_id=i, gap_m=round(float(gap), 2))

    out = cache("debug_area.geojson")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f, ensure_ascii=False)
    n = lambda kind: sum(f["properties"]["kind"] == kind for f in feats)
    print(f"道路縁 {n('edge')} 本、角 {n('corner')} 点、端点 {n('end')} 点 → {out}")


if __name__ == "__main__":
    main()
