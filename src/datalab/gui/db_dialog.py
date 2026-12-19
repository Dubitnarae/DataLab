"""DB 목록 보기·태깅 창: 시료 정보(조성·공정·로트·메모·태그) 편집, 저장해 둔 원본을 다시 열기."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout)

from datalab.gui import theme
from datalab import composition_sheet, db

SAMPLE_COLS = (("name", "시료"), ("composition", "조성"), ("process", "공정"), ("lot", "로트"),
               ("memo", "메모"), ("tags", "태그(쉼표로 구분)"), ("n", "측정 수"))
EDITABLE = (*db.Store.SAMPLE_FIELDS, "tags")


class DbDialog(QDialog):
    def __init__(self, main, root):
        super().__init__(main)
        self.main = main
        self.store = db.Store(root)
        self.finished.connect(self.store.close)
        self.setWindowTitle("DB 목록·태깅")
        self.resize(900, 600)

        self.search = QLineEdit()
        self.search.setPlaceholderText("검색: 이름·조성·공정·로트·메모·태그·파일 이름 (띄어쓰기 = 모두 포함)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill_samples)
        self.kind = QComboBox()
        self.kind.addItems(["전체", "VSM", "XRD", "STA", "SEM", "LCR", "XPS", "ICP", "인장"])
        self.kind.currentTextChanged.connect(self._fill_samples)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(QLabel("종류"))
        top.addWidget(self.kind)

        self.samples = QTableWidget(0, len(SAMPLE_COLS))
        self.samples.setHorizontalHeaderLabels([t for _, t in SAMPLE_COLS])
        self.samples.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.samples.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.samples.horizontalHeader().setStretchLastSection(True)
        self.meas = QTableWidget(0, 4)
        self.meas.setHorizontalHeaderLabels(["종류", "원본 파일 이름", "측정일", "DB 저장일"])
        self.meas.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.meas.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.meas.horizontalHeader().setStretchLastSection(True)
        self.meas.cellDoubleClicked.connect(lambda *_: self.open_selected())

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.samples)
        split.addWidget(self.meas)
        open_btn = QPushButton("선택 측정 열기")
        theme.primary(open_btn)
        open_btn.clicked.connect(self.open_selected)
        cmp_btn = QPushButton("결과 비교표...")
        cmp_btn.setToolTip("지금 목록에 보이는 시료(검색·종류 적용)의 측정 결과를 한 표로 — 열 머리를 눌러 정렬, Excel 저장")
        cmp_btn.clicked.connect(self.compare)
        self.info = theme.hint("칸을 더블클릭해 고치면 바로 저장됩니다. Ctrl·Shift 로 여러 시료를 골라 로트를 한 번에 붙일 수 있습니다. "
                               "측정을 고르지 않고 열면 고른 시료의 측정 전부를 엽니다.")
        lot_btn = QPushButton("고른 시료 로트 지정...")
        lot_btn.setToolTip("같은 시료(로트·실험)인데 이름이 다른 것들을 묶음 — 고른 줄 전부의 로트 칸에 같은 이름을 넣음")
        lot_btn.clicked.connect(lambda: self.set_lot())
        cand_btn = QPushButton("묶음 후보...")
        cand_btn.setToolTip("로트가 빈 시료 중 이름이 같은데 분석 종류가 다른 것들을 보고 골라서 묶음")
        cand_btn.clicked.connect(lambda: self.candidates())
        lots_btn = QPushButton("로트 비교표...")
        lots_btn.setToolTip("지금 목록의 시료를 로트마다 한 줄로 — VSM·XRD·SEM 등의 결과를 나란히(여럿이면 평균과 최소~최대)")
        lots_btn.clicked.connect(lambda: self.compare_lots())
        group = QHBoxLayout()
        group.addWidget(lot_btn)
        group.addWidget(cand_btn)
        group.addWidget(lots_btn)
        comp_btn = QPushButton("조성표 가져오기...")
        comp_btn.setToolTip("조성표_입력.xlsx 에 적은 조성을 시료의 조성 칸에 — 바뀔 내용을 먼저 보여 주고, 넣기 전에 DB 를 백업")
        comp_btn.clicked.connect(lambda: self.import_compositions())
        group.addWidget(comp_btn)
        group.addStretch(1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.info, 1)
        bak_btn = QPushButton("NAS로 백업...")
        bak_btn.setToolTip("고른 폴더의 DataLab_Backup 에 날짜별 DB 사본과 원본(없는 것만)을 저장")
        bak_btn.clicked.connect(lambda: self.backup())
        mrg_btn = QPushButton("백업 가져오기(병합)...")
        mrg_btn.setToolTip("다른 PC 백업의 datalab_*.sqlite 를 골라 합침 — 같은 원본 파일은 한 번만")
        mrg_btn.clicked.connect(lambda: self.merge())
        bottom.addWidget(bak_btn)
        bottom.addWidget(mrg_btn)
        bottom.addWidget(cmp_btn)
        bottom.addWidget(open_btn)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(group)
        lay.addWidget(split)
        lay.addLayout(bottom)

        self.samples.itemChanged.connect(self._edited)
        self.samples.itemSelectionChanged.connect(self._fill_meas)
        self._fill_samples()

    def _fill_samples(self):
        self.samples.blockSignals(True)
        kind = self.kind.currentText()
        rows = self.store.samples(self.search.text(), None if kind == "전체" else kind)
        self._ids = [s["id"] for s in rows]
        self.samples.setRowCount(len(rows))
        for r, s in enumerate(rows):
            for c, (key, _) in enumerate(SAMPLE_COLS):
                it = QTableWidgetItem("" if s[key] is None else str(s[key]))
                it.setData(Qt.ItemDataRole.UserRole, s["id"])
                if key not in EDITABLE:  # 이름은 같은 시료 묶음 기준이라 여기서 바꾸지 않음
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.samples.setItem(r, c, it)
        self.samples.blockSignals(False)
        self.samples.resizeColumnsToContents()
        if rows:
            self.samples.selectRow(0)
        self._fill_meas()  # 결과가 없으면 측정 목록도 비움

    def _edited(self, it: QTableWidgetItem):
        key = SAMPLE_COLS[it.column()][0]
        self.store.update_sample(it.data(Qt.ItemDataRole.UserRole), key, it.text())
        self.info.setText(f"저장함: {self.samples.item(it.row(), 0).text()} · {SAMPLE_COLS[it.column()][1]}")

    def _picked(self) -> list[tuple[int, int, str]]:
        """고른 시료들의 (줄, id, 이름)."""
        rows = sorted(i.row() for i in self.samples.selectionModel().selectedRows())
        return [(r, self.samples.item(r, 0).data(Qt.ItemDataRole.UserRole), self.samples.item(r, 0).text()) for r in rows]

    def set_lot(self, lot: str | None = None) -> int:
        """고른 시료들의 로트를 한 번에 바꿈. 돌려줌: 바꾼 시료 수."""
        picked = self._picked()
        if not picked:
            return 0
        col = [k for k, _ in SAMPLE_COLS].index("lot")
        now = {self.samples.item(r, col).text() for r, *_ in picked} - {""}
        if lot is None:
            first = next(iter(now)) if len(now) == 1 else db.base_name(picked[0][2]) if not now else ""
            lot, ok = QInputDialog.getText(self, "로트 지정", f"고른 시료 {len(picked)}개에 붙일 로트(묶음) 이름 — 비우면 로트를 지움"
                                           + (f"\n지금 적힌 로트: {', '.join(sorted(now)[:5])}" if now else ""), text=first)
            if not ok:
                return 0
        self.store.set_lot([i for _, i, _ in picked], lot)
        self.samples.blockSignals(True)
        for r, *_ in picked:
            self.samples.item(r, col).setText(lot.strip())
        self.samples.blockSignals(False)
        self.info.setText(f"시료 {len(picked)}개의 로트: {lot.strip() or '지움'}")
        return len(picked)

    def candidates(self) -> "LotCandidates":
        self._cand = LotCandidates(self)
        self._cand.show()
        return self._cand

    def import_compositions(self, path: str | None = None) -> "CompositionImport | None":
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "조성표 고르기", str(self.store.root / "조성표_입력.xlsx"), "Excel (*.xlsx)")
            if not path:
                return None
        try:
            found = composition_sheet.read(path, self.store.samples())
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "조성표를 읽지 못함", str(e))
            return None
        self._comp = CompositionImport(self, *found)
        self._comp.show()
        return self._comp

    def compare_lots(self) -> "CompareDialog | None":
        kind = self.kind.currentText()
        heads, rows = self.store.compare_lots(self._ids, None if kind == "전체" else kind)
        if not rows:
            self.info.setText("지금 목록에 로트가 적힌 시료가 없습니다 — 「고른 시료 로트 지정」이나 「묶음 후보」로 먼저 묶으세요.")
            return None
        self._lots = CompareDialog(self, heads, rows)
        self._lots.setWindowTitle(f"로트 비교표 — 로트 {len(rows)}개")
        self._lots.foot.setText("한 로트에 측정이 여럿이면 평균이고, 옆 「최소~최대」 열에 범위가 나옵니다. "
                                "공정이 다른 시료도 같이 평균되니 처리 전·후는 로트 이름을 나누세요(예: DOE-1 전, DOE-1 후).")
        self._lots.show()
        return self._lots

    def _fill_meas(self):
        self._meas = [{**m, "sample": n} for _, i, n in self._picked() for m in self.store.measurements(i)]
        self.meas.setRowCount(len(self._meas))
        for r, m in enumerate(self._meas):
            for c, key in enumerate(("kind", "file_name", "measured_at", "created_at")):
                self.meas.setItem(r, c, QTableWidgetItem(m[key] or ""))
        self.meas.resizeColumnsToContents()

    def open_selected(self) -> int:
        """고른 측정(없으면 그 시료 전부)의 원본 사본을 본 창에 연다. 이름은 DB 시료 이름. 돌려줌: 연 측정 수."""
        rows = sorted({i.row() for i in self.meas.selectedIndexes()}) or range(len(self._meas))
        ms = [self._meas[r] for r in rows]
        if not ms:
            return 0
        parts: dict[str, tuple[str, dict]] = {}  # 파일 하나에 시료가 여럿인 종류: 고른 번호만 열기
        for m in ms:
            parts.setdefault(str(m["path"]), (Path(m["file_name"]).stem, {}))[1][m["part"]] = m["sample"]
        self.main.open_paths(list(parts), names={str(m["path"]): m["sample"] for m in ms}, parts=parts)
        return len(ms)

    def compare(self) -> "CompareDialog":
        kind = self.kind.currentText()
        heads, rows = self.store.compare(self._ids, None if kind == "전체" else kind)
        self._cmp = CompareDialog(self, heads, rows)
        self._cmp.show()
        return self._cmp

    # shortcut: 백업 폴더를 기억하지 않음(매번 고름), 자주 쓰면 %APPDATA%\datalab 설정에 저장
    def backup(self, folder: str | None = None) -> bool:
        if folder is None:
            folder = QFileDialog.getExistingDirectory(self, "백업할 폴더(NAS) 고르기")
            if not folder:
                return False
        try:
            path = self.store.backup(folder)
        except OSError as e:
            QMessageBox.warning(self, "백업 실패", str(e))
            return False
        self.info.setText(f"백업함: {path}")
        return True

    def merge(self, path: str | None = None) -> dict | None:
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "합칠 백업 DB 고르기", "", "DataLab DB (*.sqlite)")
            if not path:
                return None
        try:
            r = self.store.merge(path)
        except (OSError, sqlite3.Error) as e:
            QMessageBox.warning(self, "병합 실패", f"{e}\n\n이 PC의 DB는 바뀌지 않았습니다.")
            return None
        self._fill_samples()
        self.info.setText(f"병합: 새 시료 {r['samples']}개 · 새 측정 {r['measurements']}개 · "
                          f"이미 있던 측정 {r['skipped']}개 건너뜀")
        return r


class LotCandidates(QDialog):
    """이름이 같은데 분석 종류가 다른 시료 묶음 — 사용자가 보고 체크한 것만 로트로 묶는다."""

    def __init__(self, parent: DbDialog):
        super().__init__(parent)
        self.db = parent
        self.groups = parent.store.lot_candidates()
        self.setWindowTitle(f"묶음 후보 — {len(self.groups)}개")
        self.resize(1000, 600)
        self.table = QTableWidget(len(self.groups), 4)
        self.table.setHorizontalHeaderLabels(["묶기 · 로트 이름", "분석 종류", "시료 수", "묶일 시료(괄호 = 원본 폴더)"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        for r, g in enumerate(self.groups):
            first = QTableWidgetItem(g["name"])
            first.setFlags(first.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            first.setCheckState(Qt.CheckState.Unchecked)
            names = QTableWidgetItem(", ".join(g["samples"]))
            names.setToolTip("\n".join(g["samples"]))
            for c, it in enumerate((first, QTableWidgetItem(", ".join(g["kinds"])), QTableWidgetItem(str(len(g["ids"]))), names)):
                self.table.setItem(r, c, it)
        for c in range(3):
            self.table.resizeColumnToContents(c)
        go = theme.primary(QPushButton("체크한 것 묶기"))
        go.clicked.connect(self.apply)
        bottom = QHBoxLayout()
        bottom.addWidget(theme.hint("이름만 같고 다른 시료일 수 있으니 폴더 날짜를 보고 같은 시료만 체크하세요. "
                                    "잘못 묶으면 DB 목록에서 로트를 지우면 됩니다."), 1)
        bottom.addWidget(go)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addLayout(bottom)

    def apply(self) -> int:
        on = [g for r, g in enumerate(self.groups) if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]
        for g in on:
            self.db.store.set_lot(g["ids"], g["name"])
        if on:
            self.db._fill_samples()
            self.db.info.setText(f"묶음 {len(on)}개를 로트로 지정함")
            self.accept()
        return len(on)


class CompositionImport(QDialog):
    """조성표에서 읽은 것 미리 보기 — 체크한 줄만 시료의 조성 칸에 넣는다."""

    def __init__(self, parent: DbDialog, changes: list[dict], problems: list[str], same: int):
        super().__init__(parent)
        self.db, self.changes = parent, changes
        self.setWindowTitle(f"조성표 가져오기 — 바뀔 시료 {len(changes)}개")
        self.resize(1000, 600)
        self.table = QTableWidget(len(changes), 5)
        self.table.setHorizontalHeaderLabels(["넣기 · 시료", "지금 조성", "넣을 조성", "적은 곳", "확인할 것"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        for r, c in enumerate(changes):
            for n, key in enumerate(("name", "old", "new", "source", "note")):
                self.table.setItem(r, n, QTableWidgetItem(c[key]))
            first = self.table.item(r, 0)
            first.setFlags(first.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            first.setCheckState(Qt.CheckState.Unchecked if c["note"] else Qt.CheckState.Checked)
        self.table.resizeColumnsToContents()
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 3)
        if problems:
            lay.addWidget(QLabel(f"넣지 못하는 것 {len(problems)}개"))
            self.problems = QPlainTextEdit("\n".join(problems), readOnly=True)
            lay.addWidget(self.problems, 1)
        text = "체크한 줄만 넣습니다. 「확인할 것」이 있는 줄은 체크를 빼 두었으니 보고 맞으면 체크하세요."
        if not changes:
            text = "새로 넣을 조성이 없습니다. 조성표의 노란 칸에 적고 저장했는지 확인하세요."
        if same:
            text += f" 이미 같은 조성인 시료 {same}개는 뺐습니다."
        go = theme.primary(QPushButton("체크한 것 넣기"))
        go.setEnabled(bool(changes))
        go.clicked.connect(self.apply)
        bottom = QHBoxLayout()
        bottom.addWidget(theme.hint(text), 1)
        bottom.addWidget(go)
        lay.addLayout(bottom)

    def apply(self) -> int:
        on = {c["id"]: c["new"] for r, c in enumerate(self.changes)
              if self.table.item(r, 0).checkState() == Qt.CheckState.Checked}
        if not on:
            return 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)  # DB 가 1 GB 를 넘어 백업에 몇 초
        try:
            bak = self.db.store.set_compositions(on)
        except (OSError, sqlite3.Error) as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "조성을 넣지 못함", f"{e}\n\nDB는 바뀌지 않았습니다.")
            return 0
        QApplication.restoreOverrideCursor()
        self.db._fill_samples()
        self.db.info.setText(f"시료 {len(on)}개에 조성을 넣음. 넣기 전 DB 백업: {bak}")
        self.accept()
        return len(on)


class CompareDialog(QDialog):
    """결과 비교표: 측정 한 줄씩. 열 머리를 누르면 정렬(숫자는 숫자 크기로), Excel 저장."""

    def __init__(self, parent, heads: list[str], rows: list[list]):
        super().__init__(parent)
        self.heads, self.rows = heads, rows
        self.setWindowTitle(f"결과 비교표 — 측정 {len(rows)}개")
        self.resize(1100, 500)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._fill(heads, rows)
        save = QPushButton("Excel로 저장...")
        save.clicked.connect(lambda: self.save_xlsx())
        self.foot = QLabel("열 머리를 누르면 정렬합니다. Excel에는 DB 값 그대로(정렬 전 순서) 저장합니다.")
        bottom = QHBoxLayout()
        bottom.addWidget(self.foot, 1)
        bottom.addWidget(save)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addLayout(bottom)

    def _fill(self, heads: list[str], rows: list[list]):
        self.table.setSortingEnabled(False)  # 채우는 중에 정렬되면 줄이 섞임
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.clear()
        self.table.setRowCount(len(rows))
        self.table.setColumnCount(len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                it = QTableWidgetItem()
                if isinstance(v, (int, float)):
                    it.setData(Qt.ItemDataRole.DisplayRole, v)  # 숫자로 넣어야 정렬이 크기 순
                else:
                    it.setText("" if v is None else str(v))
                self.table.setItem(r, c, it)
        self.table.setSortingEnabled(True)
        self.table.resizeColumnsToContents()

    def save_xlsx(self, path: str | None = None) -> bool:
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Excel로 저장", str(db.DATA_DIR / "결과비교.xlsx"),
                                                  "Excel (*.xlsx)")
            if not path:
                return False
        try:
            db.write_xlsx(path, self.heads, self.rows)
        except OSError as e:  # Excel에서 열어 둔 파일이면 PermissionError
            QMessageBox.warning(self, "저장 실패", f"{e}\n\nExcel에서 열려 있으면 닫고 다시 저장하세요.")
            return False
        return True
