"""パイプライン共通の処理：設定の読み込みと座標変換

各スクリプトはここから CONFIG（設定）と xy() / lonlat()（座標変換）を使う。
"""
import math
from pathlib import Path

import yaml

# parking-map/ フォルダ（config.yaml がある場所）
ROOT = Path(__file__).resolve().parent.parent


def load_config(path=None):
    """config.yaml を読んで dict で返す"""
    path = Path(path) if path else ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


CONFIG = load_config()


def p(rel):
    """config.yaml に書いた相対パスを、parking-map/ からの絶対パスにする"""
    return ROOT / rel


def cache(name):
    """中間ファイルのパス（フォルダがなければ作る）"""
    d = p(CONFIG["cache_dir"])
    d.mkdir(parents=True, exist_ok=True)
    return d / name


# ---- 範囲 ----
_b = CONFIG["bbox"]
W, E, S, N = _b["west"], _b["east"], _b["south"], _b["north"]
MARGIN = CONFIG["bbox_margin_deg"]


def in_bbox(lon, lat):
    """余白込みの範囲に入っているか"""
    return W - MARGIN <= lon <= E + MARGIN and S - MARGIN <= lat <= N + MARGIN


# ---- 座標変換（簡易的な等距円筒図法）----
# 範囲が数kmと狭いので、範囲の中心を原点にして
# 経度・緯度の差に「1度あたりのメートル」を掛けるだけで十分な精度が出る。
LAT0, LON0 = (S + N) / 2, (W + E) / 2
KX = 111320 * math.cos(math.radians(LAT0))  # 経度1度あたりの距離（m）。天白区で約91,000m
KY = 110950                                  # 緯度1度あたりの距離（m）


def xy(lon, lat):
    """経度・緯度 → 平面座標（m）"""
    return ((lon - LON0) * KX, (lat - LAT0) * KY)


def lonlat(x, y, nd=6):
    """平面座標（m）→ 経度・緯度（nd 桁に丸める）"""
    return (round(x / KX + LON0, nd), round(y / KY + LAT0, nd))
