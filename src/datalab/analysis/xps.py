"""XPS 시료 비교표: Avantage 엑셀·처리 문서(.vgp)의 피크 표에서 시료마다 원자 %(Survey)와 성분별 면적 비를 모은다.

원자 %: 엑셀은 적힌 「Atomic %」, .vgp 는 면적 ÷ RSF × 에너지 보정(REL). Survey 피크끼리 다시 합 100 으로 맞춤 —
Avantage 는 Survey 와 원소 스캔을 한 표로 내면 둘을 합쳐 100 으로 나누기 때문(Survey 만 더하면 83~90).
성분 글자(O1s Scan A·B…)는 시료마다 다른 상태를 가리키므로 결합 에너지가 가까운 성분끼리 같은 열에 둔다.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from datalab.io import xps as xio
from datalab.io.curve import num

LINE = re.compile(r"([A-Z][a-z]?)(\d[spdf])(\d?)(?: \?+)?")  # Ag3d·Cu2p3·「Cu2p ???」. Auger(「Cu Augerline」)는 안 맞음
MINOR = {"p": "1", "d": "3", "f": "5"}  # 이중선 중 약한 쪽 — Avantage 도 정량에서 뺌
FAR = 1.3  # eV. 이보다 먼 성분은 같은 상태로 보지 않고 새 열(시료마다 전하 보정이 0.5 eV 안팎 다를 수 있어 넉넉히)


def rel_factor(ke: float) -> float:
    """Avantage 원자 % 의 에너지 보정. DOE 시료 18개 .vgp ↔ 엑셀 대조로 구함(16개 시료 574개 값 차이 ≤ 0.008 at.%).
    shortcut: 운동 에너지 415~1393 eV, Nexsa G2 현재 정량 설정에서만 확인 — 설정이 바뀌면 다시 맞춤."""
    v = math.log(ke / 1000)
    return math.exp(-0.75713 * v - 0.03783 * v * v)


def sample_key(path: Path) -> tuple[str, str]:
    """같은 시료의 파일들(_survey·_narrow 엑셀, .vgp, -csc-fit.vgp)을 묶는 (폴더, 시료 이름)."""
    return str(path.parent), re.sub(r"(_(survey|narrow|depth\w*)|-csc-fit)$", "", path.stem, flags=re.I)


def read_table(path: Path) -> tuple[bool, list[dict], list[dict]]:
    """(Survey 인지, 원자 % 를 낼 피크, 피팅 성분). 피크: name·be·area·at(상대값)."""
    if path.suffix.lower() == ".vgp":
        items = [{"name": p["name"], "be": xio.AL_KA - p["ke"], "area": p["area"], "n": p["n"],
                  "at": p["area"] / p["rsf"] * rel_factor(p["ke"]) if p["use"] and p["rsf"] > 0 else 0.0}
                 for p in xio.vgp_table(path)]
        ns = {xio.vgd_points(s) - 1 for s in xio.vgp_scans(path) if xio._survey(s.stem)}
        survey, main = True, [p for p in items if p["n"] in ns]  # 원소 스캔 원자 % 는 Survey 가 없으면 빈칸
    else:
        wb = xio._book(path)
        try:
            rows, survey = xio.peak_table(wb), any(map(xio._survey, wb.sheetnames))
        finally:
            wb.close()
        items = [{"name": p["Name"], "be": num(p.get("Peak BE")), "at": num(p.get("Atomic %")), "block": p["_block"],
                  "area": num(next((v for k, v in p.items() if k.startswith("Area (P)")), None))} for p in rows]
        main = [p for p in items if p["block"] == 0]
    return survey, [p for p in main if LINE.fullmatch(p["name"]) and p["at"] > 0], \
        [p for p in items if " Scan " in p["name"] and p["area"] > 0]


def atomic(peaks: list[dict]) -> dict[str, float]:
    """원소별 원자 %(합 100)."""
    tot, out = sum(p["at"] for p in peaks), {}
    for p in peaks:
        el = LINE.fullmatch(p["name"])[1]
        out[el] = out.get(el, 0.0) + 100 * p["at"] / tot
    return out


def states(items: list[dict]) -> dict[str, list[tuple[float, float]]]:
    """{"O1s": [(BE, 면적 비 %) BE 순]}. 이중선은 강한 쪽(Ag3d5·Cu2p3)만. 「Cu2p Scan E」처럼 어느 쪽인지 안 적힌 성분은
    약한 쪽 주 피크보다 높은 BE 면 약한 쪽의 것(963 eV 위성 등)으로 보고 뺌."""
    lines: dict[str, dict] = {}
    for p in items:
        m = LINE.fullmatch(p["name"].split(" Scan ")[0])
        if m:
            g = lines.setdefault(m[1] + m[2], {"minor": [], "keep": []})
            g["minor" if m[3] and MINOR.get(m[2][1]) == m[3] else "keep"].append((p["be"], p["area"], m[3]))
    out = {}
    for line, g in lines.items():
        edge = min((be for be, *_ in g["minor"]), default=math.inf)
        keep = sorted((be, a) for be, a, j in g["keep"] if j or be < edge)
        tot = sum(a for _, a in keep)
        if keep:
            out[line] = [(be, 100 * a / tot) for be, a in keep]
    return out


def _match(bes: tuple, centers: tuple) -> list[int | None]:
    """BE 순서를 지키며 성분을 열에 짝지음(거리 합 최소, FAR 안에 자리가 없을 때만 None = 새 열)."""
    @lru_cache(None)
    def best(i, j):
        if i == len(bes):
            return 0.0, ()
        new = best(i + 1, j)
        opts = [(10 * FAR + new[0], (None, *new[1]))]
        for k in range(j, len(centers)):
            if abs(bes[i] - centers[k]) > FAR:
                continue
            rest = best(i + 1, k + 1)
            opts.append((abs(bes[i] - centers[k]) + rest[0], (k, *rest[1])))
        return min(opts, key=lambda o: o[0])
    return list(best(0, 0)[1])


def align(samples: list[list[float]]) -> tuple[list[float], list[list[int]]]:
    """시료별 성분 BE 들 → (열마다 평균 BE, 시료별 열 번호). 한 시료의 두 성분은 같은 열에 안 들어감."""
    centers = sorted(max(samples, key=len, default=[]))
    for _ in range(5):  # 짝짓기 ↔ 평균 다시 계산
        for s in samples:
            centers = sorted(centers + [b for b, k in zip(s, _match(tuple(s), tuple(centers))) if k is None])
        hits: list[list[float]] = [[] for _ in centers]
        cols = [_match(tuple(s), tuple(centers)) for s in samples]
        for s, ks in zip(samples, cols):
            for b, k in zip(s, ks):
                hits[k].append(b)
        used = [k for k, h in enumerate(hits) if h]
        new = [sum(hits[k]) / len(hits[k]) for k in used]
        cols = [[used.index(k) for k in ks] for ks in cols]
        if new == centers:
            break
        centers = new
    return centers, cols


def _order(name: str):
    """같은 조건의 before·after 가 나란히, 숫자는 크기 순."""
    cond = re.sub(r"\b(before|after)\b", "", name, flags=re.I).strip().lower()
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", cond) if t], \
        bool(re.search(r"\bafter\b", name, re.I)), name


def compare(paths) -> tuple[dict[str, tuple[list[str], list[list]]], list[str]]:
    """({보기 이름: (열 머리, 줄들)}, 못 읽은 파일 안내). 첫 보기는 원자 %, 나머지는 원소 선마다 성분 면적 비.
    모든 보기의 줄 순서가 같고 첫 열은 시료. 한 시료에 엑셀과 .vgp 가 다 있으면 엑셀을 씀."""
    got, errors = {}, []
    rank = lambda p: (p.suffix.lower() == ".vgp", "-csc-fit" not in p.stem.lower(), p.name)  # noqa: E731
    for p in sorted(map(Path, paths), key=rank):
        try:
            survey, main, fits = read_table(p)
        except Exception as e:  # 깨진 파일 하나가 나머지 비교를 막지 않게
            errors.append(f"{p.name}: {e}")
            continue
        if not main and not fits:
            errors.append(f"{p.name}: 피크 표가 없습니다")
            continue
        s = got.setdefault(sample_key(p), {"at": None, "states": None})
        if main and (s["at"] is None or survey and not s["survey"]):
            s.update(at=atomic(main), survey=survey, src=p.name, unsure=[q["name"] for q in main if "?" in q["name"]])
        if fits and s["states"] is None:
            s["states"], s["fit_src"] = states(fits), p.name
    keys = sorted(got, key=lambda k: (_order(k[1]), k[0]))
    names = [k[1] if sum(q[1] == k[1] for q in keys) == 1 else f"{k[1]} ({Path(k[0]).name})" for k in keys]
    ss = [got[k] for k in keys]

    els: dict[str, float] = {}
    for s in ss:
        for el, v in (s["at"] or {}).items():
            els[el] = els.get(el, 0.0) + v
    order = sorted(els, key=els.get, reverse=True)
    rows = []
    for n, s in zip(names, ss):
        note = [] if s["at"] is None or s["survey"] else ["Survey 없음 — 원소 스캔 값"]
        if s["at"] and s["unsure"]:
            note.append("Avantage 가 ? 로 표시한 피크: " + ", ".join(q.rstrip(" ?") for q in s["unsure"]))
        rows.append([n] + [round(s["at"][el], 2) if s["at"] and el in s["at"] else None for el in order]
                    + [", ".join(note), s.get("src")])
    views = {"원자 %": (["시료"] + [f"{el} (at.%)" for el in order] + ["비고", "읽은 파일"], rows)}
    for line in sorted({ln for s in ss for ln in s["states"] or {}}):
        comps = [(s["states"] or {}).get(line, []) for s in ss]
        if max(map(len, comps)) < 2:  # 늘 100 % 인 원소(Ca·Na …)는 비교할 것이 없음
            continue
        centers, cols = align([[be for be, _ in c] for c in comps])
        heads = [f"{line} {c:.1f} eV 면적 비 (%)" for c in centers] + [f"{line} {c:.1f} eV 의 실제 BE" for c in centers]
        rows = []
        for n, s, c, ks in zip(names, ss, comps, cols):
            r = [None] * (2 * len(centers))
            for (be, share), k in zip(c, ks):
                r[k], r[k + len(centers)] = round(share, 1), round(be, 2)
            rows.append([n, *r, s.get("fit_src") if c else None])
        views[line] = (["시료", *heads, "읽은 파일"], rows)
    return (views if rows else {}), errors


def flat(views: dict) -> tuple[list[str], list[list]]:
    """Excel 용 한 표: 보기들을 옆으로 이어 붙임."""
    heads, rows = ["시료"], None
    for name, (h, rs) in views.items():
        heads += [f"{name} {c}" if c == "읽은 파일" else c for c in h[1:]]
        rows = [r + q[1:] for r, q in zip(rows, rs)] if rows else [list(r) for r in rs]
    return heads, rows or []
