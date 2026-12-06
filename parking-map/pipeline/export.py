"""ステップ5：同じ判定・ほぼ同じ道幅が続く5m区間をつないで、GeoJSON に書き出す

試作は5m区間をそのまま出していて約50MBあった。ここでは
  ・同じ道路縁の上で連続している
  ・判定（cat）と時間帯が同じ
  ・道幅の差が merge_width_tol_m 以内
の区間を1本の線にまとめ、座標を丸めて小さくする。

  入力：data/cache/classified.parquet, data/cache/edges.parquet
  出力：config.yaml の output_geojson（web/parking.geojson）
"""
import json

import pandas as pd
from shapely.ops import substring

import load_edges
from common import CONFIG, lonlat, p


def runs(df):
    """まとめる区間のかたまり（ラン）を順に返す。各ランは行のリスト"""
    tol = CONFIG["merge_width_tol_m"]
    df = df.sort_values(["edge_id", "k"])
    cur, total = [], 0.0
    for row in df.itertuples(index=False):
        if cur:
            last = cur[-1]
            same = (row.edge_id == last.edge_id and row.k == last.k + 1   # 隣どうし
                    and row.cat == last.cat and row.t_from == last.t_from
                    and row.t_to == last.t_to and row.days == last.days
                    and abs(row.w - total / len(cur)) <= tol)              # 道幅が平均に近い
            if not same:
                yield cur
                cur, total = [], 0.0
        cur.append(row)
        total += row.w
    if cur:
        yield cur


def to_feature(run, edge):
    nd, simp = CONFIG["coord_decimals"], CONFIG["simplify_m"]
    seg = substring(edge, run[0].d0, run[-1].d1)  # 道路縁の、その部分だけを切り出す
    if simp:
        seg = seg.simplify(simp)
    coords = [list(lonlat(x, y, nd)) for x, y in seg.coords]
    first = run[0]
    props = {"cat": first.cat, "width_m": round(sum(r.w for r in run) / len(run), 1)}
    if first.cat == "time":
        props.update(time_from=first.t_from, time_to=first.t_to, days=first.days)
    return {"type": "Feature", "properties": props,
            "geometry": {"type": "LineString", "coordinates": coords}}


def main():
    df = pd.read_parquet(p(CONFIG["cache_dir"]) / "classified.parquet")
    # 空欄（None / NaN）は "" にそろえる。NaN どうしは == で等しくならず、区間がつながらないため
    df[["t_from", "t_to", "days"]] = df[["t_from", "t_to", "days"]].fillna("")
    edges = load_edges.load()
    feats = [to_feature(run, edges[run[0].edge_id]) for run in runs(df)]

    out = p(CONFIG["output_geojson"])
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f,
                  ensure_ascii=False, separators=(",", ":"))

    size_mb = out.stat().st_size / 1e6
    print(f"[export] 5m区間 {len(df)} → 線 {len(feats)} 本、{size_mb:.1f} MB → {out}")
    cats = pd.Series([f["properties"]["cat"] for f in feats]).value_counts()
    print(cats.to_string())


if __name__ == "__main__":
    main()
