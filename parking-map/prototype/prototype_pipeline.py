"""駐禁マップ 試作パイプライン（チャットで動作確認済みの処理を1本にまとめたもの）

やること:
  1. JARTIC交通規制CSV（愛知県）から、駐禁・横断歩道・一時停止・速度60km/h以上を読む
  2. 基盤地図情報の道路縁（真幅道路）から道幅を推定する（5mおき・レイキャスト）
  3. 各5m区間を判定して GeoJSON に書き出す

使い方:
  pip install pandas numpy shapely
  python prototype_pipeline.py --jartic ../data/jartic/aichi_kisei.csv \
      --gml ../data/fgd/FG-GML-523657-RdEdg-20261001-0001.xml ../data/fgd/FG-GML-523750-RdEdg-20261001-0001.xml \
      --out parking.geojson

実行時間の目安: 1〜2分（CSV読み込みが大半）。
これは試作。PLAN.md のフェーズ1ではスクリプトを分割し、パラメータを config.yaml に出す。
"""
import argparse, json, math, re
import numpy as np
import pandas as pd
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
from shapely import ops, points, contains

# ---- パラメータ（PLAN.md「判定パラメータ」参照）----
BBOX = (136.955, 137.025, 35.095, 35.155)  # 西, 東, 南, 北（天白区周辺）
STEP = 5.0            # 道路縁上のサンプル間隔 m
RAY = 15.0            # 向かいの道路縁を探す最大距離 m
PARALLEL_DEG = 30     # 向かいの縁を「ほぼ平行」とみなす角度
NOPARK_BUF = 9.0      # 駐禁線から何m以内を駐禁扱いにするか
CROSS_BUF = 8.0       # 横断歩道・一時停止から除外する距離
HW_SPEED = 60         # この速度以上の道路は自動車専用道路として除外
HW_BUF = 30.0

W, E, S, N = BBOX
LAT0, LON0 = (S + N) / 2, (W + E) / 2
KX = 111320 * math.cos(math.radians(LAT0))
KY = 110950
xy = lambda lon, lat: ((lon - LON0) * KX, (lat - LAT0) * KY)
lonlat = lambda x, y: (round(x / KX + LON0, 6), round(y / KY + LAT0, 6))
M = 0.003  # bbox の余白（度）


def load_jartic(path):
    cols = ["共通規制種別コード", "規制場所の経度緯度", "規制時間1_開始", "規制時間1_終了",
            "規制曜日コード1", "速度", "意思決定廃止日"]
    df = pd.read_csv(path, encoding="cp932", dtype=str, usecols=cols)
    df = df[df["意思決定廃止日"].isna()]
    df = df[df["共通規制種別コード"].isin(["115", "85", "63", "112"])]

    def geom(s):  # JARTIC は「経度 緯度;経度 緯度…」
        return [xy(float(a), float(b)) for a, b in (t.split() for t in str(s).split(";") if len(t.split()) == 2)]

    def inbox(s):
        return any(W - M <= float(a) <= E + M and S - M <= float(b) <= N + M
                   for a, b in (t.split() for t in str(s).split(";") if len(t.split()) == 2))

    df = df[df["規制場所の経度緯度"].map(inbox)].copy()
    df["g"] = df["規制場所の経度緯度"].map(geom)
    return df


def lines(frame):
    return [LineString(g) for g in frame["g"] if len(g) >= 2]


def load_edges(paths):
    pat = re.compile(r"<RdEdg .*?<gml:posList>(.*?)</gml:posList>.*?<type>(.*?)</type>", re.S)
    edges = []
    for f in paths:
        for pos, typ in pat.findall(open(f, encoding="utf-8").read()):
            if typ != "真幅道路":
                continue
            v = np.array(pos.split(), dtype=float).reshape(-1, 2)  # 基盤地図情報は「緯度 経度」
            if not ((v[:, 1] >= W - M) & (v[:, 1] <= E + M) & (v[:, 0] >= S - M) & (v[:, 0] <= N + M)).any():
                continue
            if len(v) >= 2:
                edges.append(LineString([xy(lo, la) for la, lo in v]))
    return edges


def estimate_widths(edges):
    tree = STRtree(edges)
    cosmax = math.cos(math.radians(PARALLEL_DEG))
    recs = []
    for i, e in enumerate(edges):
        L = e.length
        for d in np.arange(STEP / 2, L, STEP):
            p = e.interpolate(d)
            p1, p2 = e.interpolate(max(d - 1, 0)), e.interpolate(min(d + 1, L))
            dx, dy = p2.x - p1.x, p2.y - p1.y
            n = math.hypot(dx, dy)
            if n == 0:
                continue
            tx, ty = dx / n, dy / n
            nx, ny = -ty, tx
            best = None
            for sgn in (1, -1):
                ray = LineString([(p.x + sgn * nx * .3, p.y + sgn * ny * .3),
                                  (p.x + sgn * nx * RAY, p.y + sgn * ny * RAY)])
                for j in tree.query(ray):
                    if j == i:
                        continue
                    o = edges[j]
                    hit = ray.intersection(o)
                    if hit.is_empty:
                        continue
                    hp = hit if hit.geom_type == "Point" else min(getattr(hit, "geoms", [hit]), key=lambda g: g.distance(p))
                    od = o.project(hp)
                    q1, q2 = o.interpolate(max(od - 1, 0)), o.interpolate(min(od + 1, o.length))
                    ox, oy = q2.x - q1.x, q2.y - q1.y
                    on = math.hypot(ox, oy)
                    if on == 0 or abs(tx * ox + ty * oy) / on < cosmax:
                        continue  # 平行でない縁（交差道路など）は無視
                    dist = p.distance(hp)
                    if best is None or dist < best[0]:
                        best = (dist, sgn)
            if best is None:
                continue
            w, sgn = best
            a, b = e.interpolate(max(d - STEP / 2, 0)), e.interpolate(min(d + STEP / 2, L))
            recs.append((p.x + sgn * nx * w / 2, p.y + sgn * ny * w / 2, w, a.x, a.y, b.x, b.y))
    return pd.DataFrame(recs, columns=["mx", "my", "w", "ax", "ay", "bx", "by"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jartic", required=True)
    ap.add_argument("--gml", nargs="+", required=True)
    ap.add_argument("--out", default="parking.geojson")
    a = ap.parse_args()

    jt = load_jartic(a.jartic)
    cz = jt[jt["共通規制種別コード"] == "115"]
    allday = (cz["規制時間1_開始"] == "0") & (cz["規制時間1_終了"] == "2400")
    np_all = ops.unary_union(lines(cz[allday])).buffer(NOPARK_BUF)
    tcz = cz[~allday]
    np_time = [(LineString(g).buffer(NOPARK_BUF), r["規制時間1_開始"], r["規制時間1_終了"], r["規制曜日コード1"])
               for g, (_, r) in zip(tcz["g"], tcz.iterrows()) if len(g) >= 2]
    cp = [Point(g[0]) if len(g) == 1 else LineString(g)
          for g in jt[jt["共通規制種別コード"].isin(["85", "63"])]["g"] if g]
    cross = ops.unary_union(cp).buffer(CROSS_BUF)
    sp = jt[(jt["共通規制種別コード"] == "112") & (pd.to_numeric(jt["速度"], errors="coerce") >= HW_SPEED)]
    hw = ops.unary_union(lines(sp)).buffer(HW_BUF)
    print("JARTIC 読み込み完了:", len(jt), "行")

    edges = load_edges(a.gml)
    print("道路縁:", len(edges), "本")
    r = estimate_widths(edges)
    print("サンプル:", len(r))

    mp = points(r.mx.values, r.my.values)
    r = r[~contains(hw, mp)].reset_index(drop=True)
    mp = points(r.mx.values, r.my.values)
    r["cat"] = "none"
    r.loc[contains(cross, mp), "cat"] = "crossing"
    r["t_from"] = None; r["t_to"] = None; r["days"] = None
    for poly, t0, t1, dcode in np_time:
        m = contains(poly, mp) & (r["cat"] == "none").values
        r.loc[m, ["cat", "t_from", "t_to", "days"]] = ["time", t0, t1, dcode]
    r.loc[contains(np_all, mp), "cat"] = "allday"

    feats = []
    for row in r.itertuples():
        props = {"cat": row.cat, "width_m": round(row.w, 2)}
        if row.cat == "time":
            props.update(time_from=row.t_from, time_to=row.t_to, days=row.days)
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "LineString",
                                   "coordinates": [lonlat(row.ax, row.ay), lonlat(row.bx, row.by)]}})
    json.dump({"type": "FeatureCollection", "features": feats}, open(a.out, "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    print("書き出し:", a.out, len(feats), "区間")
    print(r["cat"].value_counts().to_string())


if __name__ == "__main__":
    main()
