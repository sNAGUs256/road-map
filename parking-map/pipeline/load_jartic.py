"""ステップ1：JARTIC 交通規制CSV から、対象範囲・必要な規制だけを取り出して Parquet に保存する

363MB の CSV を毎回読むと遅いので、ここで小さくしておく。
  入力：config.yaml の jartic_csv（Shift_JIS）
  出力：data/cache/<エリア>/jartic.parquet
"""
import pandas as pd

from common import CONFIG, area_from_args, cache, in_bbox, p

# 使う列（CSVの列名そのまま）
COLS = ["共通規制種別コード", "規制場所の経度緯度", "規制時間1_開始", "規制時間1_終了",
        "規制曜日コード1", "速度", "意思決定廃止日"]


def touches_bbox(coords):
    """「経度 緯度;経度 緯度…」のどれか1点でも範囲に入っていれば True"""
    for t in str(coords).split(";"):
        v = t.split()
        if len(v) == 2 and in_bbox(float(v[0]), float(v[1])):
            return True
    return False


def main():
    c = CONFIG["codes"]
    want = [c["no_parking"], c["speed"], *c["crossing"]]

    src = p(CONFIG["jartic_csv"])
    if not src.exists():
        raise SystemExit(f"JARTIC の CSV が見つかりません: {src}\n"
                         "data/jartic/ に置くか、config.yaml の jartic_csv を実際の場所に直してください。")

    parts = []
    # 一度に全部読むとメモリを食うので、10万行ずつ読む
    for chunk in pd.read_csv(src, encoding="cp932", dtype=str,
                             usecols=COLS, chunksize=100_000):
        chunk = chunk[chunk["意思決定廃止日"].isna()]             # 廃止済みの規制は除く
        chunk = chunk[chunk["共通規制種別コード"].isin(want)]      # 必要な規制だけ
        chunk = chunk[chunk["規制場所の経度緯度"].map(touches_bbox)]  # 範囲内だけ
        parts.append(chunk)
    df = pd.concat(parts, ignore_index=True)

    # 後のステップで扱いやすい列名にする
    df = df.rename(columns={
        "共通規制種別コード": "code", "規制場所の経度緯度": "coords",
        "規制時間1_開始": "t_from", "規制時間1_終了": "t_to",
        "規制曜日コード1": "days", "速度": "speed",
    }).drop(columns=["意思決定廃止日"])

    out = cache("jartic.parquet")
    df.to_parquet(out, index=False)
    print(f"[load_jartic] {CONFIG['name']}：{len(df)} 行 → {out}")
    print(df["code"].value_counts().to_string())


if __name__ == "__main__":
    area_from_args()
    main()
