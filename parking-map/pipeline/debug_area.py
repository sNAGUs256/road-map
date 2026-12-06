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
import pandas as pd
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


def print_rules_near(c, r):
    """地点の近くを通る JARTIC の規制（駐禁・横断歩道・一時停止・制限速度）を表示する"""
    from classify import parse_coords  # 「経度 緯度;…」→ 平面座標
    jt = pd.read_parquet(cache("jartic.parquet"))
    names = {"115": "駐車禁止", "85": "横断歩道", "63": "一時停止", "112": "最高速度"}
    rows = []
    for row in jt.itertuples():
        g = parse_coords(row.coords)
        geom = LineString(g) if len(g) >= 2 else (Point(g[0]) if g else None)
        if geom is not None and geom.distance(c) <= r:
            rows.append((names.get(row.code, row.code), row.speed or "", row.t_from or "", row.t_to or "",
                         round(geom.distance(c), 1)))
    print(f"近くの JARTIC の規制（半径{r:.0f}m以内）：{len(rows)} 件")
    for name, speed, t0, t1, d in sorted(rows, key=lambda x: x[-1])[:30]:
        extra = f"{speed}km/h" if name == "最高速度" else (f"時間 {t0 or '空欄'}〜{t1 or '空欄'}" if name == "駐車禁止" else "")
        print(f"  {name} {extra}（地点から{d}m）")
    hw = CONFIG["highway_speed"]
    if any(n == "最高速度" and s and float(s) >= hw for n, s, *_ in rows):
        print(f"  → 最高速度 {hw}km/h 以上の規制があるので、周囲 {CONFIG['highway_buf_m']}m は「自動車専用道路」として除外されています")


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

    c = Point(xy(a.lon, a.lat))
    print_rules_near(c, a.r)

    # 道幅の推定結果：近くの5m区間の数と道幅（測れた区間しか残らない）
    wd = pd.read_parquet(cache("widths.parquet"))
    near = wd[np.hypot(wd["mx"] - c.x, wd["my"] - c.y) <= a.r]
    print(f"道幅を測れた5m区間：{len(near)} 個（半径{a.r:.0f}m以内）",
          f"道幅の中央値 {near['w'].median():.1f}m" if len(near) else "")

    edges = load_edges.load()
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
