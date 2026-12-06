"""
警察庁の交通事故オープンデータ（本票）から、一時停止がらみの人身事故を
交差点ごとに集計して、CSVと地図HTMLを作るスクリプト。

使い方:
    pip install pandas numpy scipy requests
    python scripts/build_accident_spots.py

raw/ にCSVが無ければ自動でダウンロードする（各60MB前後）。
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
DATA = ROOT / "data"
WEB = ROOT / "web"

YEARS = range(2019, 2026)
URL = "https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{y}/honhyo_{y}.csv"

PREF_AICHI = 54
WARDS = {107: "昭和区", 108: "瑞穂区", 112: "南区", 114: "緑区", 115: "名東区", 116: "天白区"}
CLUSTER_RADIUS_M = 40  # この距離以内の事故は同じ交差点とみなす

# 列名（区切りは全角スペース）
C_YEAR = "発生日時　　年"
C_MONTH = "発生日時　　月"
C_HOUR = "発生日時　　時"
C_LAT = "地点　緯度（北緯）"
C_LON = "地点　経度（東経）"
SIGN = ["一時停止規制　標識（当事者A）", "一時停止規制　標識（当事者B）"]
MARK = ["一時停止規制　表示（当事者A）", "一時停止規制　表示（当事者B）"]
USE = ["都道府県コード", "市区町村コード", C_YEAR, C_MONTH, C_HOUR, C_LAT, C_LON] + SIGN + MARK


def download(year: int) -> Path:
    """本票CSVをraw/に保存（既にあればスキップ）"""
    RAW.mkdir(exist_ok=True)
    path = RAW / f"honhyo_{year}.csv"
    if not path.exists():
        print(f"ダウンロード中: {year}")
        r = requests.get(URL.format(y=year), timeout=300)
        r.raise_for_status()
        path.write_bytes(r.content)
    return path


def dms_to_deg(v: pd.Series) -> pd.Series:
    """度分秒を詰めた整数（例: 351234567）を10進の度に変換"""
    deg = v // 10**7
    minute = (v // 10**5) % 100
    sec = (v % 10**5) / 1000
    return deg + minute / 60 + sec / 3600


def load() -> pd.DataFrame:
    frames = [pd.read_csv(download(y), encoding="cp932", usecols=USE, low_memory=False) for y in YEARS]
    df = pd.concat(frames, ignore_index=True)
    for c in USE:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    df = df[(df["都道府県コード"] == PREF_AICHI) & df["市区町村コード"].isin(WARDS)].copy()

    # 標識が01〜08、または「止まれ」表示(21)があれば一時停止がらみ
    stop = pd.Series(False, index=df.index)
    for c in SIGN:
        stop |= df[c].between(1, 8)
    for c in MARK:
        stop |= df[c] == 21
    df = df[stop].copy()

    df["lat"] = dms_to_deg(df[C_LAT])
    df["lon"] = dms_to_deg(df[C_LON])
    df["ward"] = df["市区町村コード"].map(WARDS)
    return df.reset_index(drop=True)


def cluster(df: pd.DataFrame) -> pd.DataFrame:
    """近い事故をまとめて交差点単位にする（事故が密集している点から順に半径40mでまとめる）"""
    xy = np.c_[df.lon * 111320 * np.cos(np.radians(35.12)), df.lat * 110540]  # おおよそのメートル座標
    tree = cKDTree(xy)
    density = np.array([len(x) for x in tree.query_ball_point(xy, CLUSTER_RADIUS_M)])
    label = -np.ones(len(df), int)
    c = 0
    for i in np.argsort(-density):
        if label[i] >= 0:
            continue
        idx = [j for j in tree.query_ball_point(xy[i], CLUSTER_RADIUS_M) if label[j] < 0]
        label[idx] = c
        c += 1
    df["cl"] = label

    join = lambda x: ",".join(str(int(v)) for v in sorted(x))
    return df.groupby("cl").agg(
        lat=("lat", "mean"), lon=("lon", "mean"), n=("lat", "size"), yrs=(C_YEAR, "nunique"),
        ward=("ward", "first"), ylist=(C_YEAR, join), hours=(C_HOUR, join),
    ).reset_index().sort_values(["n", "yrs"], ascending=False)


def write_map(spots: pd.DataFrame, path: Path):
    """Leafletでスマホ向けの地図HTMLを書き出す"""
    pts = [dict(la=round(r.lat, 6), lo=round(r.lon, 6), n=int(r.n), y=int(r.yrs), w=r.ward, yl=r.ylist, h=r.hours)
           for r in spots.itertuples()]
    template = (WEB / "stop_sign_accident_map_2019_2025.html").read_text(encoding="utf-8")
    start = template.index("const P=") + len("const P=")
    end = template.index(";\nconst map")
    path.write_text(template[:start] + json.dumps(pts, ensure_ascii=False) + template[end:], encoding="utf-8")


if __name__ == "__main__":
    df = load()
    print("一時停止がらみの事故:", len(df), "件")
    spots = cluster(df)
    print("交差点数:", len(spots))
    DATA.mkdir(exist_ok=True)
    spots.to_csv(DATA / "stop_sign_accident_spots_2019_2025.csv", index=False, encoding="utf-8-sig")
    write_map(spots, WEB / "stop_sign_accident_map_2019_2025.html")
    print("完了")
