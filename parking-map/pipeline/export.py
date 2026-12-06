"""ステップ5：同じ判定・ほぼ同じ道幅が続く5m区間をつないで、アプリ用のファイルに書き出す

試作は5m区間をそのまま GeoJSON で出していて約50MBあった。ここでは
  ・同じ道路縁の上で連続している
  ・判定（cat）と時間帯が同じ
  ・道幅の差が merge_width_tol_m 以内（駐禁・交差点付近は道幅で色が変わらないので見ない）
の区間を1本の線にまとめる。

さらに、GeoJSON は1本ごとに "type":"Feature" などの決まり文句が付いて大きいので、
アプリ専用の詰めた形式（parking.json）で書き出す。中身：
  {
    "v": 1,                       形式の版
    "scale": 100000,              座標の整数を 1/100000 度として読む（約1m）
    "origin": [経度, 緯度],        座標の基準点（整数。scale 倍した値）
    "kinds": [ {cat, time_from, time_to, days}, ... ]   判定の種類の一覧
    "f": [ [種類の番号, 道幅×10, x0, y0, dx1, dy1, dx2, dy2, ...], ... ]
  }
  1点目は基準点からの差、2点目以降は1つ前の点からの差（どれも整数）。
  アプリ（web/app.js の decode）で GeoJSON に戻して表示する。

  入力：data/cache/<エリア>/classified.parquet, edges.parquet
  出力：web/parking_<エリア>.json と、エリアの一覧 web/areas.json
    areas.json：[ {key, name, bbox: [西, 南, 東, 北], file}, ... ]。アプリはこれを見てエリアを選ぶ
"""
import json

import pandas as pd
from shapely.ops import substring

import load_edges
import common
from common import AREAS, CONFIG, area_from_args, cache, lonlat, p

SCALE = 100_000                # 座標を 1/100000 度（約1m）単位の整数にする
NO_WIDTH_CHECK = {"allday", "crossing"}  # 道幅を見ずにつなぐ判定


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
                    and (row.cat in NO_WIDTH_CHECK
                         or abs(row.w - total / len(cur)) <= tol))         # 道幅が平均に近い
                    # （道幅を測れなかった点は駐禁・交差点付近だけなので、道幅は見ずにつながる）
            if not same:
                yield cur
                cur, total = [], 0.0
        cur.append(row)
        total += row.w
    if cur:
        yield cur


def line_ints(run, edge):
    """ランの線の座標を、SCALE 倍した整数の (経度, 緯度) のリストにする（間引き・重複除去つき）"""
    seg = substring(edge, run[0].d0, run[-1].d1)  # 道路縁の、その部分だけを切り出す
    if CONFIG["simplify_m"]:
        seg = seg.simplify(CONFIG["simplify_m"])
    pts = []
    for x, y in seg.coords:
        lon, lat = lonlat(x, y, nd=8)
        q = (round(lon * SCALE), round(lat * SCALE))
        if not pts or q != pts[-1]:  # 丸めて同じ点になったものは1つにする
            pts.append(q)
    if len(pts) == 1:                # 5mの区間が1点に縮むことはまずないが、念のため線にする
        pts.append(pts[0])
    return pts


def main():
    df = pd.read_parquet(cache("classified.parquet"))
    # 空欄（None / NaN）は "" にそろえる。NaN どうしは == で等しくならず、区間がつながらないため
    df[["t_from", "t_to", "days"]] = df[["t_from", "t_to", "days"]].fillna("")
    edges = load_edges.load()

    origin = [round(common.LON0 * SCALE), round(common.LAT0 * SCALE)]
    kinds, kind_no = [], {}
    feats = []
    for run in runs(df):
        r0 = run[0]
        key = (r0.cat, r0.t_from, r0.t_to, r0.days) if r0.cat == "time" else (r0.cat,)
        if key not in kind_no:
            kind_no[key] = len(kinds)
            k = {"cat": r0.cat}
            if r0.cat == "time":
                k.update(time_from=r0.t_from, time_to=r0.t_to, days=r0.days)
            kinds.append(k)
        ws = [r.w for r in run if r.w == r.w]  # NaN（道幅を測れなかった点）を除く
        w10 = round(sum(ws) / len(ws) * 10) if ws else 0  # 道幅は 0.1m 単位の整数。0 は「測れなかった」
        pts = line_ints(run, edges[r0.edge_id])
        rec = [kind_no[key], w10, pts[0][0] - origin[0], pts[0][1] - origin[1]]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            rec += [bx - ax, by - ay]
        feats.append(rec)

    out = p(CONFIG["output_dir"]) / f"parking_{CONFIG['area']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "scale": SCALE, "origin": origin, "kinds": kinds, "f": feats}, f,
                  ensure_ascii=False, separators=(",", ":"))

    size_mb = out.stat().st_size / 1e6
    print(f"[export] 5m区間 {len(df)} → 線 {len(feats)} 本、{size_mb:.1f} MB → {out}")
    cats = pd.Series([kinds[r[0]]["cat"] for r in feats]).value_counts()
    print(cats.to_string())
    update_area_list()


def update_area_list():
    """web/areas.json（アプリが読むエリアの一覧）を、書き出し済みのファイルから作り直す"""
    cur = CONFIG["area"]
    items = []
    for key in AREAS:  # config.yaml の順
        common.set_area(key)
        f = f"parking_{key}.json"
        if (p(CONFIG["output_dir"]) / f).exists():
            b = CONFIG["bbox"]
            items.append({"key": key, "name": CONFIG["name"], "file": f,
                          "bbox": [b["west"], b["south"], b["east"], b["north"]]})
    common.set_area(cur)  # 元のエリアに戻す
    out = p(CONFIG["output_dir"]) / "areas.json"
    with open(out, "w", encoding="utf-8") as fp:
        json.dump(items, fp, ensure_ascii=False, indent=1)
    print(f"[export] エリア一覧 {[i['name'] for i in items]} → {out}")


if __name__ == "__main__":
    area_from_args()
    main()
