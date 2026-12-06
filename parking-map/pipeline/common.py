"""パイプライン共通の処理：設定の読み込み、エリアの切り替え、座標変換

config.yaml にはエリアが複数ある。set_area("tenpaku") のようにエリアを選ぶと、
  ・CONFIG に、共通の設定＋そのエリアの設定（jartic_csv, fgd_gml, bbox, name）が入る
  ・xy() / lonlat() / in_bbox() が、そのエリア用の座標変換・範囲になる
各スクリプトは CONFIG と xy() などを使うだけで、どのエリアかを気にしなくてよい。
"""
import argparse
import math
from pathlib import Path

import yaml

# parking-map/ フォルダ（config.yaml がある場所）
ROOT = Path(__file__).resolve().parent.parent

with open(ROOT / "config.yaml", encoding="utf-8") as _f:
    _BASE = yaml.safe_load(_f)

AREAS = list(_BASE["areas"])  # エリア名の一覧（config.yaml に書いた順）
CONFIG = {}                   # 今のエリアの設定。set_area() で中身が入れ替わる

# 今のエリアの範囲と座標変換の係数（set_area() で決まる）
W = E = S = N = MARGIN = LAT0 = LON0 = KX = None
KY = 110950  # 緯度1度あたりの距離（m）


def set_area(key):
    """エリアを切り替える"""
    global W, E, S, N, MARGIN, LAT0, LON0, KX
    if key not in _BASE["areas"]:
        raise SystemExit(f"エリア「{key}」は config.yaml にありません。あるのは: {', '.join(AREAS)}")
    CONFIG.clear()
    CONFIG.update({k: v for k, v in _BASE.items() if k != "areas"})
    CONFIG.update(_BASE["areas"][key])
    CONFIG["area"] = key
    b = CONFIG["bbox"]
    W, E, S, N = b["west"], b["east"], b["south"], b["north"]
    MARGIN = CONFIG["bbox_margin_deg"]
    # 範囲が数kmと狭いので、範囲の中心を原点にして
    # 経度・緯度の差に「1度あたりのメートル」を掛けるだけで十分な精度が出る（簡易的な等距円筒図法）
    LAT0, LON0 = (S + N) / 2, (W + E) / 2
    KX = 111320 * math.cos(math.radians(LAT0))  # 経度1度あたりの距離（m）。天白区で約91,000m


def area_from_args(description=None):
    """スクリプトを単体で実行したとき用：--area でエリアを選ぶ（省略すると最初のエリア）"""
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--area", default=AREAS[0], help=f"エリア名（{', '.join(AREAS)}）")
    set_area(ap.parse_args().area)


def p(rel):
    """config.yaml に書いた相対パスを、parking-map/ からの絶対パスにする"""
    return ROOT / rel


def cache(name):
    """今のエリアの中間ファイルのパス（フォルダがなければ作る）"""
    d = p(CONFIG["cache_dir"]) / CONFIG["area"]
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def in_bbox(lon, lat):
    """余白込みの範囲に入っているか"""
    return W - MARGIN <= lon <= E + MARGIN and S - MARGIN <= lat <= N + MARGIN


def xy(lon, lat):
    """経度・緯度 → 平面座標（m）"""
    return ((lon - LON0) * KX, (lat - LAT0) * KY)


def lonlat(x, y, nd=6):
    """平面座標（m）→ 経度・緯度（nd 桁に丸める）"""
    return (round(x / KX + LON0, nd), round(y / KY + LAT0, nd))


set_area(AREAS[0])  # 最初は1つ目のエリア
