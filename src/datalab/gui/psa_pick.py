"""그래프 탭에 PSA 측정 넣기 — PSA 뷰어 library.json 에서 기록을 골라 시료로 연다."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

from datalab.analysis import link
from datalab.gui import theme


class PsaPick(QDialog):
    def __init__(self, parent, library: Path = link.PSA_LIBRARY):
        super().__init__(parent)
        self.setWindowTitle("PSA 측정 불러오기")
        self.resize(620, 560)
        self.records: list[dict] = []
        self.info = theme.hint("")
        self.search = QLineEdit()
        self.search.setPlaceholderText("검색(시료·파일·SOP·로트, 띄어 쓰면 모두 포함)")
        self.search.textChanged.connect(self._filter)
        self.list = QListWidget()
        pick = QPushButton("다른 library.json...")
        pick.setToolTip("PSA 뷰어의 저장 폴더를 옮겼으면 그 안의 library.json 을 고르세요.")
        pick.clicked.connect(self._choose)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("체크한 측정 열기")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v = QVBoxLayout(self)
        v.addWidget(self.info)
        v.addWidget(self.search)
        v.addWidget(self.list)
        v.addWidget(pick)
        v.addWidget(bb)
        self.load(library)

    def load(self, library: Path):
        try:
            rows = link.load_psa(library)
        except (OSError, ValueError) as e:
            self.info.setText(f"PSA 뷰어 목록을 못 읽었습니다({library}): {e}")
            return
        self.records = sorted(rows, key=lambda r: -(r.get("measTime") or 0))
        self.list.clear()
        for r in self.records:
            t = datetime.fromtimestamp(r["measTime"] / 1000).strftime("%Y-%m-%d") if r.get("measTime") else ""
            d50 = f" · D50 {r['D50']:.1f} µm" if r.get("D50") else ""
            it = QListWidgetItem(f"{r.get('sample') or '(이름 없음)'} · {t} · {r.get('name') or ''}{d50}"
                                 + (f" · {r['sop']}" if r.get("sop") else "") + (f" · {r['lot']}" if r.get("lot") else ""))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.info.setText(f"PSA 뷰어 기록 {len(self.records)}개 — {library}")
        self._filter()

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "PSA 뷰어 library.json", "", "library.json (*.json)")
        if path:
            self.load(Path(path))

    def _filter(self):
        words = self.search.text().casefold().split()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(not all(w in it.text().casefold() for w in words))

    def checked(self) -> list[dict]:
        return [r for i, r in enumerate(self.records) if self.list.item(i).checkState() == Qt.CheckState.Checked]
