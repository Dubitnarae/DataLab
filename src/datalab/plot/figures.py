"""논문·PPT용 그래프. 화면과 저장이 같은 Figure를 쓴다(크기도 프리셋 그대로).

스타일 프리셋 3종(PLAN 1장): PPT용, 논문 1단(8.5 cm), 논문 2단(17.5 cm). 안쪽 눈금·네 변 눈금(Origin 기본과 같음).
여기에 글꼴 선택과 흑백 출판(검정 + 실선·파선·점선·일점쇄선)을 겹쳐 쓴다.
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

CM = 1 / 2.54
_BASE = {
    # 목록을 font.family에 직접 둬야 글자별로 다음 글꼴로 넘어감("sans-serif"로 두면 Arial 하나만 써서 한글이 깨짐)
    "font.family": ["Arial", "Malgun Gothic", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "xtick.direction": "in", "ytick.direction": "in",
    "xtick.top": True, "ytick.right": True,
    "xtick.minor.visible": True, "ytick.minor.visible": True,
    "legend.frameon": False,
}
STYLES = {
    "PPT용": {"size": (16 * CM, 12 * CM), "rc": {"font.size": 16, "lines.linewidth": 2.5, "axes.linewidth": 1.5,
                                                 "xtick.major.width": 1.5, "ytick.major.width": 1.5,
                                                 "xtick.major.size": 6, "ytick.major.size": 6}},
    "논문 1단": {"size": (8.5 * CM, 6.5 * CM), "rc": {"font.size": 8, "lines.linewidth": 1.0, "axes.linewidth": 0.8,
                                                   "xtick.major.size": 3.5, "ytick.major.size": 3.5}},
    "논문 2단": {"size": (17.5 * CM, 9 * CM), "rc": {"font.size": 9, "lines.linewidth": 1.2, "axes.linewidth": 0.8,
                                                   "xtick.major.size": 4, "ytick.major.size": 4}},
}
DPI = {".png": 600, ".tif": 600, ".tiff": 600}


FONTS = ["Arial", "Times New Roman", "Calibri", "Malgun Gothic"]
# 흑백 출판: 색 대신 선 모양으로 구분(실선·파선·점선·일점쇄선·이점쇄선·긴 파선·촘촘한 점선)
BW_LS = ["-", "--", ":", "-.", (0, (5, 1.5, 1, 1.5, 1, 1.5)), (0, (10, 3)), (0, (1, 1))]


def apply_style(style: str, font: str = "Arial", bw: bool = False) -> None:
    """전역 rcParams를 프리셋으로 바꾼다. 눈금은 그릴 때 늦게 만들어지므로 rc_context로는 부족하다.
    font는 글꼴 목록 맨 앞(없는 글자는 맑은 고딕으로 넘어감), bw면 선 색을 모두 검정(C0~C9 → k)."""
    import matplotlib
    from cycler import cycler

    matplotlib.rcdefaults()
    rc = {**_BASE, **STYLES[style]["rc"], "font.family": [font, *[f for f in _BASE["font.family"] if f != font]]}
    if font == "Times New Roman":
        rc["mathtext.fontset"] = "stix"  # 수식 글자도 Times 모양으로
    if bw:
        rc["axes.prop_cycle"] = cycler(color=["k"], linestyle=BW_LS[:1])
    matplotlib.rcParams.update(rc)


def new_figure(style: str) -> Figure:
    return Figure(figsize=STYLES[style]["size"], dpi=100, layout="constrained")


LEGEND_LOC = {"자동": None, "숨김": None, "가장 빈 곳": "best", "오른쪽 위": "upper right", "왼쪽 위": "upper left",
              "오른쪽 아래": "lower right", "왼쪽 아래": "lower left", "그래프 밖 오른쪽": "upper left"}
MARKERS = {"없음": "", "○": "o", "□": "s", "△": "^", "◇": "D", "×": "x", "+": "+"}


STACK = "세로 쌓기(시료마다 한 칸)"
LAYOUTS = {"한 그래프": (1, 1), "세로 2패널": (2, 1), "가로 2패널": (1, 2), "4패널(2×2)": (2, 2), "9패널(3×3)": (3, 3),
           STACK: None}
_NOT_PLOT = ("panel", "right", "err", "levels", "fit", "marks")  # 시료 style 중 선 모양이 아닌 값(배치·오차 막대)


def _panels(fig: Figure, items: list, layout: str) -> tuple[list, list]:
    """(패널 축 목록, 시료별 그릴 축). style의 panel(1부터, 0=차례대로 돌려 배치), right=그 패널 오른쪽 Y축(Double-Y)."""
    if layout == STACK:  # Origin Stack: X 공유, 패널 사이 틈 없음, 위쪽 패널은 X 눈금 글자 숨김
        panels = list(np.ravel(fig.subplots(max(1, min(len(items), 9)), 1, sharex=True, squeeze=False)))
        fig.get_layout_engine().set(h_pad=0, hspace=0)
        for p in panels[:-1]:
            p.tick_params(labelbottom=False)
    else:
        r, c = LAYOUTS[layout]
        panels = list(np.ravel(fig.subplots(r, c, squeeze=False)))
    twins, axs = {}, []
    for k, (*_, kw) in enumerate(items):
        p = min(kw.get("panel") or k % len(panels) + 1, len(panels)) - 1
        ax = panels[p]
        if kw.get("right"):
            if p not in twins:
                twins[p] = ax.twinx()
                twins[p].dl_parent = ax  # 세로 쌓기는 패널끼리도 X를 공유해서 공유 여부로는 오른쪽 Y축을 못 가림
            ax = twins[p]
        axs.append(ax)
    return panels, axs


def _siblings(ax) -> list:
    """패널 축과 그 오른쪽 Y축."""
    return [ax] + [a for a in ax.figure.axes if getattr(a, "dl_parent", None) is ax]


def _legend(ax, min_n: int = 1, rev: bool = False, **kw) -> None:
    """왼쪽·오른쪽 Y축 선을 범례 하나로. 맨 위 축에 둬야 오른쪽 선에 가리지 않는다. rev: 범례 순서 뒤집기."""
    sibs = _siblings(ax)
    for a in sibs:
        if a.get_legend():
            a.get_legend().remove()
    h, lab = [], []
    for a in sibs:
        hh, ll = a.get_legend_handles_labels()
        h, lab = h + hh, lab + ll
    if rev:
        h, lab = h[::-1], lab[::-1]
    if len(h) >= min_n:
        sibs[-1].legend(h, lab, **kw)


def short_names(names: list[str]) -> list[str]:
    """범례용 이름: 모든 시료에 똑같이 붙은 앞부분(「파일 · 」)을 뗌. 시료가 하나면 그대로."""
    parts = [n.split(" · ") for n in names]
    k = 0
    while len(names) > 1 and all(len(p) > k + 1 and p[k] == parts[0][k] for p in parts):
        k += 1
    return [" · ".join(p[k:]) for p in parts]


def _plot(ax, name, x, y, kw: dict, k: int):
    """kw: 편집 패널의 선 모양(color·lw·marker). 빈 값은 프리셋 기본, 색은 시료 순서(C0, C1…)로 고정 — 오른쪽 Y축도 같은 순서.
    kw["err"]: Y 오차(배열)면 오차 막대(Origin Y Error)."""
    import matplotlib

    bw = matplotlib.rcParams["axes.prop_cycle"].by_key().get("linestyle")  # apply_style(bw=True)일 때만 있음
    err = kw.get("err")
    kw = {"color": f"C{k % 10}", **({"ls": BW_LS[k % len(BW_LS)]} if bw else {}),
          **{a: v for a, v in kw.items() if a not in _NOT_PLOT and v}}
    every = max(1, len(x) // 40)
    if kw.get("marker"):
        # shortcut: 기호를 약 40개만 찍음(수천 점 루프가 굵은 띠가 되지 않게), 간격 지정 요청 오면 옵션으로
        kw.update(markevery=every, markerfacecolor="none")
    if err is not None:  # 막대도 약 40개만(촘촘하면 띠가 됨)
        return ax.errorbar(x, y, yerr=err, errorevery=every, capsize=2, elinewidth=0.6, label=name, **kw).lines[0]
    return ax.plot(x, y, label=name, **kw)[0]


def apply_axes(ax, o: dict) -> None:
    """패널 하나에 편집 패널 값 적용: {x,y}{min,max,step,log,title}, y2title, legend. None·0·빈 문자열은 자동."""
    from matplotlib.ticker import MultipleLocator

    ax.dl_ymax = o.get("ymax") is not None  # place_marks 가 Y 범위를 늘리지 않게
    for a in "xy":
        if o.get(f"{a}log"):
            getattr(ax, f"set_{a}scale")("log")
        lo, hi = o.get(f"{a}min"), o.get(f"{a}max")
        if lo is not None or hi is not None:
            getattr(ax, f"set_{a}lim")(lo, hi)
        if o.get(f"{a}step") and not o.get(f"{a}log"):
            getattr(ax, f"{a}axis").set_major_locator(MultipleLocator(o[f"{a}step"]))
        if o.get(f"{a}title"):
            getattr(ax, f"set_{a}label")(o[f"{a}title"])  # $...$ 안은 mathtext(위첨자·그리스 문자)
            _hangul_math(getattr(ax, f"{a}axis").label)
    if o.get("y2title"):
        for t in _siblings(ax)[1:]:
            t.set_ylabel(o["y2title"])
            _hangul_math(t.yaxis.label)
    leg, rev = o.get("legend") or "자동", bool(o.get("legend_rev"))
    ax.dl_legend = leg, rev
    if leg == "숨김":
        _legend(ax, min_n=10**9)
    elif leg == "그래프 밖 오른쪽":
        _legend(ax, rev=rev, loc="upper left", bbox_to_anchor=(1.02, 1))
    elif leg != "자동":
        _legend(ax, rev=rev, loc=LEGEND_LOC[leg])
    elif rev:
        _legend(ax, min_n=2, rev=True)


def _covers(panel, leg) -> bool:
    """범례가 선이나 막대를 가리는지."""
    b = leg.get_window_extent()
    for a in _siblings(panel):
        for ln in a.lines:
            if ln.get_transform().transform_path(ln.get_path()).intersects_bbox(b, filled=False):
                return True
        if any(r.get_window_extent().overlaps(b) for r in a.patches):
            return True
    return False


def fit_legends(panels: list) -> None:
    """위치가 「자동」인 범례가 곡선·막대를 가리면 그래프 밖 오른쪽으로. 축보다 길거나 축 너비의 45 %보다 넓으면 그만큼 글씨를
    줄임(그래프가 찌그러지지 않게). 넓지만 몇 줄 안 되는 범례는 안쪽 위에 자리를 만들어 둠(Y 최대를 안 정했을 때).
    apply_axes 뒤에 부름. 오른쪽 Y축이 있으면 눈금과 겹쳐서 그대로 둠."""
    fig = panels[0].figure if panels else None
    legs = [(p, _siblings(p)[-1].get_legend()) for p in panels if getattr(p, "dl_legend", ("",))[0] == "자동"]
    legs = [(p, g) for p, g in legs if g is not None and len(_siblings(p)) == 1]
    if not legs:
        return
    for _, g in legs:
        g.set_in_layout(False)  # 긴 범례가 축을 짓누르지 않은 크기로 잼
    try:
        fig.get_layout_engine().execute(fig)
        moved = False
        for p, g in legs:
            b = g.get_window_extent()
            if b.height <= p.bbox.height and b.width <= p.bbox.width and not _covers(p, g):
                continue
            moved = True
            box = p.bbox
            if 0.45 * box.width < b.width <= box.width and b.height < 0.3 * box.height and not p.dl_ymax:
                k = box.height / (0.97 * box.height - b.height)  # 곡선을 범례 아래로
                p.set_ylim(top=p.transData.inverted().transform((box.x0, box.y0 + k * box.height))[1])
                g.set_loc("upper right")
                continue
            size = g.get_texts()[0].get_fontsize() * min(1, 0.98 * p.bbox.height / b.height, 0.45 * p.bbox.width / b.width)
            _legend(p, rev=p.dl_legend[1], loc="upper left", bbox_to_anchor=(1.02, 1), borderaxespad=0, fontsize=size)
        if moved:
            place_marks(panels)  # 축이 좁아져 피크 이름 자리도 다시
    except ValueError:  # 축 제목 수식 오류 — redraw 가 고쳐 다시 그림
        pass


def annotate(panels: list, notes: list[dict]) -> None:
    """주석(Origin Text·Arrow 도구): {text, x, y, tx?, ty?, panel?}. (x, y)는 데이터 좌표, tx·ty 를 주면 그 자리에 글을 두고
    (x, y)를 가리키는 화살표. 없는 패널 번호는 마지막 패널."""
    for n in notes:
        p = panels[min(max(int(n.get("panel") or 1), 1), len(panels)) - 1]
        arrow = n.get("tx") is not None and n.get("ty") is not None
        t = p.annotate(n["text"], xy=(n["x"], n["y"]), xytext=(n["tx"], n["ty"]) if arrow else None,
                       arrowprops={"arrowstyle": "->", "lw": 0.8} if arrow else None)
        _hangul_math(t)


def _hangul_math(label) -> None:
    """$수식$이 든 글은 matplotlib가 글꼴 목록 첫 글꼴 하나만 써서 한글이 □가 됨 — 그 글만 맑은 고딕(라틴 글자도 있음)으로."""
    s = label.get_text()
    if "$" in s and any("가" <= c <= "힣" or "ㄱ" <= c <= "ㆎ" for c in s):
        label.set_fontfamily(["Malgun Gothic"])


def _hide_empty(panels, axs) -> None:
    """시료가 하나도 없는 패널은 축을 숨김(빈 0~1 축 대신 빈 칸). 아무것도 안 그렸으면 그대로."""
    if axs:
        for p in panels:
            if not any(a in axs for a in _siblings(p)):
                p.set_axis_off()


def _labels(panels, xlabel, ylabel, stack: bool = False):
    """stack: X 제목은 맨 아래만, Y 제목은 그림 왼쪽에 하나, 범례는 칸마다(시료 하나씩)."""
    for p in panels:
        if not stack or p is panels[-1]:
            p.set_xlabel(xlabel)
        for a in _siblings(p):
            a.set_ylabel("" if stack else ylabel)
        _legend(p, min_n=1 if stack else 2)
    if stack:
        panels[0].figure.supylabel(ylabel, fontsize="medium")


def draw_vsm(fig: Figure, items: list[tuple[str, np.ndarray, np.ndarray, dict]], h_label: str, m_label: str,
             inset: bool = True, inset_half_width: float | None = None, layout: str = "한 그래프") -> list:
    """items: (표시명, H, M, 선 모양). inset이면 패널마다 원점 부근 확대(연자성 루프는 전체에서 Hc가 안 보임).
    돌려주는 값: 패널 축 목록(편집 값 적용용)."""
    panels, axs = _panels(fig, items, layout)
    lines = [_plot(ax, name, h, m, kw, k) for k, ((name, h, m, kw), ax) in enumerate(zip(items, axs))]
    _labels(panels, h_label, m_label, layout == STACK)
    hmax = max((float(np.abs(h).max()) for _, h, _, _ in items), default=1.0)
    w = inset_half_width or hmax * 0.02
    _hide_empty(panels, axs)
    for p in panels:
        if not p.axison:
            continue
        p.axhline(0, color="0.6", lw=0.5, zorder=0)
        p.axvline(0, color="0.6", lw=0.5, zorder=0)
        mine = [(it, ln) for it, ax, ln in zip(items, axs, lines) if ax is p]  # 오른쪽 Y축 시료는 눈금이 달라 인셋에서 뺌
        if not (inset and mine):
            continue
        ins = p.inset_axes([0.58, 0.08, 0.38, 0.38])
        for (_, h, m, _), ln in mine:
            il = ins.plot(h, m)[0]
            il.update_from(ln)  # 색·선 모양(흑백 사용자 파선 포함) 그대로
            il.set(lw=ln.get_linewidth() * 0.8, marker="")
        near = np.concatenate([m[np.abs(h) <= w] for (_, h, m, _), _ in mine])
        ins.set_xlim(-w, w)
        if near.size:
            mm = float(np.abs(near).max()) * 1.1 or 1.0
            ins.set_ylim(-mm, mm)
        ins.axhline(0, color="0.6", lw=0.4)
        ins.axvline(0, color="0.6", lw=0.4)
        ins.tick_params(labelsize="x-small")
        ins.locator_params(nbins=4)  # 패널이 작아지면 인셋 눈금 글자가 겹침
    return panels


OFFSET_MODES = ("일정 간격", "누적(겹치지 않게)")


def draw_xrd(fig: Figure, items: list[tuple[str, np.ndarray, np.ndarray, dict]], offset: float = 0.0,
             normalize: bool = True, layout: str = "한 그래프", offset_mode: str = "일정 간격") -> list:
    """items: (표시명, 2θ, counts, 선 모양). offset>0이면 같은 축 안에서 세로로 띄워 그린다(waterfall).
    일정 간격: i × offset(정규화 높이 기준). 누적: 앞 곡선 꼭대기 + offset 만큼 위(Origin Offset Cumulative)."""
    panels, axs = _panels(fig, items, layout)
    nth: dict = {}
    base: dict = {}
    for k, ((name, x, y, kw), ax) in enumerate(zip(items, axs)):
        top = float(y.max()) if y.size else 0.0
        scale = top if normalize and top > 0 else 1.0
        y = y / scale
        if kw.get("err") is not None:
            kw = {**kw, "err": kw["err"] / scale}
        i = nth[ax] = nth.get(ax, -1) + 1
        unit = 1 if normalize else top
        if offset_mode == OFFSET_MODES[1]:
            shift = base.get(ax, 0.0) - (float(y.min()) if i else 0.0)
            base[ax] = shift + float(y.max()) + offset * unit
        else:
            shift = i * offset * unit
        _plot(ax, name, x, y + shift, kw, k)
    _labels(panels, "2θ (°)", "Intensity (a.u.)" if normalize else "Intensity (counts)", layout == STACK)
    _hide_empty(panels, axs)
    if normalize:
        for a in fig.axes:
            a.set_yticklabels([])
    return panels


def draw_sta(fig: Figure, items: list[tuple[str, np.ndarray, np.ndarray, dict]], ylabel: str,
             layout: str = "한 그래프", tg: list | None = None, peaks: list | None = None, exo: int = 0) -> list:
    """items: (표시명, 온도, 신호, 선 모양). tg: 시료별 (온도, 무게 %) 또는 None — 있으면 패널 오른쪽 Y축에 같은 색 파선.
    peaks: 시료별 [(구간 시작, 끝, 피크 온도)] — 기준선(직선)·면적 빗금·피크 온도 글. exo: ±1 이면 「↑ exo」 표시."""
    panels, axs = _panels(fig, items, layout)
    lines = [_plot(ax, name, x, y, kw, k) for k, ((name, x, y, kw), ax) in enumerate(zip(items, axs))]
    labels = []  # (축, 피크 온도, 곡선 높이, 색) — 가까운 글끼리 겹치지 않게 나중에 한꺼번에
    for (_, x, y, _), ax, ln, pk in zip(items, axs, lines, peaks or [()] * len(items)):
        c = ln.get_color()
        for x0, x1, xp in pk:
            m = (x >= x0) & (x <= x1)
            xs, ys = x[m], y[m]
            if xs.size < 2:
                continue
            base = ys[0] + (ys[-1] - ys[0]) * (xs - xs[0]) / (xs[-1] - xs[0])
            ax.plot(xs[[0, -1]], ys[[0, -1]], color=c, lw=0.6)
            ax.fill_between(xs, ys, base, color=c, alpha=0.2, lw=0)
            labels.append((ax, xp, float(np.interp(xp, xs, ys)), c))
    _peak_labels(labels)
    _labels(panels, "Temperature (°C)", ylabel, layout == STACK)
    twins = {}
    for (name, *_), ax, ln, t in zip(items, axs, lines, tg or [None] * len(items)):
        if t is None:
            continue
        p = getattr(ax, "dl_parent", ax)
        if p not in twins:
            twins[p] = p.twinx()
            twins[p].dl_parent = p
            twins[p].set_ylabel("TG (%)")
        twins[p].plot(t[0], t[1], color=ln.get_color(), ls="--", lw=ln.get_linewidth() * 0.8, label="_" + name)
    _hide_empty(panels, axs)
    if exo and panels and panels[0].axison:
        panels[0].text(0.02, 0.97, "↑ exo" if exo > 0 else "↓ exo", transform=panels[0].transAxes, va="top",
                       fontsize="small")
    return panels


def draw_xy(fig: Figure, items: list[tuple[str, np.ndarray, np.ndarray, dict]], xlabel: str, ylabel: str,
            layout: str = "한 그래프", logx: bool = True, invert_x: bool = False, logy: bool = False) -> list:
    """PSA(입도 분포)·LCR(투자율–주파수)·XPS·AES·인장·PFA·TEM 처럼 곡선만 겹쳐 그리는 종류.
    logx: 가로 로그(PSA·LCR), invert_x: 큰 값이 왼쪽(XPS 결합 에너지)."""
    panels, axs = _panels(fig, items, layout)
    for k, ((name, x, y, kw), ax) in enumerate(zip(items, axs)):
        if kw.get("levels"):
            _levels(ax, name, x, kw["levels"])
        else:
            _plot(ax, name, x, y, kw, k)
        if kw.get("fit"):
            _fit(ax, kw["fit"])
        if kw.get("marks"):
            _marks(ax, x, y, kw["marks"])
    for p in panels:
        for a in _siblings(p):
            if logx:
                a.set_xscale("log")
            if logy:
                a.set_yscale("log")
            if invert_x and not a.xaxis_inverted():
                a.invert_xaxis()
    _labels(panels, xlabel, ylabel, layout == STACK)
    _hide_empty(panels, axs)
    return panels


def _levels(ax, name, x, lv: dict) -> None:
    """XPS 식각 단계별 스펙트럼: 단계마다 선 하나, 색은 처음(보라)→끝(노랑) viridis, 범례는 처음·끝 단계만."""
    import matplotlib

    y, v = lv["y"], lv["values"]
    cmap, n = matplotlib.colormaps["viridis"], y.shape[1]
    for j in range(n):
        lab = f"{name} — {lv['label']} {v[j]:.4g} {lv['unit']}".rstrip() if j in (0, n - 1) else "_nolegend_"
        ax.plot(x, y[:, j], color=cmap(j / max(n - 1, 1)), lw=0.8, label=lab)


def _marks(ax, x, y, marks) -> None:
    """XPS Survey 피크 이름: 그 위치 ±2 eV 안 꼭대기 위에 세로 글씨. 그래프 범위 밖 피크는 건너뜀.
    겹치지 않는 자리는 축 범위·크기가 정해진 뒤 place_marks 가 잡음."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if not x.size:
        return
    ax.dl_marks = getattr(ax, "dl_marks", [])
    for be, name in marks:
        near = (np.abs(x - be) <= 2) & np.isfinite(y)
        if not (x.min() <= be <= x.max() and near.any()):  # NaN 위치도 여기서 걸러짐
            continue
        t = ax.annotate(name, (be, y[near].max()), xytext=(0, 4), textcoords="offset points", rotation=90,
                        ha="center", va="bottom", fontsize="small",
                        arrowprops={"arrowstyle": "-", "lw": 0.6, "color": "0.45", "relpos": (0.5, 0), "shrinkA": 0,
                                    "shrinkB": 1})
        t.arrow_patch.set_visible(False)
        t.set_in_layout(False)  # 글이 축 크기를 바꾸지 않게(자리 계산과 그림이 어긋남)
        ax.dl_marks.append(t)


def place_marks(panels: list) -> None:
    """Survey 피크 이름을 곡선·다른 이름과 안 겹치는 가장 가까운 자리로(옮긴 글은 실선으로 피크와 이음).
    apply_axes 뒤에 부름. 위가 모자라면 Y 범위를 늘림(그래프 편집에서 Y 최대를 정했으면 그대로)."""
    todo = [p for p in panels if any(getattr(a, "dl_marks", None) for a in _siblings(p))]
    if not todo:
        return
    fig = panels[0].figure
    try:
        for _ in range(6):  # Y 범위를 늘리면 화면 위치가 달라져 다시 잡음
            fig.get_layout_engine().execute(fig)  # 축의 실제 크기 확정(전체를 그리는 것보다 빠름)
            if not any([_place(p) for p in todo]):
                break
        for p in todo:
            _free_legend(*p.dl_free)
    except ValueError:  # 축 제목 수식 오류 — 화면 쪽(redraw)이 고쳐 다시 그림, 이름은 기본 자리
        pass


def _place(panel) -> bool:
    """패널 하나의 이름 자리(픽셀 단위). Y 범위를 늘렸으면 True."""
    from matplotlib.text import Text

    sibs, box = _siblings(panel), panel.bbox
    cols = np.arange(int(box.x0), int(box.x1) + 2)
    top = np.full(cols.size, box.y0)  # 픽셀 열마다 곡선의 가장 높은 곳
    for ln in (ln for a in sibs for ln in a.lines):
        q = ln.get_transform().transform(np.column_stack([ln.get_xdata(orig=False), ln.get_ydata(orig=False)]))
        q = q[np.isfinite(q).all(axis=1)]
        if not len(q):
            continue
        q = q[np.argsort(q[:, 0], kind="stable")]
        top = np.fmax(top, np.interp(cols, q[:, 0], q[:, 1], left=box.y0, right=box.y0))
        k = np.round(q[:, 0]).astype(int) - cols[0]
        ok = (k >= 0) & (k < cols.size)
        np.maximum.at(top, k[ok], q[ok, 1])

    pt = panel.figure.dpi / 72
    gap = 3 * pt
    marks = []
    for a in sibs:
        for t in getattr(a, "dl_marks", []):
            px, py = a.transData.transform(t.xy)
            inside = box.x0 <= px <= box.x1 and box.y0 <= py <= box.y1 + 1
            t.set_visible(bool(inside))
            if inside:
                marks.append((py, px, t))
    placed, lines = [], []  # 놓은 글 (x0, y0, x1, y1), 이은 선 위의 점들
    names: list = []
    ups = []  # (피크 높이, 피크에서 글 윗변까지)

    def hits(pts, r):
        return ((pts[:, 0] > r[0]) & (pts[:, 0] < r[2]) & (pts[:, 1] > r[1]) & (pts[:, 1] < r[3])).any()

    for py, px, t in sorted(marks, key=lambda m: -m[0]):  # 높은 피크부터 제자리
        be = t.xy[0]
        name = t.get_text()
        # 시료 여럿의 같은 피크는 한 번만(Cu2p·Cu2p3 처럼 적은 방식만 다른 것도)
        if any(abs(b - be) <= 3 and (n.startswith(name) or name.startswith(n)) for n, b in names):
            t.set_visible(False)
            continue
        names.append((name, be))
        e = Text.get_window_extent(t)
        w, h = e.width, e.height
        best = None
        for dx in sorted(np.arange(-48, 49) * w / 6, key=abs):
            if best is not None and 1.2 * abs(dx) >= best[0]:  # 더 멀리 가도 나아질 수 없음
                break
            cx = px + dx
            if cx - w / 2 < box.x0 or cx + w / 2 > box.x1:
                continue
            span = (cols >= cx - w / 2 - gap) & (cols <= cx + w / 2 + gap)
            y0 = max(top[span].max(), py if abs(dx) < w else box.y0) + gap
            for r in sorted(placed, key=lambda r: r[1]):  # 놓인 글과 겹치면 그 위로
                if cx + w / 2 + gap > r[0] and cx - w / 2 - gap < r[2] and y0 < r[3] + gap and y0 + h + gap > r[1]:
                    y0 = r[3] + gap
            rect = (cx - w / 2, y0, cx + w / 2, y0 + h)
            f = np.linspace(0, 1, 40)[:, None]
            seg = np.array([[px, py + 1]]) * (1 - f) + np.array([[cx, y0]]) * f
            over = top[np.clip(np.round(seg[:, 0]).astype(int) - cols[0], 0, cols.size - 1)]
            moved = abs(dx) > 1 or y0 > py + 3 * gap
            cost = abs(y0 - py - gap) + 1.2 * abs(dx)
            if moved:  # 이은 선이 곡선·다른 글을 가로지르면 나쁜 자리
                cost += w + 2000 * any(hits(seg, r) for r in placed) + 500 * bool((over[3:] > seg[3:, 1] + 2).any())
            cost += 2000 * any(hits(s, rect) for s in lines)
            cost += 1000 * bool(getattr(panel, "dl_ymax", False) and y0 + h > box.y1)
            if best is None or cost < best[0]:
                best = (cost, cx, y0, rect, seg, moved)
        if best is None:  # 글이 축보다 넓음
            continue
        _, cx, y0, rect, seg, moved = best
        t.xyann = ((cx - px) / pt, (y0 - py) / pt)
        t.arrow_patch.set_visible(bool(moved))
        placed.append(rect)
        ups.append((py - box.y0, y0 + h + gap - py))
        if moved:
            lines.append(seg)
    panel.dl_free = (sibs[-1].get_legend(), placed, cols, top)
    # 피크 높이는 범위를 늘린 만큼 줄고 글 크기는 그대로: 높이 / k + 글 ≤ 축 높이 가 되는 가장 작은 k
    k = max((u / max(box.height - d, 0.2 * box.height) for u, d in ups), default=0)
    if k <= 1.001 or getattr(panel, "dl_ymax", False):
        return False
    for a in sibs:
        a.set_ylim(top=a.transData.inverted().transform((box.x0, box.y0 + k * box.height))[1])
    return True


def _free_legend(leg, placed: list, cols, top) -> None:
    """자동 위치 범례를 피크 이름·곡선을 가장 덜 가리는 곳으로(matplotlib 「best」는 글을 안 봄). 자리를 정한 범례는 그대로."""
    if leg is None or leg._loc != 0:  # 0 = best
        return

    def cover(loc):
        leg.set_loc(loc)
        b = leg.get_window_extent()
        names = sum(max(min(r[2], b.x1) - max(r[0], b.x0), 0) * max(min(r[3], b.y1) - max(r[1], b.y0), 0)
                    for r in placed)  # 겹치는 넓이(여백만 살짝 닿은 것과 글을 덮은 것을 가림)
        return names, int((top[(cols >= b.x0) & (cols <= b.x1)] > b.y0).sum())

    leg.set_loc(min(("upper right", "upper left", "upper center", "center right", "center left", "center"), key=cover))


def _fit(ax, fit: dict) -> None:
    """XPS 피팅: 배경(회색)·성분(옅은 색 채움 + 선)·envelope(검정). 범례는 성분 이름과 envelope·배경 한 번씩."""
    import matplotlib

    cmap = matplotlib.colormaps["tab10"]
    seen = set()
    for r in fit["regions"]:
        x, b = r["x"], r["bg"]
        ax.plot(x, b, color="0.55", lw=0.9, label="_nolegend_" if "bg" in seen else "Background")
        for j, (n, c) in enumerate(r["comps"]):
            col = cmap((j + 1) % 10)
            ax.fill_between(x, b, c, color=col, alpha=0.18, lw=0)
            ax.plot(x, c, color=col, lw=0.9, label=n)
        ax.plot(x, r["env"], color="k", lw=1.0, label="_nolegend_" if "env" in seen else "Envelope")
        seen |= {"bg", "env"}


def draw_bars(fig: Figure, items: list[tuple[str, np.ndarray, dict]], cats: list[str], ylabel: str,
              logy: bool | None = None) -> list:
    """ICP 처럼 항목(원소)마다 시료 막대를 나란히. items: (표시명, 항목별 값, 선 모양 — 색만 씀).
    logy None 이면 값 범위가 100배를 넘을 때 로그(주성분 % 와 미량 ppm 이 한 그림에 보이게)."""
    ax = fig.subplots()
    n = max(len(items), 1)
    w = 0.8 / n
    x = np.arange(len(cats))
    for k, (name, y, kw) in enumerate(items):
        ax.bar(x - 0.4 + w * (k + 0.5), y, w, label=name, color=kw.get("color") or f"C{k % 10}")
    ax.set_xticks(x, cats)
    vals = np.concatenate([np.asarray(y, float) for _, y, _ in items]) if items else np.array([])
    vals = vals[np.isfinite(vals) & (vals > 0)]
    if logy or (logy is None and vals.size and vals.max() / vals.min() > 100):
        ax.set_yscale("log")
    ax.set_xlabel("Element")
    ax.set_ylabel(ylabel)
    if len(items) > 1:
        ax.legend()
    return [ax]


def _peak_labels(labels: list) -> None:
    """피크 온도 글. 같은 축에서 온도가 X 범위의 7 % 안으로 붙으면 한 줄씩 위로 올려 엇갈리게(지시선 포함)."""
    by_ax: dict = {}
    for lab in labels:
        by_ax.setdefault(lab[0], []).append(lab)
    for ax, labs in by_ax.items():
        lo, hi = ax.dataLim.intervalx
        gap = (hi - lo) * 0.07 or 1.0
        prev, level = None, 0
        y0, y1 = ax.get_ylim()
        h = ax.bbox.height * 72 / ax.figure.dpi * 0.85  # 축 높이(pt), 배치 엔진이 줄이는 몫 여유
        need = y1
        for _, xp, yp, c in sorted(labs, key=lambda t: t[1]):
            level = level + 1 if prev is not None and xp - prev < gap else 0
            prev = xp
            pts = 4 + 11 * level
            ax.annotate(f"{xp:.1f} °C", (xp, yp), textcoords="offset points", xytext=(0, pts),
                        ha="center", fontsize="x-small", color=c,
                        arrowprops={"arrowstyle": "-", "color": c, "lw": 0.5} if level else None)
            r = min((pts + 9) / h, 0.5)  # 글 윗변까지 높이 / 축 높이
            need = max(need, (yp - r * y0) / (1 - r))  # yp + r·(Y1 − y0) ≤ Y1 이 되는 가장 작은 Y1
        if need > y1:  # 글이 위 테두리에 잘리지 않을 만큼만 늘림(그래프 편집 Y 범위를 주면 그 값이 우선)
            ax.set_ylim(y0, need)


def save(fig: Figure, path: str | Path) -> Path:
    """PNG·TIF 600 dpi, SVG·PDF 벡터."""
    path = Path(path)
    fig.savefig(path, dpi=DPI.get(path.suffix.lower(), 600))
    return path


def png_bytes(fig: Figure, dpi: int = 300) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi)
    return buf.getvalue()
