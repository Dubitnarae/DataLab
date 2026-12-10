"""SEM 분말 사진 해석: 눈금 읽기 + 입자 하나하나의 윤곽 크기·형상·위성·겹침. GUI와 분리된 순수 함수.

항목 정의는 docs/SEM_SPEC.md(2026-11-29 확정 D1~D8).
- 입자 위치는 Hough 원(구형 분말)으로 씨앗을 잡고, 원이 안 잡힌 덩어리는 거리 지도 최대점을 씨앗으로 더한다.
- 붙은 입자는 픽셀마다 (씨앗 중심 거리 − 씨앗 반지름)이 가장 작은 쪽으로 나눈다 → 형상은 원이 아니라 윤곽으로 잰다.
- 입자마다 면적·둘레·원 등가 지름·최대 Feret a·최소 Feret b(ISO 9276-6)를 픽셀로 저장하고,
  기준 크기(D1)·구형도 정의(D3)·찌그러짐 기준(D4)은 요약할 때 고른다(다시 잴 필요 없음).
"""

from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage as ndi

ANALYSIS_VERSION = "sem-4"

DEFAULTS = {
    "size_basis": "ecd",        # D1: ecd(원 등가 지름) | mean_ab((a+b)/2) | a | b
    "sphericity": "a/b",        # D3: a/b(1 이상) | b/a(0~1)
    "distorted_ab": 1.2,        # D4: a/b 가 이 값 이상이면 찌그러진 입자
    "satellite_ratio": 0.25,    # D5: 붙은 입자 지름이 큰 입자의 이 비율 이하면 위성
    "overlap_frac": 0.2,        # 테두리의 이 비율 이상이 다른 입자와 맞닿으면 겹침
    "min_particles": 5,         # 형상 통계에 넣을 최소 입자 수(고배율 사진 제외)
}
STRIP_FRAC = 0.90               # 정보 띠: 사진 아래 10 %
MIN_SAT_PX = 5                  # 찾을 수 있는 가장 작은 위성 지름(픽셀)
# 잘린 면(성형체 단면): 시험 사진 12장에서 잘린 면 안쪽 밝기 흔들림(중앙값 절대편차) 2~3, 아닌 곳 6 이상
# 잘린 면 씨앗(창, 열림, 표준편차 문턱): 두 번 찾아 합침 — 작은 창은 작은 면에, 큰 창은 큰 면에 강함
FLAT_PASSES = ((5, 11, 6), (9, 7, 7))
FACE_MAD = 4
FACE_SOLIDITY = 0.85            # 면적/볼록 껍질 면적
FACE_MIN_PX = 32                # 재는 가장 작은 면 지름(픽셀) — 바탕의 평평한 조각을 거름

# 사진 종류(SEM_SPEC 1절). 성형체 단면은 잘린 평평한 입자 면을 잰다. 벌크 기공률은 아직 없음.
COMPACT = "성형체 단면"
KINDS = ("분말 겉모습", "분말 단면", COMPACT, "벌크 단면", "기타")
MEASURED_KINDS = KINDS[:3]

_ocr = None


def guess_kind(path: str | Path) -> str:
    """파일 이름과 위 두 폴더 이름으로 종류를 추정(화면에서 바꿀 수 있음)."""
    p = Path(path)
    text = " ".join((p.stem, *p.parts[-3:-1])).lower()
    text = re.sub(r"sem\s*[(\[_&/+-]\s*(eds|edx)\)?", "sem", text)  # 장비 이름 'SEM(EDS)' 폴더는 EDS 맵이 아님
    if re.search(r"(?<![a-z])(eds|edx|map|mapping)(?![a-z])", text):
        return "기타"
    if re.search(r"성형|압분|compact", text):
        return COMPACT
    if re.search(r"단면|cross|polish|section", text):
        return "벌크 단면" if re.search(r"벌크|bulk|소결|sinter|적층", text) else "분말 단면"
    return "분말 겉모습"


def _dm3_gray(path: str | Path):
    """TEM .dm3 → 8비트 회색(0.5~99.5 % 밝기를 늘림). 명시야 TEM 은 바탕이 밝고 입자가 어두워 SEM 과 반대 →
    중앙값이 중간보다 밝으면 뒤집어 입자를 밝게.
    shortcut: 바탕 밝기로만 뒤집기를 정함, 입자가 화면 대부분을 덮은 명시야 사진은 틀릴 수 있음 — 그러면 뒤집기 칸을 만듦."""
    from datalab.io.dm3 import read_dm3

    d = read_dm3(path)
    lo, hi = np.percentile(d.image, [0.5, 99.5])
    g = np.clip((d.image - lo) / max(hi - lo, 1e-9) * 255, 0, 255).astype(np.uint8)
    if np.median(g) > 127:
        g = 255 - g
    return g, d


def load_gray(path: str | Path) -> np.ndarray:
    """한글 경로도 읽히게 np.fromfile 로 읽는다. TEM .dm3 도(_dm3_gray)."""
    if str(path).lower().endswith(".dm3"):
        return _dm3_gray(path)[0]
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"사진을 읽지 못함: {path}")
    return img


def _read_text(crop: np.ndarray) -> str:
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR  # 무거워서 처음 쓸 때만 불러온다
        _ocr = RapidOCR()
    big = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    res, _ = _ocr(cv2.cvtColor(big, cv2.COLOR_GRAY2BGR))
    return " ".join(r[1] for r in (res or []))


def read_scale(gray: np.ndarray) -> dict:
    """아래 띠의 눈금 막대(가장 긴 흰 가로줄) 픽셀 길이와 막대 왼쪽 숫자(µm)·배율(x500)로 µm/픽셀.

    띠 전체를 OCR 하면 글자가 붙어 실패하므로 막대 왼쪽만 잘라 읽는다(시험 59/60).
    shortcut: JEOL 정보 띠 형식 하나만 시험함, 다른 장비는 일괄 처리 때 형식별로 추가.
    """
    h = gray.shape[0]
    y0 = int(h * STRIP_FRAC)
    strip = gray[y0:]
    best, bx, by = 0, 0, 0
    for yy, row in enumerate(strip > 220):
        d = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
        s, e = np.where(d == 1)[0], np.where(d == -1)[0]
        if len(s):
            i = int((e - s).argmax())
            if e[i] - s[i] > best:
                best, bx, by = int(e[i] - s[i]), int(s[i]), yy
    out = {"y0": y0, "bar_px": best, "bar_um": None, "mag": None, "um_per_px": None, "text": ""}
    if best <= 20:
        return out

    def candidates(near, far):
        # 띠 뒤가 밝은 조직이어도 읽히게: 글자 줄만 좁게 잘라 흰 글자만 남김(여백 두 가지), 끝으로 넓게 원본 그대로
        tight = strip[max(0, by - 8):by + 28, max(0, bx + near[0]):max(0, bx + near[1])]
        if tight.size:
            ink = cv2.GaussianBlur(np.where(tight > 225, 0, 255).astype(np.uint8), (3, 3), 0)
            for pad in (30, 4):
                yield cv2.copyMakeBorder(ink, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
        wide = strip[max(0, by - 30):by + 30, max(0, bx + far[0]):max(0, bx + far[1])]
        if wide.size:
            yield wide

    texts = []
    for img in candidates((-150, -10), (-170, -5)):
        texts.append(_read_text(img))
        # 단위는 µ 가 자주 깨져 읽혀(%, i 등) nm·mm 가 아니면 µm. 눈금 숫자는 1·2·5 계열만 받아 오독을 거름
        m = re.search(r"(?<![\d.])([125]0*|0\.\d*[125])\s*(nm|mm|[^\d\s]{0,2}m)", texts[-1])
        if m:
            unit = m.group(2)
            if unit == "mm" and float(m.group(1)) > 5:  # SEM 눈금에 10mm 이상은 없음 — µ 를 m 으로 읽은 것
                unit = "µm"
            out["bar_um"] = float(m.group(1)) * {"nm": 0.001, "mm": 1000}.get(unit, 1)
            out["um_per_px"] = out["bar_um"] / best
            break
    um_text = texts[-1] if texts else ""
    texts = []
    for img in candidates((-310, -175), (-330, -150)):
        texts.append(_read_text(img))
        m = re.search(r"[xX×]\s*(\d{1,3}(?:[,.]?\d{3})*|\d+)", texts[-1])
        if m:
            out["mag"] = int(re.sub(r"\D", "", m.group(1)))
            break
    out["text"] = f"{um_text} / {texts[-1] if texts else ''}"
    return out


def foreground(gray: np.ndarray) -> np.ndarray:
    """밝은 입자 / 어두운 배경 → Otsu, 입자 안 어두운 무늬는 구멍 메우기."""
    _, fg = cv2.threshold(cv2.GaussianBlur(gray, (5, 5), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
    filled = ndi.binary_fill_holes(fg)
    holes, n = ndi.label(filled & ~fg)
    if not n or fg.all():
        return filled
    # 붙은 입자들이 둘러싼 진짜 빈틈은 메우지 않음: 배경만큼 어둡고 오목한 구멍(기공·무늬는 둥글거나 밝음)
    bg_level = float(gray[~filled].mean()) if not filled.all() else 0.0
    dark = bg_level + 0.25 * (float(gray[fg].mean()) - bg_level)
    for k, sl in enumerate(ndi.find_objects(holes), 1):
        m = holes[sl] == k
        area = int(m.sum())
        if area < 50 or float(np.median(gray[sl][m])) > dark:
            continue
        cnt, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        c = max(cnt, key=cv2.contourArea)
        if cv2.contourArea(c) < 0.8 * cv2.contourArea(cv2.convexHull(c)):
            filled[sl][m] = False
    return filled


def has_background(gray: np.ndarray, fg: np.ndarray) -> bool:
    """어두운 배경 위 입자 사진인가. 입자 표면만 찍은 고배율 사진은 Otsu 가 무늬를 둘로 갈라
    '배경'도 밝다(시험: 배경/입자 밝기 0.19~0.35 ↔ 표면 사진 0.64~0.72)."""
    if fg.all() or not fg.any():
        return False
    return float(gray[~fg].mean()) < 0.5 * float(gray[fg].mean())


def _seeds(gray: np.ndarray, fg: np.ndarray, dist: np.ndarray, min_r: int) -> list[tuple[float, float, float]]:
    """Hough 원 씨앗(x, y, r). 시험 코드(hough.py)의 거르기를 그대로: 원 안 90 % 이상 입자,
    바깥 1.1~1.3r 의 25 % 이상 배경(표면 무늬 가짜 원 제거), 큰 원 안에 중심이 든 원은 버림."""
    H, W = gray.shape
    cs = cv2.HoughCircles(cv2.medianBlur(gray, 5), cv2.HOUGH_GRADIENT_ALT, dp=1.5, minDist=min_r * 2,
                          param1=150, param2=0.75, minRadius=min_r, maxRadius=int(min(H, W) / 2))
    if cs is None:
        return []
    ref = []
    for x, y, r in cs[0]:
        # Hough 반지름은 테두리 밝은 띠 때문에 약 30 % 큼 → 중심 근처 거리 지도 최대값으로 다듬음
        k = max(2, int(0.8 * r))
        X0, Y0 = int(max(0, x - k)), int(max(0, y - k))
        win = dist[Y0:int(min(H, y + k + 1)), X0:int(min(W, x + k + 1))]
        if win.size and win.max() >= 2:
            iy, ix = np.unravel_index(win.argmax(), win.shape)
            ref.append((float(X0 + ix), float(Y0 + iy), float(min(win.max(), 1.2 * r))))
    keep = []
    for x, y, r in sorted(ref, key=lambda c: -c[2]):
        R = 1.3 * r
        X0, X1, Y0, Y1 = int(max(0, x - R)), int(min(W, x + R + 1)), int(max(0, y - R)), int(min(H, y + R + 1))
        yy, xx = np.mgrid[Y0:Y1, X0:X1]
        dd = (xx - x) ** 2 + (yy - y) ** 2
        inner, ring = dd <= (0.9 * r) ** 2, (dd >= (1.1 * r) ** 2) & (dd <= R ** 2)
        f = fg[Y0:Y1, X0:X1]
        if not inner.any() or f[inner].mean() < 0.9:
            continue
        if ring.any() and (~f[ring]).mean() < 0.25:
            continue
        if any(np.hypot(x - a, y - c) < 0.8 * (r + d) for a, c, d in keep):
            continue
        keep.append((x, y, r))
    return keep


def _extra_seeds(dist: np.ndarray, comp: np.ndarray, seeds: list, min_r: int = 6) -> list:
    """원 검출이 놓친 입자의 씨앗: 기존 원 밖의 거리 지도 최대점 중, 이웃 씨앗과의 사이가 잘록한 것.

    잘록함(중심을 잇는 선의 최소 거리값 < 0.8 r)을 보므로 길쭉한 입자 하나를 둘로 자르지 않는다.
    """
    work = dist.astype(np.float32).copy()
    for x, y, r in seeds:
        cv2.circle(work, (int(round(x)), int(round(y))), int(round(r)), 0, -1)
    out = list(seeds)
    while True:
        _, v, _, (x, y) = cv2.minMaxLoc(work)
        if v < min_r:
            return out[len(seeds):]
        cv2.circle(work, (x, y), int(round(v)), 0, -1)
        same = [s for s in out if comp[int(round(s[1])), int(round(s[0]))] == comp[y, x]]
        if not same:
            continue  # 씨앗 없는 덩어리는 find_particles 가 통째로 다룸
        sx, sy, _ = min(same, key=lambda s: np.hypot(x - s[0], y - s[1]) - s[2])
        n = int(np.hypot(x - sx, y - sy)) + 2
        line = dist[np.linspace(sy, y, n).round().astype(int), np.linspace(sx, x, n).round().astype(int)]
        if line.min() < 0.8 * v:
            out.append((float(x), float(y), float(v)))


def _drop_fragments(lab: np.ndarray) -> None:
    """한 입자가 떨어진 조각 여러 개면 가장 큰 것만 남기고, 나머지는 테두리를 가장 많이 맞댄 입자에(없으면 버림)."""
    H, W = lab.shape
    for k, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None:
            continue
        bits, n = ndi.label(lab[sl] == k, structure=np.ones((3, 3)))
        if n < 2:
            continue
        main = int(np.bincount(bits.ravel())[1:].argmax()) + 1
        y1, x1 = max(0, sl[0].start - 1), max(0, sl[1].start - 1)
        view = lab[y1:min(H, sl[0].stop + 1), x1:min(W, sl[1].stop + 1)]
        for j in range(1, n + 1):
            if j == main:
                continue
            ys, xs = np.nonzero(bits == j)
            piece = np.zeros(view.shape, bool)
            piece[ys + sl[0].start - y1, xs + sl[1].start - x1] = True
            around = view[ndi.binary_dilation(piece) & ~piece]
            around = around[(around != 0) & (around != k)]
            view[piece] = np.bincount(around).argmax() if len(around) else 0


def feret(points: np.ndarray) -> tuple[float, float, float]:
    """볼록 껍질 점들로 최대 Feret a, 최소 Feret b(가장 좁은 캘리퍼 폭 — 껍질 변 방향 중 하나), a 방향(도)."""
    hull = cv2.convexHull(points.reshape(-1, 1, 2).astype(np.float32)).reshape(-1, 2).astype(float)
    if len(hull) < 3:
        span = float(np.ptp(points, axis=0).max()) + 1
        return span, 1.0, 0.0
    d = np.linalg.norm(hull[:, None] - hull[None], axis=2)
    i, j = np.unravel_index(d.argmax(), d.shape)
    a = float(d[i, j])
    ang = float(np.degrees(np.arctan2(hull[j, 1] - hull[i, 1], hull[j, 0] - hull[i, 0]))) % 180
    e = np.roll(hull, -1, axis=0) - hull
    n = np.stack([-e[:, 1], e[:, 0]], 1) / np.maximum(np.linalg.norm(e, axis=1), 1e-9)[:, None]
    b = float(np.ptp(hull @ n.T, axis=0).min())
    # 픽셀 중심 사이 거리라 한 픽셀 모자람 → +1
    return a + 1, b + 1, ang


def _split_protrusions(lab: np.ndarray, satellite_ratio: float) -> dict[int, int]:
    """원 검출에 안 잡혀 큰 입자 윤곽에 붙어 버린 위성을 떼어 새 라벨로 바꾼다(lab 을 고침).

    입자마다 지름 × satellite_ratio 보다 가는 돌기를 열림 연산으로 깎고, 깎인 조각 중
    둥글고(내접원 반지름 ≥ 원 등가 반지름의 0.55, Feret a/b ≤ 2 — 테두리 거칠기·초승달 제외),
    테두리의 30 % 이상이 배경에 닿고(맞닿은 입자 사이 경계선 조각 제외), MIN_SAT_PX 이상이면 위성.
    반환: {위성 라벨: 붙은 큰 입자 라벨}.
    """
    H, W = lab.shape
    P = int(satellite_ratio * np.sqrt(H * W / np.pi)) + 2
    lp = np.pad(lab, P)  # 바깥은 배경(0)
    nxt = int(lab.max()) + 1
    out = {}
    for k, sl in enumerate(ndi.find_objects(lab)):
        if sl is None:
            continue
        rho = int(round(satellite_ratio * np.sqrt((lab[sl] == k + 1).sum() / np.pi)))  # 위성 최대 지름의 절반
        if rho < 2:
            continue
        y1, y2, x1, x2 = sl[0].start + P - rho - 1, sl[0].stop + P + rho + 1, sl[1].start + P - rho - 1, sl[1].stop + P + rho + 1
        L = lp[y1:y2, x1:x2]
        m = L == k + 1
        # scipy binary_opening 은 큰 원판에서 수십 초 걸림 → OpenCV
        body = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN,
                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rho + 1,) * 2)) > 0
        bits, n = ndi.label(m & ~body)
        if not n:
            continue
        dist = ndi.distance_transform_edt(bits > 0)
        bg = L == 0
        for j in range(1, n + 1):
            piece = bits == j
            r_eq = np.sqrt(piece.sum() / np.pi)
            if 2 * r_eq < MIN_SAT_PX or dist[piece].max() < 0.55 * r_eq:
                continue
            ys, xs = np.nonzero(piece)
            fa, fb, _ = feret(np.stack([xs, ys], 1))
            ring = ndi.binary_dilation(piece) & ~piece & ~body
            if fa / fb > 2 or bg[ring].sum() < 0.3 * max(ring.sum(), 1):
                # 위성이 아닌 가는 조각이 다른 입자에 닿으면 가려진 입자의 자투리 → 어느 입자에도 넣지 않음
                if dist[piece].max() >= 2 and ((L[ring] != 0) & (L[ring] != k + 1)).sum() >= 0.1 * ring.sum():
                    lab[ys + y1 - P, xs + x1 - P] = 0
                continue
            lab[ys + y1 - P, xs + x1 - P] = nxt
            out[nxt] = k + 1
            nxt += 1
    return out


def _measure(m: np.ndarray, sl: tuple, label: int, W: int, H: int) -> dict:
    """라벨 하나(m: sl 범위의 bool 마스크)의 크기·형상(픽셀)."""
    area = int(m.sum())
    ys, xs = np.nonzero(m)
    ys, xs = ys + sl[0].start, xs + sl[1].start
    edge = xs.min() <= 1 or ys.min() <= 1 or xs.max() >= W - 2 or ys.max() >= H - 2
    cnt, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cnt, key=cv2.contourArea)
    contour = c.reshape(-1, 2) + [sl[1].start, sl[0].start]
    a, b, ang = feret(contour)
    ecd = 2 * np.sqrt(area / np.pi)
    return {
        "label": label, "edge": edge, "cx": float(xs.mean()), "cy": float(ys.mean()),
        "area": area, "perimeter": float(cv2.arcLength(c, True)), "ecd": float(ecd),
        "a": a, "b": b, "angle": ang, "contour": contour,
        "weight": float(W * H / max((W - ecd) * (H - ecd), 1.0)),
    }


# ---------------------------------------------------------------- 손으로 고치기(SEM_SPEC 9절)
# 목록의 순서가 곧 id. satellite_of 는 id 를 가리키므로 고친 뒤에는 _recount 로 맞춘다.

def _recount(parts: list[dict]) -> None:
    for i, p in enumerate(parts):
        p["id"], p["satellites"] = i, 0
    for p in parts:
        if p["satellite_of"] is not None:
            parts[p["satellite_of"]]["satellites"] += 1


def add_particle(parts: list[dict], points, shape: tuple[int, int], ellipse: bool = False) -> dict | None:
    """테두리를 따라 찍은 점(x, y)으로 입자 하나를 끝에 더한다. shape 은 재는 영역(띠 제외)의 (높이, 너비).

    ellipse: 점이 5개 이상이면 타원으로 맞춤(둥근 분말 — 점을 이은 다각형은 면적이 작게 나옴).
    점이 3개 미만이거나 면적이 12픽셀 미만이면 None.
    """
    if len(points) < 3:
        return None
    H, W = shape
    pts = np.array(points, np.float32)
    m = np.zeros((H, W), np.uint8)
    if ellipse and len(pts) >= 5:
        box = cv2.fitEllipse(pts)
        if not np.isfinite([*box[0], *box[1]]).all() or max(box[1]) > 2 * max(H, W):
            return None  # 점이 거의 한 줄이면 타원이 발산함
        cv2.ellipse(m, box, 1, -1)
    else:
        cv2.fillPoly(m, [pts.round().astype(np.int32)], 1)
    ys, xs = np.nonzero(m)
    if len(xs) < 12:
        return None
    sl = (slice(int(ys.min()), int(ys.max()) + 1), slice(int(xs.min()), int(xs.max()) + 1))
    p = _measure(m[sl] > 0, sl, 0, W, H)
    p.update(satellite_of=None, satellites=0, contact=0.0, overlap=False)
    parts.append(p)
    _recount(parts)
    return p


def delete_particle(parts: list[dict], i: int) -> dict:
    """i번 입자를 뺀다. 거기 붙어 있던 위성은 보통 입자가 된다."""
    gone = parts.pop(i)
    for p in parts:
        s = p["satellite_of"]
        if s is not None:
            p["satellite_of"] = None if s == i else s - (s > i)
    _recount(parts)
    return gone


def toggle_satellite(parts: list[dict], i: int) -> bool:
    """위성이면 풀고, 아니면 테두리가 가장 가까운 다른 입자의 위성으로. 붙일 입자가 없으면 False."""
    p = parts[i]
    if p["satellite_of"] is not None:
        p["satellite_of"] = None
    else:
        others = [j for j, q in enumerate(parts) if j != i and q["satellite_of"] is None]
        if not others:
            return False
        big = min(others, key=lambda j: np.hypot(parts[j]["cx"] - p["cx"], parts[j]["cy"] - p["cy"])
                  - parts[j]["ecd"] / 2)
        for q in parts:
            if q["satellite_of"] == i:
                q["satellite_of"] = big
        p["satellite_of"], p["overlap"] = big, False
    _recount(parts)
    return True


def from_saved(meta: dict) -> dict:
    """DB 에 저장한 것(JSON)을 analyze 결과 모양으로."""
    parts = [{**p, "contour": np.array(p["contour"], np.int32)} for p in meta["particles"]]
    return {"scale": meta["scale"], "particles": parts, "face_pct": meta["face_pct"], "edited": meta["edited"]}


def near_size(parts: list[dict], um_per_px: float | None, size_um: float, basis: str = DEFAULTS["size_basis"],
              tol: float = 0.1) -> list[int]:
    """기준 크기가 size_um ± tol(D8: 10 %)인 입자 번호. 눈금이 없으면 빈 목록."""
    if not um_per_px:
        return []
    return [i for i, p in enumerate(parts) if abs(size_of(p, basis) * um_per_px - size_um) <= tol * size_um + 1e-9]


def _disk(d: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))


def _face_regions(g: np.ndarray, smooth: np.ndarray, win: int, opening: int, flat_sd: float):
    """평평한 곳을 씨앗으로 watershed 로 밝은 테두리까지 넓힌 영역 중 잘린 면 조건에 맞는 것.
    (입자 dict, 영역 slice, 마스크)를 차례로 낸다."""
    H, W = g.shape
    f = smooth.astype(np.float32)
    sd = np.sqrt(np.maximum(cv2.blur(f * f, (win, win)) - cv2.blur(f, (win, win)) ** 2, 0))
    flat = cv2.morphologyEx((sd < flat_sd).astype(np.uint8), cv2.MORPH_OPEN, _disk(opening))
    n, comp, st, _ = cv2.connectedComponentsWithStats(flat)
    seed_id = np.zeros(n, np.int32)
    ok = np.flatnonzero(st[:, cv2.CC_STAT_AREA] >= 0.4 * 20 ** 2)
    ok = ok[ok > 0]
    seed_id[ok] = np.arange(len(ok)) + 2  # 1 은 배경 씨앗
    mk = seed_id[comp].astype(np.int32)
    mk[cv2.dilate((mk > 0).astype(np.uint8), _disk(15)) == 0] = 1
    cv2.watershed(cv2.cvtColor(smooth, cv2.COLOR_GRAY2BGR), mk)
    mk[mk < 2] = 0
    # watershed 는 사진 맨 바깥 한 줄을 경계로 남김 → 가장자리 판정을 위해 안쪽 값으로 채움
    mk[0], mk[-1] = mk[1], mk[-2]
    mk[:, 0], mk[:, -1] = mk[:, 1], mk[:, -2]

    for k, sl in enumerate(ndi.find_objects(mk), 1):
        if sl is None:
            continue
        m = (mk[sl] == k).astype(np.uint8)
        d = int(2 * np.sqrt(m.sum() / np.pi))
        if d < FACE_MIN_PX:
            continue
        r = max(3, d // 6) | 1  # 붙은 혹 깎기
        opened = cv2.morphologyEx(np.pad(m, r), cv2.MORPH_OPEN, _disk(r))[r:-r, r:-r]
        n_c, cc, st_c, _ = cv2.connectedComponentsWithStats(opened)
        if n_c < 2:
            continue
        m = cc == 1 + int(st_c[1:, cv2.CC_STAT_AREA].argmax())
        if 2 * np.sqrt(m.sum() / np.pi) < FACE_MIN_PX:
            continue
        inner = g[sl][cv2.erode(m.astype(np.uint8), _disk(7)) > 0]
        if not inner.size or np.median(np.abs(inner - np.median(inner))) > FACE_MAD:
            continue
        p = _measure(m, sl, k, W, H)
        contour = p["contour"].astype(np.int32)
        hull = cv2.contourArea(cv2.convexHull(contour))
        if hull > 0 and cv2.contourArea(contour) / hull >= FACE_SOLIDITY:
            yield p, sl, m


def find_cut_faces(gray: np.ndarray, y0: int | None = None) -> tuple[list[dict], float]:
    """성형체 단면의 잘린 평평한 입자 면. 돌려줌: (입자 목록 — find_particles 와 같은 dict, 면 면적 비율 %).

    밝은 테두리를 가진 고른 회색 면만 남긴다(안쪽 밝기 FACE_MAD, 볼록도 FACE_SOLIDITY). 위성·겹침은 없음.
    면적 비율은 가장자리에 걸린 면까지 넣고, 크기 목록에서는 가장자리 면을 뺀다.
    shortcut: 띠는 사진 아래 10 % 를 통째로 제외. 시험은 KOREATECH JEOL 1280×960 사진 12장뿐이고,
    테두리가 흐리거나 바탕도 매끈한 저배율 사진은 면을 많이 놓친다 → 손으로 추가(3단계).
    """
    g = gray[:y0] if y0 else gray
    smooth = cv2.medianBlur(g, 5)
    found = [r for ps in FLAT_PASSES for r in _face_regions(g, smooth, *ps)]
    used = np.zeros(g.shape, bool)
    parts, face_area = [], 0
    # 두 번 찾은 같은 면은 하나만: 가장자리로 번지지 않은 것 우선, 그다음 큰 것
    for p, sl, m in sorted(found, key=lambda r: (r[0]["edge"], -r[0]["area"])):
        if used[sl][m].mean() > 0.3:
            continue
        used[sl][m] = True
        face_area += p["area"]
        if not p["edge"]:
            p.update(id=len(parts), satellite_of=None, satellites=0, contact=0.0, overlap=False)
            parts.append(p)
    return parts, 100.0 * face_area / g.size


def find_particles(gray: np.ndarray, y0: int | None = None, min_r: int = 3,
                   satellite_ratio: float = DEFAULTS["satellite_ratio"],
                   overlap_frac: float = DEFAULTS["overlap_frac"]) -> tuple[list[dict], np.ndarray]:
    """입자 목록(픽셀 단위)과 라벨 지도(0=배경, i+1=입자 i). 가장자리·띠에 걸린 입자는 뺀다.

    입자 dict: id, cx, cy, area, perimeter, ecd, a, b, angle, weight(가장자리 제외 보정),
    satellite_of(위성이면 붙은 큰 입자 id), satellites(붙은 위성 수), overlap(겹침), contact(맞닿은 테두리 비율),
    contour(윤곽 점 (n,2) 픽셀 x,y — 화면 표시용).
    """
    g = gray[:y0] if y0 else gray
    H, W = g.shape
    fg = foreground(g)
    if not has_background(g, fg):
        return [], np.zeros((H, W), np.int32)
    dist = cv2.distanceTransform(fg.astype(np.uint8), cv2.DIST_L2, 5)
    seeds = _seeds(g, fg, dist, min_r)
    comp, _ = ndi.label(fg)
    seeds += _extra_seeds(dist, comp, seeds)
    by_comp: dict[int, list[int]] = {}
    for k, (x, y, r) in enumerate(seeds):
        c = int(comp[int(round(y)), int(round(x))])
        if c:
            by_comp.setdefault(c, []).append(k)
    lab = np.zeros((H, W), np.int32)
    for c, sl in enumerate(ndi.find_objects(comp), 1):
        if sl is None:
            continue
        ys, xs = np.nonzero(comp[sl] == c)
        ys, xs = ys + sl[0].start, xs + sl[1].start
        ks = by_comp.get(c)
        if not ks:
            # 원이 안 잡힌 덩어리(찌그러진·불규칙 입자)는 통째로 입자 하나
            if dist[ys, xs].max() >= max(min_r, 2):
                seeds.append((float(xs.mean()), float(ys.mean()), float(dist[ys, xs].max())))
                lab[ys, xs] = len(seeds)
            continue
        # 붙은 입자 나누기: 픽셀마다 (씨앗 중심까지 거리 − 씨앗 반지름)이 가장 작은 씨앗.
        # 맞닿은 두 원은 접점에서 정확히 갈린다(거리 지도 유역 분할은 테두리 높이가 같아 옆 입자가 감싸 버림)
        S = np.array([seeds[k] for k in ks])
        cost = np.hypot(xs[:, None] - S[:, 0], ys[:, None] - S[:, 1]) - S[:, 2]
        lab[ys, xs] = np.array(ks)[cost.argmin(1)] + 1

    _drop_fragments(lab)
    sat_parent = _split_protrusions(lab, satellite_ratio)
    _drop_fragments(lab)  # 자투리를 뺀 뒤 끊긴 조각
    parts, objs = [], ndi.find_objects(lab)
    for k, sl in enumerate(objs):
        if sl is None:
            continue
        m = lab[sl] == k + 1
        if int(m.sum()) < 12:
            continue
        parts.append(_measure(m, sl, k + 1, W, H))
    by_label = {p["label"]: p for p in parts}

    # 맞닿은 이웃: 입자 테두리 픽셀 바로 옆(3×3)의 다른 라벨
    def neighbours(p):
        sl = objs[p["label"] - 1]
        y1, y2 = max(0, sl[0].start - 2), min(H, sl[0].stop + 2)
        x1, x2 = max(0, sl[1].start - 2), min(W, sl[1].stop + 2)
        L = lab[y1:y2, x1:x2]
        m = L == p["label"]
        border = m & ~ndi.binary_erosion(m)
        touch = {}
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                sh = np.roll(np.roll(L, dy, 0), dx, 1)
                for q in np.unique(sh[border]):
                    if q not in (0, p["label"]) and q in by_label:
                        touch.setdefault(int(q), np.zeros_like(border))
                        touch[int(q)] |= border & (sh == q)
        return {q: int(t.sum()) for q, t in touch.items()}, int(border.sum())

    nb = {p["label"]: neighbours(p) for p in parts}
    for p in parts:
        p["satellite_of"], p["satellites"] = None, 0
    # 위성: 맞닿은 이웃 중 가장 큰 입자보다 지름이 satellite_ratio 이하인 작은 입자
    # (윤곽에서 떼어 낸 조각은 붙어 있던 입자의 위성)
    for p in parts:
        if p["label"] in sat_parent:
            big = by_label.get(sat_parent[p["label"]])
        else:
            big = max((by_label[q] for q in nb[p["label"]][0]), key=lambda q: q["ecd"], default=None)
            if big is not None and p["ecd"] > satellite_ratio * big["ecd"]:
                big = None
        if big is not None:
            p["satellite_of"] = big["label"]
            big["satellites"] += 1
    # 겹침: 위성이 아닌 다른 입자와 맞닿은 테두리 비율
    for p in parts:
        touch, nborder = nb[p["label"]]
        c = sum(n for q, n in touch.items() if by_label[q]["satellite_of"] is None)
        p["contact"] = c / max(nborder, 1)
        p["overlap"] = p["satellite_of"] is None and p["contact"] >= overlap_frac
    # 가장자리 입자는 이웃 판정에만 쓰고 뺀다. 번호는 남은 입자 순서
    # (가장자리 입자에 붙은 위성도 같이 뺀다)
    kept = [p for p in parts if not p["edge"]
            and not (p["satellite_of"] is not None and by_label[p["satellite_of"]]["edge"])]
    ids = {p["label"]: i for i, p in enumerate(kept)}
    for i, p in enumerate(kept):
        p["id"] = i
        p["satellite_of"] = ids.get(p["satellite_of"]) if p["satellite_of"] is not None else None
    return kept, lab


def size_of(p: dict, basis: str = DEFAULTS["size_basis"]) -> float:
    """D1 기준 크기(픽셀)."""
    return {"ecd": p["ecd"], "mean_ab": (p["a"] + p["b"]) / 2, "a": p["a"], "b": p["b"]}[basis]


def sphericity(p: dict, kind: str = DEFAULTS["sphericity"]) -> float:
    """D3: a/b(1 이상) 또는 b/a(0~1)."""
    return p["a"] / p["b"] if kind == "a/b" else p["b"] / p["a"]


def _wmedian(v: np.ndarray, w: np.ndarray) -> float:
    o = np.argsort(v)
    c = np.cumsum(w[o]) / w.sum()
    return float(v[o][np.searchsorted(c, 0.5)])


def summarize(parts: list[dict], um_per_px: float | None, opts: dict | None = None) -> dict:
    """사진 한 장 요약(µm, 눈금이 없으면 픽셀). 위성은 입자 수에서 빼고, 겹친 입자는 형상 통계에서 뺀다."""
    o = {**DEFAULTS, **(opts or {})}
    s = um_per_px or 1.0
    main = [p for p in parts if p["satellite_of"] is None]
    shape = [p for p in main if not p["overlap"]]
    out = {"unit": "µm" if um_per_px else "px", "n": len(main), "n_shape": len(shape),
           "n_satellite": len(parts) - len(main), "shape_ok": len(shape) >= o["min_particles"],
           "min_satellite": MIN_SAT_PX * s, "size_basis": o["size_basis"], "sphericity_def": o["sphericity"]}
    if main:
        d = np.array([size_of(p, o["size_basis"]) * s for p in main])
        w = np.array([p["weight"] for p in main])
        out.update(size_min=float(d.min()), size_median=_wmedian(d, w), size_max=float(d.max()))
    if shape:
        ab = np.array([p["a"] / p["b"] for p in shape])
        sp = ab if o["sphericity"] == "a/b" else 1 / ab
        out.update(sphericity_mean=float(sp.mean()),
                   distorted_pct=float(100 * (ab >= o["distorted_ab"]).mean()),
                   satellite_pct=float(100 * np.mean([p["satellites"] > 0 for p in shape])),
                   satellites_per_particle=float(np.mean([p["satellites"] for p in shape])))
    return out


def analyze(path: str | Path, opts: dict | None = None, kind: str | None = None) -> dict:
    """사진 한 장: 눈금 + 입자 + 요약. 눈금을 못 읽으면 um_per_px=None(픽셀 단위 요약, 화면에서 직접 입력).
    kind 가 성형체 단면이면 입자 대신 잘린 면을 재고 face_pct(면 면적 비율 %)를 함께 돌려준다."""
    o = {**DEFAULTS, **(opts or {})}
    if str(path).lower().endswith(".dm3"):  # 아래 정보 띠·눈금 글자가 없고 픽셀 크기가 파일 안에 있음
        gray, d = _dm3_gray(path)
        sc = {"y0": gray.shape[0], "bar_px": 0, "bar_um": None, "mag": d.meta.get("배율"),
              "um_per_px": d.um_per_px, "text": "dm3 보정값"}
    else:
        gray = load_gray(path)
        sc = read_scale(gray)
    face_pct = None
    if kind == COMPACT:
        parts, face_pct = find_cut_faces(gray, sc["y0"])
    else:
        parts, _ = find_particles(gray, sc["y0"], satellite_ratio=o["satellite_ratio"], overlap_frac=o["overlap_frac"])
    return {"file": str(path), "scale": sc, "particles": parts, "face_pct": face_pct,
            "summary": summarize(parts, sc["um_per_px"], o), "analysis_version": ANALYSIS_VERSION}
