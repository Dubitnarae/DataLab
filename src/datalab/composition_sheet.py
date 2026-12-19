"""조성표(조성표_입력.xlsx) 읽기: 적힌 조성만 골라 DB 시료의 조성 칸에 넣을 목록을 만든다. 넣는 것은 db.Store.set_compositions.

「묶음」 시트는 '모두 같은가'가 '예'인 줄만 그 묶음 시료 전체에, 「시료별」 시트에 적은 값은 묶음보다 먼저.
시료는 이름으로 찾는다(DB 번호는 PC 마다 다름). 「Al 확인」 시트는 조성 칸이 없어 읽지 않는다.
"""

from __future__ import annotations

from pathlib import Path
from zipfile import BadZipFile

from datalab.analysis import alloy

GROUP, SAMPLE = "묶음", "시료별"
G_COLS = ("묶음(이름 앞부분)", "조성", "모두 같은가")
S_COLS = ("시료 이름", "묶음", "조성(묶음과 다를 때)")
UNKNOWN = "모름"


def _rows(wb, sheet: str, cols: tuple[str, ...]) -> list[tuple[str, ...]]:
    """시트에서 cols 열만 글로(빈 칸은 ""). 열 자리가 바뀌어도 첫 줄 이름으로 찾는다."""
    if sheet not in wb.sheetnames:
        raise ValueError(f"「{sheet}」 시트가 없습니다. 조성표_입력.xlsx 양식인지 확인하세요.")
    it = wb[sheet].iter_rows(values_only=True)
    heads = list(next(it, ()))
    missing = [c for c in cols if c not in heads]
    if missing:
        raise ValueError(f"「{sheet}」 시트 첫 줄에 없는 열: {', '.join(missing)}")
    at = [heads.index(c) for c in cols]
    return [tuple("" if r[i] is None else str(r[i]).strip() for i in at) for r in it]


def _check(text: str) -> tuple[str, str]:
    """조성 글 → (알림, 읽지 못한 이유)."""
    try:
        at, _, total = alloy.parse(text)
        alloy.indicators(at)
    except ValueError as e:
        return "", str(e)
    return ("" if abs(total - 100) < 1e-6 else f"적은 합계 {total:g}"), ""


def read(path: str | Path, samples: list[dict]) -> tuple[list[dict], list[str], int]:
    """돌려줌: (바꿀 것 [{id, name, old, new, source, note}], 넣지 못한 이유들, 이미 같은 값인 시료 수). samples = Store.samples()."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(path, data_only=True)
    except (BadZipFile, KeyError) as e:
        raise ValueError("Excel(.xlsx) 파일이 아니거나 깨졌습니다.") from e
    try:
        groups, rows = _rows(wb, GROUP, G_COLS), _rows(wb, SAMPLE, S_COLS)
    finally:
        wb.close()
    problems: list[str] = []
    by_group: dict[str, str] = {}
    for key, comp, same in groups:
        if not comp or comp == UNKNOWN:
            continue
        why = "'모두 같은가'가 '예'가 아님" if same != "예" else _check(comp)[1]
        if why:
            problems.append(f"묶음 {key}: {why}")
        else:
            by_group[key] = comp
    have = {s["name"]: s for s in samples}
    changes, seen, same_n = [], set(), 0
    for name, key, own in rows:
        new = own or by_group.get(key, "")
        if not name or not new or new == UNKNOWN:  # 시료별에 '모름'이면 묶음 조성도 넣지 않음
            continue
        note, why = _check(new)
        if name not in have:
            why = "이 PC의 DB에 없는 시료"
        elif name in seen:
            why = "「시료별」 시트에 두 번 나옴 — 먼저 나온 줄만 씀"
        if why:
            problems.append(f"{name}: {why}")
            continue
        seen.add(name)
        s = have[name]
        old = s["composition"] or ""
        if old == new:
            same_n += 1
            continue
        notes = [n for n in ("지금 적힌 조성을 바꿈" if old else "", note) if n]
        changes.append({"id": s["id"], "name": name, "old": old, "new": new,
                        "source": "시료별" if own else f"묶음 {key}", "note": " · ".join(notes)})
    return changes, problems, same_n
