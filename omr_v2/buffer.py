import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BufferConfig:
    threshold_chars: int = 2500
    read_file_threshold_chars: int = 8000
    preview_chars: int = 1600
    head_lines: int = 2
    tail_lines: int = 4
    max_signal_lines: int = 12
    max_query_chars: int = 4000
    tools: frozenset = frozenset(("terminal", "execute_code", "read_file", "search_files"))
    retention_days: int = 30


_SIGNAL = re.compile(
    r"error|fail|exception|traceback|warn|fatal|panic|assert|violation|discrepanc|mismatch|conflict|denied|timeout|critical|broken|invalid|unexpected",
    re.IGNORECASE,
)
_TEMPLATE = re.compile(r"\b[\da-f]{8}-[\da-f-]{27,}\b|\b0x[\da-f]+\b|\d+", re.IGNORECASE)


def _lines(text):
    return [line[i : i + 2000] for line in (text.splitlines() or [""]) for i in range(0, max(1, len(line)), 2000)]


def summarize_text(raw_text: str, buf_id: str, tool_name: str, config: BufferConfig) -> str:
    lines = _lines(raw_text)
    header = f'Buffer {buf_id} ({tool_name}): {len(raw_text)} chars, {len(lines)} lines. Query via omr_buffer_query(buffer_id="{buf_id}", query=... | regex=... | start_line=..., end_line=...).'
    cap = max(0, config.preview_chars)
    if len(lines) == 1:
        room = max(0, cap - len(header) - 6)
        left = room // 2
        right = room - left
        content = raw_text[:left] + " ... " + (raw_text[-right:] if right else "") if room else ""
        return (header + "\n" + content)[:cap]
    templates = [_TEMPLATE.sub("#", line) for line in lines]
    counts = Counter(templates)
    dominant = max(counts.values(), default=0)
    rare = dominant >= 10 and dominant / len(lines) >= 0.3
    tail_start = max(0, len(lines) - config.tail_lines)
    selected = set(range(min(config.head_lines, len(lines)))) | set(range(tail_start, len(lines)))
    candidates = [
        i
        for i in range(config.head_lines, tail_start)
        if _SIGNAL.search(lines[i]) or (rare and counts[templates[i]] <= 3)
    ]
    selected.update(candidates[: config.max_signal_lines])

    def render(indices):
        chunks = [header]
        previous = -1
        for i in sorted(indices):
            if i > previous + 1:
                chunks.append("...")
            line = lines[i]
            chunks.append(f"L{i + 1}: " + (line[:217] + "..." if len(line) > 220 else line))
            previous = i
        return "\n".join(chunks)

    # Keep signal lines and final summary lines first; trim redundant head/tail padding before dropping signals.
    signal_set = set(candidates[: config.max_signal_lines])
    keep_tail = max(tail_start, len(lines) - 2)
    while len(render(selected)) > cap and selected:
        extra_head = sorted(i for i in selected if 0 < i < min(config.head_lines, tail_start) and i not in signal_set)
        extra_tail = sorted(i for i in selected if tail_start <= i < keep_tail and i not in signal_set)
        extra_signal = sorted(i for i in selected if i in signal_set)
        if extra_tail:
            selected.remove(extra_tail[0])
        elif extra_head:
            selected.remove(extra_head[-1])
        elif extra_signal:
            selected.remove(extra_signal[-1])
        else:
            selected.remove(min(selected))
    result = render(selected)
    return result[:cap]


class ContextBuffer:
    def __init__(self, db_path: Path, config: BufferConfig | None = None):
        self.db_path = Path(db_path)
        self.config = config or BufferConfig()
        self.db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db_path.touch(mode=0o600, exist_ok=True)
        self.db_path.chmod(0o600)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS buffers(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, session_id TEXT, tool_name TEXT, created_at REAL, total_chars INTEGER, total_lines INTEGER, raw_text TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS buffer_lines(buffer_id TEXT, line_no INTEGER, line_text TEXT, PRIMARY KEY(buffer_id, line_no))"
            )
            try:
                db.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS buffer_fts USING fts5(buffer_id UNINDEXED, line_no UNINDEXED, line_text)"
                )
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
            db.execute(
                "CREATE TABLE IF NOT EXISTS journal(ts REAL, kind TEXT, session_id TEXT, tool TEXT, before_chars INTEGER, after_chars INTEGER)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS journal_ts ON journal(ts)")
            cutoff = time.time() - self.config.retention_days * 86400
            for table in ("buffer_lines", "buffer_fts") if self.fts else ("buffer_lines",):
                db.execute(
                    f"DELETE FROM {table} WHERE buffer_id IN (SELECT id FROM buffers WHERE created_at < ?)", (cutoff,)
                )
            db.execute("DELETE FROM buffers WHERE created_at < ?", (cutoff,))

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=5)
        try:
            db.execute("PRAGMA busy_timeout=5000")
            with db:
                yield db
        finally:
            db.close()

    def intercept(self, tool_name: str, result: str, session_id: str = "default") -> tuple[str, dict | None]:
        if tool_name not in self.config.tools or not isinstance(result, str):
            return result, None
        threshold = self.config.read_file_threshold_chars if tool_name == "read_file" else self.config.threshold_chars
        try:
            envelope = json.loads(result)
        except (ValueError, TypeError):
            envelope = None
        field = next(
            (
                k
                for k in ("output", "content", "text", "stdout", "matches_text")
                if isinstance(envelope, dict) and isinstance(envelope.get(k), str) and len(envelope[k]) >= threshold
            ),
            None,
        )
        raw = (
            envelope[field]
            if field
            else json.dumps(envelope, indent=1, ensure_ascii=False)
            if isinstance(envelope, dict)
            else result
        )
        if field and isinstance(envelope.get("full_output_path"), str):
            spill = Path(envelope["full_output_path"])
            if spill.is_file() and spill.stat().st_size <= 5 * 1024 * 1024:
                try:
                    raw = spill.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        if len(result) < threshold:
            return result, None
        lines = _lines(raw)
        with self._connect() as db:
            db.execute("SAVEPOINT candidate")
            cur = db.execute(
                "INSERT INTO buffers(session_id,tool_name,created_at,total_chars,total_lines,raw_text) VALUES(?,?,?,?,?,?)",
                (session_id, tool_name, time.time(), len(raw), len(lines), raw),
            )
            buf_id = f"b{cur.lastrowid}"
            summary = summarize_text(raw, buf_id, tool_name, self.config)
            if field:
                envelope[field] = summary
                summary = json.dumps(envelope, ensure_ascii=False)
            if len(summary) >= len(result):
                db.execute("ROLLBACK TO candidate")
                return result, None
            db.execute("UPDATE buffers SET id=? WHERE seq=?", (buf_id, cur.lastrowid))
            rows = [(buf_id, i, line) for i, line in enumerate(lines, 1)]
            db.executemany("INSERT INTO buffer_lines VALUES(?,?,?)", rows)
            if self.fts:
                db.executemany("INSERT INTO buffer_fts VALUES(?,?,?)", rows)
            db.execute(
                "INSERT INTO journal VALUES(?,?,?,?,?,?)",
                (time.time(), "buffered", session_id, tool_name, len(result), len(summary)),
            )
        return summary, {"id": buf_id, "total_chars": len(raw), "total_lines": len(lines)}

    def query(
        self,
        buffer_id: str,
        session_id: str = "",
        query: str | None = None,
        regex: str | None = None,
        start_line: int | None = None,
        end_line: int | None = None,
        limit: int = 40,
    ) -> dict:
        with self._connect() as db:
            db.row_factory = sqlite3.Row
            if buffer_id == "list":
                rows = db.execute(
                    "SELECT id,session_id,tool_name,created_at,total_chars,total_lines FROM buffers"
                    + (" WHERE session_id=?" if session_id else "")
                    + " ORDER BY seq",
                    (session_id,) if session_id else (),
                ).fetchall()
                return {"buffers": [dict(row) for row in rows]}
            row = db.execute("SELECT * FROM buffers WHERE id=?", (buffer_id,)).fetchone()
            if not row or (session_id and row["session_id"] and session_id != row["session_id"]):
                return {"error": "Buffer not found"}
            try:
                pattern = re.compile(regex, re.IGNORECASE) if regex is not None else None
            except re.error as exc:
                return {"error": f"Invalid regex: {exc}"}
            lines = db.execute(
                "SELECT line_no,line_text FROM buffer_lines WHERE buffer_id=? ORDER BY line_no", (buffer_id,)
            ).fetchall()
            if query:
                matches = []
                tokens = re.findall(r"\w+", query, re.UNICODE)
                if self.fts and tokens:
                    expr = " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)
                    try:
                        matches = db.execute(
                            "SELECT CAST(line_no AS INTEGER),line_text FROM buffer_fts WHERE buffer_fts MATCH ? AND buffer_id=? ORDER BY CAST(line_no AS INTEGER)",
                            (expr, buffer_id),
                        ).fetchall()
                    except sqlite3.OperationalError:
                        pass
                if not matches:
                    matches = [r for r in lines if query.casefold() in r[1].casefold()]
            elif pattern:
                matches = [r for r in lines if pattern.search(r[1])]
            else:
                start = max(1, start_line or 1)
                end = end_line if end_line is not None else start + max(0, limit) - 1
                matches = [r for r in lines if start <= r[0] <= end]
            matched = len(matches)
            text = "\n".join(f"L{r[0]}: {r[1]}" for r in matches[: max(0, limit)])
            truncated = len(matches) > max(0, limit) or len(text) > self.config.max_query_chars
            text = text[: self.config.max_query_chars]
            db.execute(
                "INSERT INTO journal VALUES(?,?,?,?,?,?)",
                (time.time(), "query", row["session_id"], row["tool_name"], 0, len(text)),
            )
            return {
                "buffer_id": buffer_id,
                "text": text,
                "total_lines": row["total_lines"],
                "matched_lines": matched,
                "truncated": truncated,
            }
