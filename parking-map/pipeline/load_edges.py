"""ステップ2：基盤地図情報（GML）から「真幅道路」の道路縁を取り出し、平面座標（m）で保存する

  入力：config.yaml の fgd_gml（UTF-8。座標は「緯度 経度」の順。JARTIC と逆なので注意）
  出力：data/cache/<エリア>/edges.parquet（edge_id と、線の形を WKB という形式で保存）
"""
import glob
import re

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString

from common import CONFIG, area_from_args, cache, in_bbox, p, xy

# <RdEdg ...> の中の座標列（posList）と種別（type）を取り出す
PAT = re.compile(r"<RdEdg .*?<gml:posList>(.*?)</gml:posList>.*?<type>(.*?)</type>", re.S)


def read_edges(paths):
    edges = []
    for f in paths:
        text = open(f, encoding="utf-8").read()
        for pos, typ in PAT.findall(text):
            if typ != "真幅道路":
                continue
            v = np.array(pos.split(), dtype=float).reshape(-1, 2)  # 1列目が緯度、2列目が経度
            if len(v) < 2:
                continue
            if not any(in_bbox(lo, la) for la, lo in v):
                continue
            edges.append(LineString([xy(lo, la) for la, lo in v]))
    return edges


def gml_paths():
    """config.yaml の fgd_gml（ワイルドカードのリスト）に当てはまるファイルの一覧"""
    pats = CONFIG["fgd_gml"]
    pats = [pats] if isinstance(pats, str) else pats
    return sorted({f for pat in pats for f in glob.glob(str(p(pat)))})


def main():
    paths = gml_paths()
    if not paths:
        raise SystemExit(f"基盤地図情報の GML が見つかりません: {', '.join(CONFIG['fgd_gml'])}\n"
                         "data/fgd/ に置くか、config.yaml の fgd_gml を実際の場所に直してください。")
    print("[load_edges] 読むファイル:", *paths, sep="\n  ")

    edges = read_edges(paths)
    df = pd.DataFrame({"edge_id": range(len(edges)), "wkb": shapely.to_wkb(edges)})
    out = cache("edges.parquet")
    df.to_parquet(out, index=False)
    print(f"[load_edges] 道路縁 {len(edges)} 本 → {out}")


def load():
    """保存した道路縁を shapely の線のリストとして読み戻す（後のステップ用）"""
    df = pd.read_parquet(cache("edges.parquet"))
    return list(shapely.from_wkb(df["wkb"].values))


if __name__ == "__main__":
    area_from_args()
    main()
