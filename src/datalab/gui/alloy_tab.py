"""합금 조성 탭: 조성식을 한 줄에 하나씩 적으면 비정질 형성 지표를 표로 비교하고, 고른 조성 둘레를 색 지도로.
계산은 analysis/alloy.py."""

from __future__ import annotations

import numpy as np
from matplotlib import rc_context
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QSplitter, QTableWidget, QVBoxLayout, QWidget)

from datalab.analysis import alloy
from datalab.gui import theme
from datalab.gui.tabs import _copy_table, _fill_table

HEADERS = ["입력", "ΔHmix (kJ/mol)", "ΔSmix (J/mol·K)", "δ (%)", "Ω", "비고", "at.%", "wt.%"]
KEYS = {"ΔHmix (kJ/mol)": "dH", "ΔSmix (J/mol·K)": "dS", "δ (%)": "delta", "Ω": "omega"}
OMEGA_TOP = 10  # ΔHmix 가 0 에 가까우면 Ω 가 끝없이 커져 나머지 색이 뭉개짐
STEPS = 61  # 한 축의 칸 수


def row_of(text: str) -> list:
    """표 한 줄. 읽을 수 없는 조성은 이유를 비고에."""
    try:
        at, wt, total = alloy.parse(text)
        r = alloy.indicators(at)
    except ValueError as e:
        return [text, *[None] * 4, f"⚠ {e}", None, None]
    notes = [] if abs(total - 100) < 1e-6 else [f"적은 합계 {total:g} → 100으로 환산"]
    no_omega = sorted(alloy.NO_OMEGA & set(at))
    if no_omega:
        notes.append(f"{'·'.join(no_omega)} 녹는점 값이 맞지 않아 Ω 제외")
    omega = "참고 안 함" if no_omega else "" if r["omega"] is None else f"{r['omega']:.2f}"
    return [text, f"{r['dH']:.2f}", f"{r['dS']:.2f}", f"{r['delta']:.2f}", omega, " · ".join(notes),
            alloy.text_of(at), alloy.text_of(wt)]


class MapPanel(QWidget):
    """기준 조성에서 원소 2개의 양을 바꾸고 다른 원소 하나로 100 을 맞춘 색 지도."""

    def __init__(self):
        super().__init__()
        self.base, self.key = QComboBox(), QComboBox()
        self.axes = [QComboBox() for _ in range(3)]  # 가로·세로·나머지
        self.spins = [QDoubleSpinBox() for _ in range(4)]  # 가로 최소·최대, 세로 최소·최대
        for s in self.spins:
            s.setRange(0, 100)
            s.setDecimals(1)
            s.setSuffix(" %")
            s.setMinimumWidth(90)
            s.valueChanged.connect(self.schedule)
        self.key.addItems(list(KEYS))
        self.hint = theme.hint("")
        self.canvas = FigureCanvasQTAgg(Figure(layout="constrained"))
        self.canvas.setMinimumHeight(220)
        self._picked = [""] * 3
        self.comps: list[dict] = []
        self.timer = QTimer(self, singleShot=True, interval=200)  # 글자를 칠 때마다 다시 그리지 않게
        self.timer.timeout.connect(self.draw)
        form = QGridLayout()
        x, y, rest = self.axes
        for row, (text, *ws) in enumerate((("기준 조성", self.base), ("지표(색)", self.key), ("가로 원소", x),
                                           ("가로 범위", *self.spins[:2]), ("세로 원소", y), ("세로 범위", *self.spins[2:]),
                                           ("나머지 원소", rest))):
            form.addWidget(QLabel(text), row, 0)
            for n, w in enumerate(ws):
                form.addWidget(w, row, 1 + n, 1, 3 - len(ws))
                w.setAccessibleName(text + (" 최소", " 최대")[n] if len(ws) == 2 else text)
        left = QVBoxLayout()
        left.addLayout(form)
        left.addWidget(self.hint)
        left.addStretch(1)
        right = QVBoxLayout()
        bar = theme.ToolBar(self.canvas, self, coordinates=False)  # 긴 조성은 막대에 다 안 들어가 지도 아래에
        self.where = theme.hint(" ")
        bar.set_message = lambda text: self.where.setText(text or " ")
        right.addWidget(bar)
        right.addWidget(self.canvas, 1)
        right.addWidget(self.where)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addLayout(left, 1)
        body.addLayout(right, 2)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(theme.section("조성 범위 색 지도"))
        lay.addLayout(body, 1)
        self.base.currentIndexChanged.connect(self._base_changed)
        self.key.currentIndexChanged.connect(self.schedule)
        for i, c in enumerate(self.axes):
            c.currentTextChanged.connect(lambda e, i=i: self._axis_changed(i, e))

    def showEvent(self, e):
        super().showEvent(e)
        self.schedule()

    def schedule(self, *_):
        if self.isVisible():
            self.timer.start()

    def set_compositions(self, comps: list[tuple[str, dict]]):
        """표에서 읽힌 조성들. 고른 줄은 글이 같으면 그 줄, 고치는 중이면 같은 순서의 줄."""
        comps = [(t, at) for t, at in comps if len(at) >= 3]
        texts = [t for t, _ in comps]
        self.comps = [at for _, at in comps]  # 콤보의 데이터로 넣으면 Qt 가 원소 순서를 바꿈
        old, index = self.base.currentText(), self.base.currentIndex()
        self.base.blockSignals(True)
        self.base.clear()
        self.base.addItems(texts)
        self.base.setCurrentIndex(texts.index(old) if old in texts else min(max(index, 0), len(texts) - 1))
        self.base.blockSignals(False)
        if self.base.currentText() != old or not texts:
            self._base_changed()

    def _composition(self) -> dict:
        return self.comps[self.base.currentIndex()] if self.comps else {}

    def _base_changed(self, *_):
        at = self._composition()
        if set(at) != {self.axes[0].itemText(i) for i in range(self.axes[0].count())}:
            by_amount = sorted(at, key=at.get, reverse=True)  # 가장 많은 원소가 나머지, 다음 둘이 축
            self._picked = [*by_amount[1:3], *by_amount[:1]] if at else [""] * 3
            for c, e in zip(self.axes, self._picked):
                c.blockSignals(True)
                c.clear()
                c.addItems(list(at))
                c.setCurrentText(e)
                c.blockSignals(False)
        no_omega = bool(alloy.NO_OMEGA & set(at))
        item = self.key.model().item(list(KEYS.values()).index("omega"))
        item.setEnabled(not no_omega)
        item.setToolTip("C·N·P 는 녹는점 값이 합금 계산에 맞지 않아 Ω 를 쓰지 않습니다." if no_omega else "")
        if no_omega and KEYS[self.key.currentText()] == "omega":
            self.key.setCurrentIndex(0)
        self._reset_range()

    def _axis_changed(self, i: int, element: str):
        if element in self._picked and self._picked[i] != element:  # 다른 칸에서 쓰던 원소면 서로 맞바꿈
            j = self._picked.index(element)
            self._picked[j] = self._picked[i]
            self.axes[j].blockSignals(True)
            self.axes[j].setCurrentText(self._picked[j])
            self.axes[j].blockSignals(False)
        self._picked[i] = element
        self._reset_range()

    def _reset_range(self):
        """축마다 기준 조성 ±10 at.%."""
        at = self._composition()
        for n, e in enumerate(self._picked[:2]):
            v = at.get(e, 0)
            for s, limit in zip(self.spins[2 * n:2 * n + 2], (max(0, v - 10), min(100, v + 10))):
                s.blockSignals(True)
                s.setValue(round(limit))
                s.blockSignals(False)
        self.schedule()

    def draw(self):
        self.canvas.figure.clear()
        self.hint.setText(self._draw())
        self.canvas.draw()

    def _draw(self) -> str:
        """그리고 안내 문구를 돌려줌."""
        base, (x, y, rest) = self._composition(), self._picked
        if not base:
            return "원소가 3개 이상인 조성을 왼쪽에 적으면 그려집니다."
        x0, x1, y0, y1 = (s.value() for s in self.spins)
        if x0 >= x1 or y0 >= y1:
            return "⚠ 최소는 최대보다 작아야 합니다."
        label = self.key.currentText()
        key = KEYS[label]
        xs, ys = np.linspace(x0, x1, STEPS), np.linspace(y0, y1, STEPS)
        z = np.ma.masked_invalid(alloy.color_map(base, x, y, rest, xs, ys, key))
        if z.count() == 0:
            return f"⚠ 이 범위에서는 합계가 100 at.%를 넘어 {rest}(으)로 맞출 수 없습니다."
        capped = key == "omega" and z.max() > OMEGA_TOP
        levels = MaxNLocator(12).tick_values(min(z.min(), OMEGA_TOP - 1) if capped else z.min(),
                                             OMEGA_TOP if capped else z.max())
        fixed = {e: v for e, v in base.items() if e not in (x, y, rest)}
        with rc_context(theme.PLOT_RC):
            fig = self.canvas.figure
            ax = fig.subplots()
            filled = ax.contourf(xs, ys, z, levels, cmap="viridis", extend="max" if capped else "neither")
            lines = ax.contour(xs, ys, z, levels[::2], colors="white", linewidths=0.6, linestyles="solid")
            ax.clabel(lines, fontsize=8, fmt="%g")
            fig.colorbar(filled, ax=ax, label=label)
            ax.plot(base[x], base[y], "*", ms=14, mfc="white", mec="black", ls="none")
            ax.set(xlim=(x0, x1), ylim=(y0, y1), xlabel=f"{x} (at.%)", ylabel=f"{y} (at.%)",
                   title=f"{label.split()[0]} — 나머지 {rest}" + (f", {alloy.text_of(fixed)} 고정" if fixed else ""))
            ax.grid(False)

        def at_mouse(vx, vy):
            at = alloy.on_map(base, x, y, rest, vx, vy) if vx >= 0 and vy >= 0 else None
            v = alloy.indicators(at)[key] if at else None
            return "" if v is None else f"{alloy.text_of({e: a for e, a in at.items() if a})} → {label.split()[0]} {v:.2f}"
        ax.format_coord = at_mouse
        return (f"★ = 기준 조성. 가로·세로 원소를 바꾼 만큼 {rest} 로 100 at.%를 맞춥니다. 지도 위에 마우스를 올리면 그 자리의 조성과 값이 지도 아래에 나옵니다."
                + (" 흰 부분은 합계가 100 at.%를 넘는 조성입니다." if z.count() < z.size else "")
                + (f" Ω 는 {OMEGA_TOP} 이상을 한 색으로 묶었습니다." if capped else ""))


class AlloyTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.edit = QPlainTextEdit("Fe78Si9B13\nFe73.5Si13.5B9Nb3Cu1\nFe80P13C7")
        self.edit.setAccessibleName("조성식")
        self.edit.setAcceptDrops(False)  # 파일을 끌어다 놓으면 글자로 넣지 말고 창이 열게
        self.edit.textChanged.connect(self.update_table)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setSpacing(10)
        lv.addWidget(theme.section("조성식 (한 줄에 하나)"))
        lv.addWidget(self.edit, 1)
        lv.addWidget(theme.hint(
            "at%: Fe78Si9B13\nwt%: Fe-18Cr-8Ni (하이픈으로 나눔, 숫자 없는 원소가 잔부)\n\n"
            "ΔHmix 가 음수로 클수록, 원자 크기 차이 δ 가 클수록 비정질이 되기 쉬운 쪽입니다. "
            "Ω = Tm·ΔSmix/|ΔHmix| 는 클수록 고용체가 되기 쉬운 쪽입니다.\n\n"
            "참고용입니다. 냉각 속도·입도·산소는 반영하지 못하고 Ms·Hc 는 예측하지 않습니다. "
            "δ 는 원자 반지름 자료마다 달라 다른 논문 값과 바로 비교하지 마세요."))
        theme.card(left)
        self.table = QTableWidget()
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        copy = QPushButton("지표 표 복사(Excel 붙여넣기)")
        copy.clicked.connect(lambda: (_copy_table(self.table), mw.status.setText("표를 복사했습니다.")))
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setSpacing(10)
        rv.addWidget(theme.section("비정질 형성 지표"))
        rv.addWidget(self.table, 1)
        rv.addWidget(copy)
        theme.card(right)
        self.map = MapPanel()
        theme.card(self.map)
        column = QSplitter(Qt.Orientation.Vertical)
        column.setHandleWidth(12)
        column.addWidget(right)
        column.addWidget(self.map)
        column.setSizes([230, 590])
        split = QSplitter()
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(column)
        split.setSizes([380, 900])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 8)
        lay.addWidget(split)
        self.update_table()

    def update_table(self):
        rows = [row_of(s.strip()) for s in self.edit.toPlainText().splitlines() if s.strip()]
        _fill_table(self.table, HEADERS, rows)
        self.map.set_compositions([(r[0], alloy.parse(r[0])[0]) for r in rows if r[1] is not None])
