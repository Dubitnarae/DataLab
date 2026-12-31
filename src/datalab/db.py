"""측정 이력 DB(SQLite) + 원본 저장소.

문서\\DataLab_Data\\datalab.sqlite 와 originals\\<sha256>.<확장자>. 같은 원본 파일은 SHA256으로 한 번만 저장한다.
네트워크 드라이브(RaiDrive/WebDAV)에 직접 두지 않는다(CLAUDE.md) — NAS는 백업·병합 대상.
"""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

DATA_DIR = Path.home() / "Documents" / "DataLab_Data"

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, composition TEXT, process TEXT, lot TEXT, memo TEXT,
    created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY, sample_id INTEGER NOT NULL REFERENCES samples(id), kind TEXT NOT NULL,
    file_sha256 TEXT NOT NULL UNIQUE, file_name TEXT NOT NULL, measured_at TEXT, instrument TEXT,
    raw_meta_json TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS results (
    measurement_id INTEGER NOT NULL REFERENCES measurements(id) ON DELETE CASCADE, key TEXT NOT NULL,
    value, unit TEXT, analysis_version TEXT NOT NULL, PRIMARY KEY (measurement_id, key));
CREATE TABLE IF NOT EXISTS tags (
    sample_id INTEGER NOT NULL REFERENCES samples(id), tag TEXT NOT NULL, PRIMARY KEY (sample_id, tag));
CREATE TABLE IF NOT EXISTS psa_links (
    sample_id INTEGER NOT NULL REFERENCES samples(id), psa_key TEXT NOT NULL, record_json TEXT NOT NULL,
    PRIMARY KEY (sample_id, psa_key));
CREATE INDEX IF NOT EXISTS measurements_sample ON measurements(sample_id, kind);
"""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _plain(o):
    """JSON 에 numpy 값·배열(SEM 입자 윤곽)을 숫자 그대로."""
    return o.tolist() if hasattr(o, "tolist") else str(o)


def _copy_verified(src: Path, dest: Path, digest: str):
    """dest가 없으면 src를 복사하고 SHA256을 대조한다. 다르면 지우고 OSError."""
    if dest.exists():
        return
    tmp = dest.with_suffix(dest.suffix + ".part")  # 복사 도중 끊겨도 반쪽 파일이 원본 행세를 하지 않게
    shutil.copyfile(src, tmp)
    if sha256(tmp) != digest:  # 이 PC는 큰 파일 비트 깨짐 이력이 있음
        tmp.unlink()
        raise OSError(f"복사본이 원본과 다릅니다: {src.name}")
    tmp.replace(dest)


def base_name(sample: str) -> str:
    """시료 이름에서 자동 저장이 붙인 「 (폴더)」 꼬리를 뗀 것."""
    return sample.split(" (")[0].strip()


class Store:
    def __init__(self, root: str | Path = DATA_DIR):
        self.root = Path(root)
        (self.root / "originals").mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.root / "datalab.sqlite")
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.executescript(SCHEMA)

    def close(self):
        self.con.close()

    def add_measurement(self, path: str | Path, kind: str, sample: str, results: dict[str, tuple],
                        analysis_version: str, measured_at: str | None = None, instrument: str | None = None,
                        meta: dict | None = None, part: int | None = None) -> tuple[int, bool]:
        """원본을 복사하고 측정·결과를 기록한다. results = {key: (value, unit)}.

        part: 파일 하나에 시료가 여럿일 때(ICP·인장) 파일 안 번호 — file_sha256 칸에 「SHA#번호」로 적어 측정을 나눈다.

        같은 원본(SHA256)이 이미 있으면 측정은 그대로 두고 결과(와 meta 를 줬으면 meta)만 새 값으로 바꾼다. 돌려줌: (측정 id, 새로 넣었나).
        """
        path = Path(path)
        digest = sha256(path)
        _copy_verified(path, self.root / "originals" / f"{digest}{path.suffix.lower()}", digest)
        if part is not None:
            digest = f"{digest}#{part}"
        with self.con:
            row = self.con.execute("SELECT id FROM measurements WHERE file_sha256 = ?", (digest,)).fetchone()
            new = row is None
            if new:
                self.con.execute("INSERT OR IGNORE INTO samples (name, created_at) VALUES (?, ?)", (sample, _now()))
                sid = self.con.execute("SELECT id FROM samples WHERE name = ?", (sample,)).fetchone()[0]
                mid = self.con.execute(
                    "INSERT INTO measurements (sample_id, kind, file_sha256, file_name, measured_at, instrument,"
                    " raw_meta_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (sid, kind, digest, path.name, measured_at, instrument,
                     json.dumps(meta or {}, ensure_ascii=False, default=_plain), _now())).lastrowid
            else:
                mid = row[0]
                if meta is not None:
                    self.con.execute("UPDATE measurements SET raw_meta_json = ? WHERE id = ?",
                                     (json.dumps(meta, ensure_ascii=False, default=_plain), mid))
                self.con.execute("DELETE FROM results WHERE measurement_id = ?", (mid,))
            self.con.executemany(
                "INSERT INTO results (measurement_id, key, value, unit, analysis_version) VALUES (?, ?, ?, ?, ?)",
                [(mid, k, v, u, analysis_version) for k, (v, u) in results.items() if v is not None])
        return mid, new

    def _original(self, root: Path, sha: str, file_name: str) -> Path:
        """원본 사본 경로(「SHA#번호」의 번호는 뗌)."""
        return root / "originals" / f"{sha.split('#')[0]}{Path(file_name).suffix.lower()}"

    def up_to_date(self, digest: str, analysis_version: str) -> bool:
        """같은 원본(SHA256)이 있고 다시 잴 필요가 없는가: 지금 해석 버전이거나 손으로 고친 것."""
        row = self.con.execute("SELECT id, raw_meta_json FROM measurements WHERE file_sha256 = ?", (digest,)).fetchone()
        if row is None:
            return False
        if json.loads(row[1] or "{}").get("edited"):
            return True
        return self.con.execute("SELECT 1 FROM results WHERE measurement_id = ? AND analysis_version = ?",
                                (row[0], analysis_version)).fetchone() is not None

    def file_keys(self, digest: str) -> list[str]:
        """이 원본(SHA256)으로 저장한 측정들의 file_sha256 값(「SHA」 또는 「SHA#번호」들)."""
        return [k for k, in self.con.execute("SELECT file_sha256 FROM measurements WHERE file_sha256 = ?"
                                             " OR file_sha256 LIKE ? || '#%'", (digest, digest))]

    def fill_source(self, digest: str, source: str) -> bool:
        """저장한 측정에 원본 경로가 없거나, 적어 둔 경로의 파일이 지워졌으면(사본 폴더 정리) 채운다(다시 재지 않음).
        돌려줌: 바꿨는가."""
        row = self.con.execute("SELECT id, raw_meta_json FROM measurements WHERE file_sha256 = ?", (digest,)).fetchone()
        if row is None:
            return False
        meta = json.loads(row[1] or "{}")
        old = meta.get("source_path")
        if old == source or (old and Path(old).exists()):
            return False
        meta["source_path"] = source
        with self.con:
            self.con.execute("UPDATE measurements SET raw_meta_json = ? WHERE id = ?",
                             (json.dumps(meta, ensure_ascii=False), row[0]))
        return True

    def sem_saved(self, digest: str | None = None) -> list[dict]:
        """저장한 SEM 사진: sha·sample·file_name·path(원본 사본)·meta. digest 를 주면 그 원본만."""
        rows = self.con.execute(
            "SELECT m.file_sha256, s.name, m.file_name, m.raw_meta_json FROM measurements m"
            " JOIN samples s ON s.id = m.sample_id WHERE m.kind = 'SEM' AND (? IS NULL OR m.file_sha256 = ?)"
            " ORDER BY s.name, m.file_name", (digest, digest)).fetchall()
        return [{"sha": sha, "sample": s, "file_name": f, "meta": json.loads(meta),
                 "path": self._original(self.root, sha, f)} for sha, s, f, meta in rows]

    def fill_sample(self, name: str, lot: str, process: str):
        """시료의 빈 로트·공정 칸만 채운다(사용자가 적은 값은 그대로)."""
        with self.con:
            self.con.execute("UPDATE samples SET lot = COALESCE(lot, ?), process = COALESCE(process, ?) WHERE name = ?",
                             (lot or None, process or None, name))

    def psa_links(self, sample: str) -> dict[str, dict]:
        """시료에 연결해 둔 PSA 기록 {key: 저장 당시 기록}."""
        rows = self.con.execute("SELECT l.psa_key, l.record_json FROM psa_links l JOIN samples s ON s.id = l.sample_id"
                                " WHERE s.name = ?", (sample,)).fetchall()
        return {k: json.loads(r) for k, r in rows}

    def set_psa_links(self, sample: str, records: dict[str, dict], lot: str = "", process: str = ""):
        """시료의 PSA 연결을 records 로 바꾼다. PSA 목록이 바뀌어도 그릴 수 있게 기록을 통째로 저장."""
        with self.con:
            self.con.execute("INSERT OR IGNORE INTO samples (name, created_at) VALUES (?, ?)", (sample, _now()))
            sid = self.con.execute("SELECT id FROM samples WHERE name = ?", (sample,)).fetchone()[0]
            self.con.execute("DELETE FROM psa_links WHERE sample_id = ?", (sid,))
            self.con.executemany("INSERT INTO psa_links VALUES (?, ?, ?)",
                                 [(sid, k, json.dumps(r, ensure_ascii=False)) for k, r in records.items()])
        self.fill_sample(sample, lot, process)

    def counts(self) -> tuple[int, int]:
        """(시료 수, 측정 수)."""
        return (self.con.execute("SELECT COUNT(*) FROM samples").fetchone()[0],
                self.con.execute("SELECT COUNT(*) FROM measurements").fetchone()[0])

    def samples(self, text: str = "", kind: str | None = None) -> list[dict]:
        """시료 목록(이름순): id·name·composition·process·lot·memo·tags(쉼표로 이음)·n(측정 수).

        text: 띄어쓰기로 나눈 단어가 모두 이름·조성·공정·로트·메모·태그·원본 파일 이름 어딘가에 든 시료만(대소문자 무시).
        kind: 'VSM'·'XRD'면 그 종류 측정이 있는 시료만.
        """
        rows = self.con.execute(
            "SELECT s.id, s.name, s.composition, s.process, s.lot, s.memo,"
            " (SELECT GROUP_CONCAT(tag, ', ') FROM (SELECT tag FROM tags WHERE sample_id = s.id ORDER BY tag)),"
            " (SELECT COUNT(*) FROM measurements WHERE sample_id = s.id),"
            " (SELECT GROUP_CONCAT(file_name, ' ') FROM measurements WHERE sample_id = s.id)"
            " FROM samples s WHERE ? IS NULL OR EXISTS"
            " (SELECT 1 FROM measurements WHERE sample_id = s.id AND kind = ?) ORDER BY s.name",
            (kind, kind)).fetchall()
        keys = ("id", "name", "composition", "process", "lot", "memo", "tags", "n")
        words = text.casefold().split()
        out = []
        for r in rows:
            hay = " ".join(str(v) for v in (*r[1:7], r[8]) if v).casefold()
            if all(w in hay for w in words):
                out.append(dict(zip(keys, r)))
        return out

    SAMPLE_FIELDS = ("composition", "process", "lot", "memo")

    def update_sample(self, sample_id: int, field: str, value: str):
        """시료 정보 한 칸을 바꾼다. field = SAMPLE_FIELDS 또는 'tags'(쉼표로 나눈 태그 전체를 바꿈)."""
        value = value.strip()
        with self.con:
            if field == "tags":
                self.con.execute("DELETE FROM tags WHERE sample_id = ?", (sample_id,))
                tags = {t.strip() for t in value.split(",") if t.strip()}
                self.con.executemany("INSERT INTO tags (sample_id, tag) VALUES (?, ?)", [(sample_id, t) for t in tags])
            elif field in self.SAMPLE_FIELDS:  # 열 이름을 SQL에 넣으므로 허용 목록만
                self.con.execute(f"UPDATE samples SET {field} = ? WHERE id = ?", (value or None, sample_id))
            else:
                raise ValueError(field)

    def measurements(self, sample_id: int) -> list[dict]:
        """시료의 측정 목록: id·kind·file_name·measured_at·created_at·path(원본 사본)·part(파일 안 번호 또는 None)."""
        rows = self.con.execute("SELECT id, kind, file_name, measured_at, created_at, file_sha256,"
                                " CASE WHEN kind = 'XPS' THEN json_extract(raw_meta_json, '$.source_path') END"
                                " FROM measurements WHERE sample_id = ? ORDER BY created_at, id", (sample_id,)).fetchall()
        return [{"id": i, "kind": k, "file_name": f, "measured_at": ma, "created_at": c,
                 "part": int(sha.split("#")[1]) if "#" in sha else None,
                 # 처리 문서(.vgp)는 옆 「….DATA」 폴더가 있어야 열려 사본 말고 원래 자리에서
                 "path": Path(src) if src and f.lower().endswith(".vgp") else self._original(self.root, sha, f)}
                for i, k, f, ma, c, sha, src in rows]

    def set_lot(self, sample_ids: list[int], lot: str):
        """여러 시료의 로트(묶음 이름)를 한 번에. 빈 글이면 지움."""
        with self.con:
            self.con.executemany("UPDATE samples SET lot = ? WHERE id = ?", [(lot.strip() or None, i) for i in sample_ids])

    def set_compositions(self, comps: dict[int, str]) -> Path:
        """시료 {id: 조성}을 한꺼번에. 먼저 DB 만 「DB백업」 폴더에 떠 두고, 백업이 안 되면 아무것도 바꾸지 않는다. 돌려줌: 백업 경로."""
        out = self.root / "DB백업"
        out.mkdir(exist_ok=True)
        bak = out / f"datalab_조성표전_{datetime.now():%Y%m%d_%H%M%S}.sqlite"
        self._snapshot(bak)
        with self.con:
            self.con.executemany("UPDATE samples SET composition = ? WHERE id = ?", [(c, i) for i, c in comps.items()])
        return bak

    def compositions(self) -> list[str]:
        """시료에 적힌 서로 다른 조성(글자순)."""
        return [c for c, in self.con.execute(
            "SELECT DISTINCT composition FROM samples WHERE composition <> '' ORDER BY composition")]

    def measured(self, kind: str, key: str) -> list[tuple]:
        """조성이 적힌 시료의 결과 key 값: (조성, 시료 이름·공정·파일 이름을 이은 글, 값, 단위, 최대 자기장 또는 None)."""
        return self.con.execute(
            "SELECT s.composition, s.name || ' ' || COALESCE(s.process, '') || ' ' || m.file_name, r.value, r.unit,"
            " (SELECT value FROM results WHERE measurement_id = m.id AND key = 'H_max')"
            " FROM samples s JOIN measurements m ON m.sample_id = s.id JOIN results r ON r.measurement_id = m.id"
            " WHERE s.composition <> '' AND m.kind = ? AND r.key = ?", (kind, key)).fetchall()

    def _snapshot(self, target: Path):
        """DB 사본을 target 에. 도중에 실패하면 반쪽 파일을 남기지 않는다."""
        target.unlink(missing_ok=True)
        snap = sqlite3.connect(target)
        try:
            self.con.backup(snap)
        except sqlite3.Error:
            snap.close()
            target.unlink()
            raise
        snap.close()

    def lot_candidates(self) -> list[dict]:
        """로트가 빈 시료 중 「 (폴더)」를 뗀 이름이 같고 측정 종류가 둘 이상인 묶음: name·kinds·ids·samples(시료 이름).
        이름만 같고 다른 시료일 수 있어 묶을지는 사용자가 정한다. 「#1」「A1」처럼 짧은 이름은 우연이 많아 뺌."""
        groups: dict[str, dict] = {}
        for i, name, kind in self.con.execute(
                "SELECT s.id, s.name, m.kind FROM samples s JOIN measurements m ON m.sample_id = s.id"
                " WHERE s.lot IS NULL GROUP BY s.id, m.kind ORDER BY s.name"):
            b = base_name(name)
            if len(b) < 4 or not any(c.isalpha() for c in b) or not any(c.isdigit() for c in b):
                continue
            g = groups.setdefault(b.casefold(), {"name": b, "kinds": [], "samples": {}})
            g["samples"][i] = name
            if kind not in g["kinds"]:
                g["kinds"].append(kind)
        return [{**g, "ids": list(g["samples"]), "samples": list(g["samples"].values())}
                for g in groups.values() if len(g["kinds"]) > 1]

    def compare_lots(self, sample_ids: list[int], kind: str | None = None) -> tuple[list[str], list[list]]:
        """로트 비교표: 로트마다 한 줄, 열 = 「종류 결과」. 측정이 여럿이면 숫자는 평균(옆 열에 최소~최대),
        글은 서로 다른 값을 이어 붙임(3개까지). 로트가 빈 시료는 뺀다."""
        heads, rows = self.compare(sample_ids, kind)
        lots: dict[str, dict] = {}
        cols: dict[tuple[str, str], bool] = {}  # (종류, 결과 이름) → 값이 여럿인 로트가 있나
        for r in rows:
            lot, k = r[3], r[5]
            if not lot:
                continue
            g = lots.setdefault(lot, {"samples": set(), "n": {}, "vals": {}})
            g["samples"].add(r[0])
            g["n"][k] = g["n"].get(k, 0) + 1
            for h, v in zip(heads[10:], r[10:]):  # 앞 10열은 시료·파일 정보
                if v is not None and v != "":
                    g["vals"].setdefault((k, h), []).append(v)
                    cols.setdefault((k, h), False)
        num = lambda vs: all(isinstance(v, (int, float)) for v in vs)  # noqa: E731
        for g in lots.values():
            for c, vs in g["vals"].items():
                cols[c] |= num(vs) and min(vs) != max(vs)
        n_cols = {k: sum(q == k for q, _ in cols) for k, _ in cols}
        kinds = sorted(n_cols, key=lambda k: (n_cols[k], k))  # 열이 많은 종류(SEM)를 뒤로
        order = sorted(cols, key=lambda c: kinds.index(c[0]))  # 종류끼리 모으고 그 안은 처음 나온 순서
        out_h = ["로트", "시료 수"] + [f"{k} 측정 수" for k in kinds]
        for k, h in order:
            out_h += [f"{k} {h}"] + ([f"{k} {h} 최소~최대"] if cols[k, h] else [])
        out = []
        for lot in sorted(lots, key=lambda q: (-len(lots[q]["n"]), q)):  # 여러 종류가 묶인 로트 먼저
            g = lots[lot]
            row = [lot, len(g["samples"])] + [g["n"].get(k) for k in kinds]
            for c in order:
                vs = g["vals"].get(c)
                if vs and num(vs):
                    row.append(sum(vs) / len(vs) if len(vs) > 1 else vs[0])
                    rng = f"{min(vs):.5g}~{max(vs):.5g}" if min(vs) != max(vs) else None
                else:
                    u = list(dict.fromkeys(map(str, vs or [])))
                    row.append((", ".join(u[:3]) + (f" 외 {len(u) - 3}" if len(u) > 3 else "")) or None)
                    rng = None
                if cols[c]:
                    row.append(rng)
            out.append(row)
        return out_h, out

    def compare(self, sample_ids: list[int], kind: str | None = None) -> tuple[list[str], list[list]]:
        """결과 비교표: 측정 한 줄씩(시료 이름순). 앞 열은 시료 정보, 뒤 열은 결과 'key (단위)'(처음 나온 순서).

        같은 key라도 단위가 다르면 다른 열(원본 단위 그대로 — 변환하지 않음). 값은 DB 값 그대로(숫자는 숫자).
        """
        if not sample_ids:
            return [], []
        marks = ",".join("?" * len(sample_ids))
        meas = self.con.execute(
            "SELECT m.id, s.name, s.composition, s.process, s.lot,"
            " (SELECT GROUP_CONCAT(tag, ', ') FROM (SELECT tag FROM tags WHERE sample_id = s.id ORDER BY tag)),"
            " m.kind, m.file_name, json_extract(m.raw_meta_json, '$.source_path'), m.measured_at"
            " FROM measurements m JOIN samples s ON s.id = m.sample_id"
            f" WHERE s.id IN ({marks}) AND (? IS NULL OR m.kind = ?) ORDER BY s.name, m.created_at, m.id",
            (*sample_ids, kind, kind)).fetchall()
        fixed = ["시료", "조성", "공정", "로트", "태그", "종류", "원본 파일", "원본 경로", "측정일", "해석 버전"]
        cols: dict[str, int] = {}
        vals: dict[int, dict[str, object]] = {}
        ver: dict[int, str] = {}
        for mid, key, value, unit, av in self.con.execute(
                f"SELECT measurement_id, key, value, unit, analysis_version FROM results"
                f" WHERE measurement_id IN ({','.join('?' * len(meas))}) ORDER BY rowid", [m[0] for m in meas]):
            head = f"{key} ({unit})" if unit else key
            if head in fixed:  # 옛 XRD 저장분은 결과에 '원본 경로'가 있음 — 같은 이름 열을 두 번 만들지 않음
                continue
            cols.setdefault(head, len(cols))
            vals.setdefault(mid, {})[head] = value
            ver[mid] = av
        heads = [*fixed, *cols]
        rows = [[*m[1:], ver.get(m[0]), *(vals.get(m[0], {}).get(h) for h in cols)] for m in meas]
        return heads, rows

    def export(self, path: str | Path, kind: str = "SEM") -> int:
        """한 종류(SEM·XRD) 측정 전체를 비교표 열 그대로 CSV(UTF-8 BOM)로. AI 오피스 분석 대장이 '원본 경로'로 원본을 맞춘다. 돌려줌: 줄 수.
        조성은 회사 자료일 수 있어 열만 두고 비운다(이 파일은 밤마다 NAS 로 나가 AI 가 읽음)."""
        heads, rows = self.compare([x["id"] for x in self.samples("", kind)], kind)
        for r in rows:
            r[1] = None  # compare() 의 둘째 열 = 조성
        tmp = Path(path).with_name(Path(path).name + ".tmp")  # 읽는 쪽이 반쯤 쓴 파일을 보지 않게
        with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(heads)
            w.writerows(rows)
        tmp.replace(path)
        return len(rows)

    def backup(self, dest: str | Path) -> Path:
        """dest 안 DataLab_Backup 폴더에 날짜별 DB 사본 + originals(없는 것만, SHA 대조). 돌려줌: DB 사본 경로.

        DB는 로컬에서 SQLite 백업 API로 떠서 복사한다(WebDAV 위에서 SQLite를 직접 쓰지 않음).
        """
        out = Path(dest) / "DataLab_Backup"
        (out / "originals").mkdir(parents=True, exist_ok=True)
        for f in (self.root / "originals").iterdir():
            if f.suffix != ".part":
                _copy_verified(f, out / "originals" / f.name, f.stem)
        tmp = self.root / "backup.tmp.sqlite"
        self._snapshot(tmp)
        target = out / f"datalab_{platform.node()}_{datetime.now():%Y%m%d_%H%M%S}.sqlite"
        target.unlink(missing_ok=True)  # 같은 PC에서 같은 초에 또 떴으면 새 사본으로
        try:
            _copy_verified(tmp, target, sha256(tmp))
        finally:
            tmp.unlink()
        return target

    def merge(self, src: str | Path) -> dict[str, int]:
        """다른 PC의 DB(백업 사본)를 합친다. 원본은 src 옆 originals 폴더에서 가져온다.

        측정은 원본 SHA256 기준 — 이미 있으면 건너뜀(이 PC 값 유지). 시료는 이름 기준, 이 PC에서 빈 칸만 채우고
        태그는 합집합. 원본이 하나라도 없으면 DB는 그대로 두고 OSError.
        돌려줌: {'samples': 새 시료, 'measurements': 새 측정, 'skipped': 이미 있던 측정}.
        """
        src = Path(src)
        tmp = self.root / "merge.tmp.sqlite"  # 네트워크 드라이브의 SQLite를 직접 열지 않고 로컬 사본으로 읽음
        shutil.copyfile(src, tmp)
        try:
            o = sqlite3.connect(tmp)
            try:
                samples = o.execute("SELECT id, name, composition, process, lot, memo, created_at FROM samples").fetchall()
                tags = o.execute("SELECT sample_id, tag FROM tags").fetchall()
                meas = o.execute("SELECT id, sample_id, kind, file_sha256, file_name, measured_at, instrument,"
                                 " raw_meta_json, created_at FROM measurements").fetchall()
                results = o.execute("SELECT measurement_id, key, value, unit, analysis_version FROM results").fetchall()
                links = (o.execute("SELECT sample_id, psa_key, record_json FROM psa_links").fetchall()  # v0.7 백업엔 없음
                         if o.execute("SELECT 1 FROM sqlite_master WHERE name = 'psa_links'").fetchone() else [])
            finally:
                o.close()
        finally:
            tmp.unlink()
        have = {r[0] for r in self.con.execute("SELECT file_sha256 FROM measurements")}
        new = [m for m in meas if m[3] not in have]
        for m in new:  # 원본부터 — 없으면 DB를 건드리기 전에 멈춤
            there, here = self._original(src.parent, m[3], m[4]), self._original(self.root, m[3], m[4])
            if not there.exists() and not here.exists():
                raise OSError(f"백업에 원본 사본이 없습니다: {m[4]} ({here.name})")
            _copy_verified(there, here, m[3].split("#")[0])
        name_of = {sid: n for sid, n, *_ in samples}
        n_before = self.counts()[0]
        with self.con:
            for _, name, *fields, created in samples:
                self.con.execute("INSERT OR IGNORE INTO samples (name, created_at) VALUES (?, ?)", (name, created))
                for f, v in zip(self.SAMPLE_FIELDS, fields):  # 열 이름은 허용 목록에서만
                    self.con.execute(f"UPDATE samples SET {f} = COALESCE({f}, ?) WHERE name = ?", (v, name))
            self.con.executemany("INSERT OR IGNORE INTO tags (sample_id, tag) SELECT id, ? FROM samples WHERE name = ?",
                                 [(t, name_of[sid]) for sid, t in tags])
            self.con.executemany("INSERT OR IGNORE INTO psa_links SELECT id, ?, ? FROM samples WHERE name = ?",
                                 [(k, r, name_of[sid]) for sid, k, r in links])
            res_of: dict[int, list] = {}
            for mid, *r in results:
                res_of.setdefault(mid, []).append(r)
            for oid, osid, *rest in new:
                sid = self.con.execute("SELECT id FROM samples WHERE name = ?", (name_of[osid],)).fetchone()[0]
                mid = self.con.execute(
                    "INSERT INTO measurements (sample_id, kind, file_sha256, file_name, measured_at, instrument,"
                    " raw_meta_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (sid, *rest)).lastrowid
                self.con.executemany("INSERT INTO results (measurement_id, key, value, unit, analysis_version)"
                                     " VALUES (?, ?, ?, ?, ?)", [(mid, *r) for r in res_of.get(oid, [])])
        return {"samples": self.counts()[0] - n_before, "measurements": len(new), "skipped": len(meas) - len(new)}


def write_xlsx(path: str | Path, heads: list[str], rows: list[list]):
    """비교표를 Excel로 저장한다. 첫 줄 고정·자동 필터."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "결과 비교"
    ws.append(heads)
    for r in rows:
        ws.append(r)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "B2"
    if rows:
        ws.auto_filter.ref = ws.dimensions
    for i, h in enumerate(heads, 1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if r[i - 1] is not None])
        ws.column_dimensions[ws.cell(1, i).column_letter].width = min(width + 2, 50)
    wb.save(path)
