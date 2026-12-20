"""감사 로그: 모든 판단과 조치를 SQLite에, 숫자 흐름까지 실행 기록 파일(JSONL)에 남긴다.

실행 기록 파일은 발표 화면에서 그대로 재생하는 데 쓴다 (요약본 5-1).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time


class Audit:
    """감사 로그. 지우거나 고치는 함수는 없다 (추가만)."""

    def __init__(self, db_path: str, record_path: str, run_info: dict):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT, t REAL, wall TEXT, incident INTEGER, kind TEXT, actor TEXT, data TEXT)""")
        self.db.commit()
        self.run_id = run_info["run_id"]
        self.rec = open(record_path, "a", encoding="utf-8")
        self._write({"type": "run", **run_info})
        self.events = []      # 화면용 최근 사건

    def _write(self, obj: dict) -> None:
        self.rec.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.rec.flush()

    def event(self, t: float, incident, kind: str, actor: str, data: dict) -> dict:
        """판단·조치 한 건: 언제(t, wall), 어느 사건, 무엇(kind), 누가(actor), 내용(data). SQLite와 JSONL 둘 다."""
        wall = time.strftime("%Y-%m-%d %H:%M:%S")
        row = {"type": "event", "t": round(t, 1), "wall": wall, "incident": incident,
               "kind": kind, "actor": actor, "data": data}
        with self.lock:
            self.db.execute("INSERT INTO events (run_id, t, wall, incident, kind, actor, data) VALUES (?,?,?,?,?,?,?)",
                            (self.run_id, t, wall, incident, kind, actor, json.dumps(data, ensure_ascii=False)))
            self.db.commit()
            self._write(row)
            self.events.append(row)
            self.events = self.events[-200:]
        return row

    def tick(self, row: dict) -> None:
        """2초마다의 숫자 한 줄 (실행 기록 파일에만. 발표 화면이 그래프로 다시 그림)."""
        with self.lock:
            self._write({"type": "tick", **row})

    def close(self) -> None:
        with self.lock:
            self.rec.close()
            self.db.close()
