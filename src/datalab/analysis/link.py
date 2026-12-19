"""SEM 사진 ↔ 로트·공정·PSA 연결(SEM_SPEC 10절). GUI 와 분리된 순수 함수.

로트·공정 규칙은 AI 오피스 분석 대장(ai-office/server/src/analysis/ledger-view.ts lotOf·stageOf)을 옮긴 것 —
규칙을 고치면 두 곳을 같이 고친다. PSA 값은 PSA 뷰어가 저장한 library.json 을 읽는다(.mea·.ngb 를 다시 해석하지 않음).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from datalab import db

PSA_LIBRARY = Path.home() / "Documents" / "PSA_Data" / "library.json"

# E·V·M = EIGA·VIGA·MIGA. 뒤 글자는 같은 날 다른 로트(A·B), 단 AC+숫자(기류분급 날짜)는 로트 글자가 아니다.
# MIGA 호기는 M1-날짜~M8-날짜가 정식(AI 오피스 stage.ts 와 같음). STA 파일은 「M1 260304A」처럼 띄어 써서 빈칸도 받음
LOT_RE = re.compile(r"(?:^|[^A-Z]|A)(E|V|M(?:[1-8][- ]?)?)([0-9]{6})(?![0-9])([A-Z](?!C[0-9]))?")

# 여러 표시가 있으면 맨 뒤(가장 나중 공정). 같은 자리면 목록 앞쪽이 이긴다
STAGE_RULES = [(label, re.compile(rx)) for label, rx in (
    ("싸이클론", r"싸이클론|싸이크론|사이클론|싸이|cyclone|(^|[^a-z])cyc([^a-z]|$)"),
    ("수집부", r"수집|(^|[^a-z])col([^a-z]|$)"),
    ("기류분급", r"기류|[0-9]ac[0-9]{3,4}"),
    ("체분급 15 미만", r"15 ?under"),
    ("체분급 53 초과", r"53 ?over"),
    ("체분급 15-53", r"15 ?[-~] ?53"),
    ("체분급", r"elcan|ecan|ecn|초음파|손분급|체분급|[0-9]{2} ?[-~] ?[0-9]{2}"),
    ("분급 후", r"분급"),
    ("미분급", r"미분급"),
    ("건조·열처리·보관", r"건조|[0-9] ?도([^가-힣]|$)|[0-9] ?시간|보관|[0-9] ?주차"),
    ("블렌딩", r"블랜딩|블렌딩|blending"),
    ("Rod", r"rod"),
    ("Chip", r"chip"),
)]


# 「H500」은 X1RM22H500 같은 시료 코드의 열처리 온도로 봄
HEAT_RE = re.compile(r"열처리|heat|therma|anneal|degree|℃|°C|[0-9] ?도(?![가-힣])|(?<![a-z])HT(?![a-z])"
                     r"|[0-9] ?(?:h|hrs?|min|시간|분)(?![a-z가-힣])|(?<![a-z])H[0-9]{3}(?![0-9])|(?<=[0-9])H[0-9]{3}(?![0-9])", re.I)
NOT_YET_RE = re.compile(r"before (?:re)?(?:heat|therma)l? ?treat\w*|(?:heat|therma)l? ?treat\w* before|열처리 ?전", re.I)


def heat_treated(text: str) -> bool:
    """이름에 열처리 표시(온도·시간 포함)가 있나. 「before thermal treat」처럼 처리 전이라고 적은 것은 아님."""
    return bool(HEAT_RE.search(NOT_YET_RE.sub("", text.replace("_", " "))))


def lot_of(name: str) -> str:
    from datetime import date

    m = LOT_RE.search(name.upper())
    if not m:
        return ""
    head, ymd = m[1], m[2]
    if head[1:2].isdigit():  # 호기 번호가 붙으면 날짜(2015년~올해)가 맞아야 로트 — M2-600906 은 날짜 오타
        y, mo, d = int(ymd[:2]), int(ymd[2:4]), int(ymd[4:])
        if not (15 <= y <= date.today().year % 100 and 1 <= mo <= 12 and 1 <= d <= 31):
            return ""
        head = head[:2] + "-"
    return head + ymd + (m[3] or "")


def stage_of(name: str) -> str:
    n = name.lower()
    best, at = "", -1
    for label, rx in STAGE_RULES:
        for m in rx.finditer(n):
            i = m.start()
            pre = n[max(0, i - 2):i]
            # '분급' 앞이 미·체·손·기류면 그 규칙 몫, '블렌딩 전'은 블렌딩 전 상태라 넘긴다
            if label == "분급 후" and (re.search(r"[미체손]$", pre) or pre == "기류"):
                continue
            if label == "블렌딩" and re.match(r" ?전", n[m.end():]):
                continue
            if i > at:
                at, best = i, label
    if best:
        return best
    # 로트 번호 뒤에 공정 표시가 없으면(#1 같은 번호만) 분말 제조까지만 된 미분급
    u = name.upper()
    m = LOT_RE.search(u)
    if m and not any(re.split(r"[^A-Z0-9가-힣]+", re.sub(r"#[0-9]+", "", u[m.end():]))):
        return "미분급"
    return "기타"


def lot_stage(path: str | Path, sample: str = "") -> tuple[str, str]:
    """(로트, 공정 단계). 시료 이름 → 파일 이름 → 위 폴더 순으로 로트가 처음 나오는 글에서. 못 찾으면 ('', '').

    로트 없는 글에서는 공정을 짐작하지 않는다(사진 파일 이름의 숫자가 입도 구간으로 읽히는 것을 막음).
    """
    p = Path(path)
    for text in (sample, p.stem, *(d.name for d in p.parents)):
        lot = lot_of(text)
        if lot:
            stage = stage_of(text)
            return lot, "" if stage == "기타" else stage
    return "", ""


def sample_name(path: str | Path) -> str:
    """일괄 처리의 시료 이름: 파일 이름에서 끝 번호를 뗀 것 + (폴더). 번호·배율뿐인 이름이면 폴더 이름.

    한 폴더에 여러 시료가 섞여 있고, 같은 시료 이름이 다른 폴더에도 있어 둘 다 씀(DB 시료 이름은 하나씩).
    """
    p = Path(path)
    head = re.sub(r"[\s_-]*(\(\d{1,3}\)|(?<![0-9A-Za-z])\d{1,3}|(?<=_)\d{1,3})$", "", p.stem).strip()
    if not head or re.fullmatch(r"[xX×]?\d+", head):
        return p.parent.name
    return f"{head} ({p.parent.name})"


def same_lot(a: str, b: str) -> bool:
    """날짜까지 같고, 둘 다 A·B 글자가 있으면 그것도 같아야 같은 로트."""
    base = lambda x: x[:-1] if x[-1:].isalpha() else x  # noqa: E731  끝 A·B 글자 뗀 것(M1-260304A → M1-260304)
    return bool(a and b) and base(a) == base(b) and (a == base(a) or b == base(b) or a == b)


def load_psa(path: str | Path = PSA_LIBRARY) -> list[dict]:
    """PSA 뷰어 목록에서 분포가 있는 기록만. 파일이 없거나 형식이 다르면 OSError·ValueError."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("PSA 뷰어 목록 파일이 아닙니다.")
    out = []
    for r in rows:
        d = r.get("dist") if isinstance(r, dict) else None
        if isinstance(d, dict) and r.get("key") and len(d.get("x") or []) > 1 and len(d["x"]) == len(d.get("Q") or []):
            out.append(r)
    return out


def nearby_psa_files(photos: list[Path]) -> dict[str, str]:
    """사진과 같은 폴더·바로 위 폴더의 .mea·.ngb: {SHA256: 파일 이름}."""
    folders = {d for p in photos for d in (Path(p).parent, Path(p).parent.parent)}
    out = {}
    for d in folders:
        try:
            for f in d.iterdir():
                if f.suffix.lower() in (".mea", ".ngb") and f.is_file():
                    out[db.sha256(f)] = f.name
        except OSError:
            continue
    return out


def psa_reason(record: dict, lot: str, nearby: dict[str, str]) -> str:
    """이 PSA 기록을 후보로 올리는 이유. 후보가 아니면 ''."""
    if record.get("sha") in nearby:
        return "같은 폴더 파일"
    if any(same_lot(lot, lot_of(str(record.get(k) or ""))) for k in ("sample", "lot", "name")):
        return "같은 로트"
    return ""


def psa_frequency(record: dict) -> tuple[np.ndarray, np.ndarray]:
    """누적(%) → 구간 경계 x(µm)와 구간별 부피 %."""
    return np.asarray(record["dist"]["x"], float), np.diff(np.asarray(record["dist"]["Q"], float))


def count_percent(sizes, edges) -> np.ndarray:
    """SEM 입자 크기를 PSA 와 같은 구간에 담은 개수 %(구간 밖 입자도 분모에는 넣음)."""
    return 100.0 * np.histogram(sizes, edges)[0] / max(1, len(sizes))
