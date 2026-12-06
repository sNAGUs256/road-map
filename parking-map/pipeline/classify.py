"""ステップ4：5m区間ごとに、規制の種類（cat）を判定する

判定（強い順。上のものが優先される）：
  1. 制限速度 highway_speed km/h 以上の線から highway_buf_m 以内 → 出力しない（自動車専用道路）
  2. 交差点の角・曲がり角から corner_buf_m 以内（estimate_width で判定済み）→ crossing
     （法律で駐停車禁止。駐禁の道路の線が脇道にはみ出して赤くなるのも、ここで灰色に上書きされる）
  2'. 終日駐禁の線から nopark_buf_m 以内                     → allday
  3. 横断歩道・一時停止から crossing_buf_m 以内               → crossing
  4. 時間指定駐禁の線から nopark_buf_m 以内                   → time（時間帯も持たせる）
  5. それ以外                                                → none（色分けはアプリ側で道幅から決める）
判定には、道路の中央付近の点（mx, my）を使う。
道幅を測れなかった点は、道路縁の上にあって道路の中心（JARTIC の線）から遠いので、
範囲を nowidth_extra_m だけ広げて判定する。

  入力：data/cache/<エリア>/jartic.parquet, data/cache/<エリア>/widths.parquet
  出力：data/cache/<エリア>/classified.parquet
"""
import numpy as np
import pandas as pd
from shapely import ops, points
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from common import CONFIG, area_from_args, cache, xy


def parse_coords(s):
    """「経度 緯度;経度 緯度…」→ 平面座標（m）のリスト"""
    out = []
    for t in str(s).split(";"):
        v = t.split()
        if len(v) == 2:
            out.append(xy(float(v[0]), float(v[1])))
    return out


def union_buffer(geoms, buf):
    """図形をまとめて1つにし、buf m 太らせる（空なら空の図形）"""
    return ops.unary_union(geoms).buffer(buf) if geoms else Point().buffer(0)


def is_allday(t_from, t_to):
    """規制時間が終日か。県によって書き方が違う：
    愛知県は「0〜2400」、滋賀県は空欄。「0000」や「0〜0」も終日とみなす"""
    blank = lambda v: v is None or (isinstance(v, float) and v != v) or str(v).strip() == ""
    if blank(t_from) and blank(t_to):
        return True
    try:
        f, t = int(str(t_from).strip()), int(str(t_to).strip())
    except ValueError:
        return False  # 読めない書き方は時間指定のまま（アプリでは安全側に、常に駐禁として表示）
    return f == 0 and t in (0, 2400)


def build_zones(jt):
    """JARTIC の規制から、判定に使う「範囲（ポリゴン）」を作る"""
    c = CONFIG["codes"]
    jt = jt.assign(g=jt["coords"].map(parse_coords))
    lines = lambda f: [LineString(g) for g in f["g"] if len(g) >= 2]

    # 駐禁：規制時間が終日（is_allday）なら終日、それ以外は時間指定
    cz = jt[jt["code"] == c["no_parking"]]
    allday_mask = cz.apply(lambda r: is_allday(r.t_from, r.t_to), axis=1).astype(bool)
    allday = union_buffer(lines(cz[allday_mask]), CONFIG["nopark_buf_m"])
    timed = [(LineString(r.g).buffer(CONFIG["nopark_buf_m"]), r.t_from, r.t_to, r.days)
             for r in cz[~allday_mask].itertuples() if len(r.g) >= 2]

    # 横断歩道・一時停止：点のものも線のものもある
    cp = [Point(g[0]) if len(g) == 1 else LineString(g)
          for g in jt[jt["code"].isin(c["crossing"])]["g"] if g]
    crossing = union_buffer(cp, CONFIG["crossing_buf_m"])

    # 高速な道路
    sp = jt[(jt["code"] == c["speed"]) &
            (pd.to_numeric(jt["speed"], errors="coerce") >= CONFIG["highway_speed"])]
    highway = union_buffer(lines(sp), CONFIG["highway_buf_m"])
    return allday, timed, crossing, highway


def point_index(r):
    """判定に使う点（道路の中央付近）の索引を作る。
    索引を使うと、図形の近くにある点だけを調べるので、全部の点を調べるより速い"""
    return STRtree(points(r["mx"].values, r["my"].values))


def inside(zone, idx):
    """zone（範囲）の中に入っている点なら True の配列。idx は point_sets() で作ったもの"""
    (tree, n), (wide_ids, wide_tree, extra) = idx
    mask = np.zeros(n, dtype=bool)
    mask[tree.query(zone, predicate="contains")] = True
    if wide_tree is not None:  # 道幅を測れなかった点は、範囲から extra m 以内なら入っているとみなす
        mask[wide_ids[wide_tree.query(zone, predicate="dwithin", distance=extra)]] = True
    return mask


def point_sets(r):
    """判定に使う索引：全部の点と、道幅を測れなかった点"""
    nw = r["w"].isna().values
    wide_ids = np.flatnonzero(nw)
    wide_tree = STRtree(points(r["mx"].values[nw], r["my"].values[nw])) if len(wide_ids) else None
    return (point_index(r), len(r)), (wide_ids, wide_tree, CONFIG["nowidth_extra_m"])


def classify(r, allday, timed, crossing, highway):
    r = r[~inside(highway, point_sets(r))].reset_index(drop=True)  # 1. 高速な道路を除く
    idx = point_sets(r)

    r["cat"] = "none"
    r.loc[inside(crossing, idx), "cat"] = "crossing"        # 3. 交差点まわり
    r["t_from"] = None
    r["t_to"] = None
    r["days"] = None
    for poly, t0, t1, dcode in timed:                       # 4. 時間指定駐禁（先に見つかったものを使う）
        m = inside(poly, idx) & (r["cat"] == "none").values
        r.loc[m, ["cat", "t_from", "t_to", "days"]] = ["time", t0, t1, dcode]
    r.loc[inside(allday, idx), "cat"] = "allday"            # 2'. 終日駐禁
    r.loc[r["corner"].values, "cat"] = "crossing"           # 2. 交差点の角が最優先
    r.loc[r["cat"] != "time", ["t_from", "t_to", "days"]] = None
    # 道幅を測れなかった点は、駐禁・交差点付近のときだけ残す（それ以外は色を決められない）
    r = r[r["w"].notna() | r["cat"].isin(["allday", "crossing"])].reset_index(drop=True)
    return r


def main():
    jt = pd.read_parquet(cache("jartic.parquet"))
    r = pd.read_parquet(cache("widths.parquet"))
    zones = build_zones(jt)
    n0 = len(r)
    r = classify(r, *zones)
    out = cache("classified.parquet")
    r.to_parquet(out, index=False)
    print(f"[classify] {n0} 点のうち、高速な道路の周りとして {n0 - len(r)} 点を除外 → {out}")
    print(r["cat"].value_counts().to_string())


if __name__ == "__main__":
    area_from_args()
    main()
