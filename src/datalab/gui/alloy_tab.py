"""합금 조성 탭: 조성식을 한 줄에 하나씩 적으면 비정질 형성 지표를 표로 비교. 계산은 analysis/alloy.py."""

from __future__ import annotations

from PySide6.QtWidgets import QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QVBoxLayout, QWidget

from datalab.analysis import alloy
from datalab.gui import theme
from datalab.gui.tabs import _copy_table, _fill_table

HEADERS = ["입력", "ΔHmix (kJ/mol)", "ΔSmix (J/mol·K)", "δ (%)", "Ω", "비고", "at.%", "wt.%"]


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
        split = QSplitter()
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([380, 900])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 8)
        lay.addWidget(split)
        self.update_table()

    def update_table(self):
        _fill_table(self.table, HEADERS, [row_of(s.strip()) for s in self.edit.toPlainText().splitlines() if s.strip()])
