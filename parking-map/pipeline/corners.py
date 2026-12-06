"""交差点の角・道路の曲がり角を見つける

道路交通法では「交差点の側端や道路のまがりかどから5m以内」は、標識がなくても駐停車禁止。
JARTIC の横断歩道・一時停止データだけでは、データのない交差点を除けないので、
道路縁の形から角を探す。

角とみなす場所：
  1. 道路縁が、前後 corner_window_m の間で corner_deg 以上向きを変える場所
     （交差点の角は、道路縁がほぼ90度曲がる。隅切り（角を斜めに切り落とした形）だと
       45度ずつ2回に分かれて曲がるので、前後8mくらいの範囲で見ないと角だと分からない）
  2. 道路縁の端が、別の道路縁につながっている場所のうち
     - 相手の「端」につながっていて、そこで corner_deg 以上折れている（角で線が分かれている場合）
     - 相手の「途中」にぶつかっている（T字路で、線が相手の縁に突き当たっている場合。相手側のその位置も角とする）
"""
import numpy as np
import shapely
from shapely.strtree import STRtree

from common import CONFIG

JOIN_M = 0.5  # 端どうしが何m以内なら「つながっている」とみなすか


def _unit(v):
    n = np.hypot(v[..., 0], v[..., 1])
    with np.errstate(invalid="ignore", divide="ignore"):
        return v / n[..., None], n


def _turn_deg(u1, u2):
    """向き u1 から u2 へ何度曲がるか（どちらも単位ベクトル）"""
    dot = np.clip((u1 * u2).sum(-1), -1, 1)
    return np.degrees(np.arccos(dot))


def bends(e, win, deg):
    """道路縁 e の中で大きく曲がっている位置（始点からの距離 m）の配列"""
    L = e.length
    if L < 2:
        return np.empty(0)
    s = np.arange(0, L + 1e-9, 1.0)  # 1mおきに調べる
    pts = lambda d: shapely.get_coordinates(shapely.line_interpolate_point(e, d))
    p0, p1, p2 = pts(np.maximum(s - win, 0)), pts(s), pts(np.minimum(s + win, L))
    u1, n1 = _unit(p1 - p0)   # 手前から来る向き
    u2, n2 = _unit(p2 - p1)   # 先へ進む向き
    ok = (n1 > win * 0.5) & (n2 > win * 0.5)  # 端の近くで片側が短すぎるところは判定しない
    t = np.where(ok, _turn_deg(u1, u2), 0)
    hit = t >= deg
    # 1つの角の前後では何mも続けて基準を超えるので、ひとかたまりの中で一番曲がっている1点だけを角とする
    peaks = []
    i = 0
    while i < len(s):
        if hit[i]:
            j = i
            while j + 1 < len(s) and hit[j + 1]:
                j += 1
            peaks.append(s[i + int(np.argmax(t[i:j + 1]))])
            i = j + 1
        else:
            i += 1
    return np.array(peaks)


def _outward(e, at_start, win):
    """端点から線の内側へ向かう向き（単位ベクトル）"""
    L = e.length
    a, b = (0.0, min(win, L)) if at_start else (L, max(L - win, 0))
    pa = shapely.get_coordinates(e.interpolate(a))[0]
    pb = shapely.get_coordinates(e.interpolate(b))[0]
    return _unit(pb - pa)[0]


def junction_ends(edges, win, deg):
    """端（とT字路の突き当たり）が角になっている道路縁：{edge番号: [角の位置(始点からの距離 m)]}"""
    tree = STRtree(edges)
    out = {}
    for i, e in enumerate(edges):
        if e.length < 1:
            continue
        if e.is_closed:
            # ブロックを1周する輪の線：始点と終点が同じ点。そこで折れていれば角
            if 180 - _turn_deg(_outward(e, True, win), _outward(e, False, win)) >= deg:
                out.setdefault(i, []).extend([0.0, e.length])
            continue
        for at_start in (True, False):
            P = shapely.Point(e.coords[0] if at_start else e.coords[-1])
            ui = _outward(e, at_start, win)
            corner = False
            for j in tree.query(P.buffer(JOIN_M)):
                if j == i:
                    continue
                o = edges[j]
                if o.distance(P) > JOIN_M:
                    continue
                d = o.project(P)
                if d <= JOIN_M or d >= o.length - JOIN_M:
                    # 相手の端につながっている：まっすぐ続いていれば角ではない
                    uj = _outward(o, d <= JOIN_M, win)
                    # まっすぐ続くなら ui と uj は逆向き（なす角180度）
                    if 180 - _turn_deg(ui, uj) >= deg:
                        corner = True
                else:
                    corner = True  # 相手の途中に突き当たっている（T字路）
                    out.setdefault(j, []).append(d)  # 突き当たられた相手側にも角の印を付ける
                if corner:
                    break
            if corner:
                out.setdefault(i, []).append(0.0 if at_start else e.length)
    return out


def find(edges):
    """各道路縁の角の位置のリスト（始点からの距離 m）を返す"""
    win, deg = CONFIG["corner_window_m"], CONFIG["corner_deg"]
    ends = junction_ends(edges, win, deg)
    return [np.concatenate([bends(e, win, deg), np.array(ends.get(i, []))])
            for i, e in enumerate(edges)]


def corner_points(edges, corner_pos):
    """角の位置を、平面座標（m）の点の配列 (n, 2) にする"""
    out = [shapely.get_coordinates(shapely.line_interpolate_point(e, pos))
           for e, pos in zip(edges, corner_pos) if len(pos)]
    return np.vstack(out) if out else np.empty((0, 2))


def flag_near(mx, my, w, cpts, buf):
    """道路の中央の点 (mx, my) が、どれかの角から近ければ True の配列を返す

    「近い」の基準は sqrt(buf² + (w/2)²)。道路の中央から角（道路の端にある）までは
    横方向に道幅の半分だけ離れているので、その分を足している。
    こうすると、道路に沿って角からおよそ buf m 以内の区間が対象になる。
    また、道路の中央で判定するので、T字路の向かい側（まっすぐな縁）も対象になる。
    """
    flag = np.zeros(len(mx), dtype=bool)
    if len(cpts) == 0 or len(mx) == 0:
        return flag
    r = np.sqrt(buf ** 2 + (np.asarray(w) / 2) ** 2)  # 区間ごとの基準
    centers = shapely.points(mx, my)
    tree = STRtree(shapely.points(cpts[:, 0], cpts[:, 1]))
    i, j = tree.query(centers, predicate="dwithin", distance=float(r.max()))
    dist = np.hypot(cpts[j, 0] - np.asarray(mx)[i], cpts[j, 1] - np.asarray(my)[i])
    flag[i[dist <= r[i]]] = True
    return flag
