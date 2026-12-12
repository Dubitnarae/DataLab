"""XPS 시료 비교표 창: 원자 % 또는 원소 선별 성분 면적 비를 표 + 누적 막대그래프로."""

from __future__ import annotations

from matplotlib import rc_context
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSplitter

from datalab.analysis import xps as xps_an
from datalab.gui import theme
from datalab.gui.db_dialog import CompareDialog


class XpsDialog(CompareDialog):
    def __init__(self, parent, views: dict):
        super().__init__(parent, *xps_an.flat(views))  # Excel 은 전체 표, 화면은 고른 보기만
        self.views = views
        n = len(self.rows)
        self.setWindowTitle(f"XPS 시료 비교표 — 시료 {n}개")
        self.resize(1200, 800)
        self.foot.setText("열 머리를 누르면 정렬합니다. Excel에는 원자 %와 모든 원소의 면적 비를 한 표로 저장합니다.")
        self.view = QComboBox()
        self.view.addItems(list(views))
        self.view.currentTextChanged.connect(self._show)
        self.note = theme.hint("")
        self.canvas = FigureCanvasQTAgg(Figure(layout="constrained"))
        top = QHBoxLayout()
        top.addWidget(QLabel("보기"))
        top.addWidget(self.view)
        top.addWidget(self.note, 1)
        split = QSplitter(Qt.Orientation.Vertical)
        lay = self.layout()
        lay.insertLayout(0, top)
        lay.insertWidget(1, theme.ToolBar(self.canvas, self))
        lay.insertWidget(2, split, 1)
        split.addWidget(self.canvas)
        split.addWidget(self.table)
        split.setSizes([420, 300])
        self._show(self.view.currentText())

    def _show(self, name: str):
        heads, rows = self.views[name]
        self._fill(heads, rows)
        at = name == "원자 %"
        self.note.setText("Survey 피크만으로 합계 100 %(Auger 피크는 뺌). 빈칸은 0이 아니라 Survey 에서 피크를 지정하지 않은 원소입니다." if at else
                          "성분 글자(A·B·C)는 시료마다 뜻이 달라 결합 에너지가 가까운 성분끼리 자동으로 묶었습니다. "
                          "「실제 BE」 열에서 같은 상태가 맞는지 확인하세요.")
        bars = [i for i, h in enumerate(heads) if h.endswith("(at.%)" if at else "면적 비 (%)")]
        fig = self.canvas.figure
        fig.clear()
        with rc_context(theme.PLOT_RC):
            import matplotlib

            ax = fig.subplots()
            base = [0.0] * len(rows)
            cmap = matplotlib.colormaps["tab20"]  # 원소가 10개를 넘어도 색이 안 겹침
            for k, i in enumerate(bars):
                v = [r[i] or 0.0 for r in rows]
                label = heads[i].replace(" (at.%)", "").replace(" 면적 비 (%)", "")
                b = ax.bar(range(len(rows)), v, 0.7, bottom=base, label=label, color=cmap(k % 20))
                ax.bar_label(b, [f"{q:.1f}" if q >= 4 else "" for q in v], label_type="center", fontsize=8)
                base = [a + q for a, q in zip(base, v)]
            ax.set_xticks(range(len(rows)), [r[0] for r in rows], rotation=35 if len(rows) > 5 else 0,
                          ha="right" if len(rows) > 5 else "center")
            ax.set_ylabel("원자 % (at.%)" if at else f"{name} 면적 비 (%)")
            ax.set_ylim(0, 100)
            ax.grid(False)
            h, lb = ax.get_legend_handles_labels()
            ax.legend(h[::-1], lb[::-1], loc="upper left", bbox_to_anchor=(1.0, 1.0))  # 쌓인 순서대로
            self.canvas.draw()
