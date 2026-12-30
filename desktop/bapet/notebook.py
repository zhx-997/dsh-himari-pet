from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from threading import Lock
from uuid import uuid4

from .config import Settings, data_dir, resource_path
from .himari_memory import PRIVATE, keywords


KINDS = ("偏好", "经历", "约定", "项目")
STATES = ("进行中", "等待中", "暂停", "已完成", "已取消")
INACTIVE = STATES[2:]
_inference = Lock()


@dataclass(frozen=True)
class Note:
    kind: str
    title: str
    body: str
    state: str = "进行中"
    due: int = 0
    expires: int = 0
    origin: str = "手动"
    uid: str = ""
    updated: int = 0
    watch: str = ""
    stamp: int = 0
    notified: bool = False

    def active(self, now: float) -> bool:
        return self.state not in INACTIVE and (not self.expires or self.expires > now)

    def context(self) -> dict:
        row = dict(类型=self.kind, 标题=self.title, 记录=self.body, 状态=self.state,
                   来源=self.origin, 更新时间=datetime.fromtimestamp(self.updated/1e9).isoformat(timespec="minutes"))
        if self.due:
            row["约定时间"] = datetime.fromtimestamp(self.due).isoformat(timespec="minutes")
        return row


@contextmanager
def connect():
    folder = data_dir() / "桃信"
    folder.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(folder / "notebook.sqlite", timeout=5)
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS notes(uid TEXT PRIMARY KEY, updated INTEGER NOT NULL,
                item TEXT, vector BLOB);
            CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(words);
            CREATE TABLE IF NOT EXISTS requests(started INTEGER, day TEXT, category TEXT,
                elapsed REAL, result TEXT);
            CREATE INDEX IF NOT EXISTS daily ON requests(day,category);
            CREATE TABLE IF NOT EXISTS drafts(model TEXT PRIMARY KEY, text TEXT, request TEXT, quote TEXT);
            CREATE TABLE IF NOT EXISTS preferences(id INTEGER PRIMARY KEY CHECK(id=1), modified INTEGER);
        """)
        with db:
            yield db
    finally:
        db.close()


def entries(db) -> list[Note]:
    return [Note(**json.loads(item)) for item, in db.execute(
        "SELECT item FROM notes WHERE item IS NOT NULL ORDER BY updated DESC")]


def notes() -> list[Note]:
    with connect() as db:
        return entries(db)


def _put(db, note: Note) -> Note:
    if (not isinstance(note.title, str) or not isinstance(note.body, str)
            or type(note.notified) is not bool or not 0 < note.updated < 2**63):
        raise ValueError("记忆内容或日期无效")
    if note.kind not in KINDS or note.state not in STATES or not note.title.strip() or not note.body.strip():
        raise ValueError("请填写类型、标题和内容")
    if len(note.title) > 80 or len(note.body) > 1200 or PRIVATE.search(note.title + "\n" + note.body):
        raise ValueError("标题限 80 字，内容限 1200 字。请移除路径、账号、链接和敏感信息。")
    if note.origin not in ("手动", "千问", "Codex") or not re.fullmatch("[a-f0-9]{32}", note.uid):
        raise ValueError("记忆的来源或编号无效")
    if any(type(v) is not int or not 0 <= v < 253402300799 for v in (note.due, note.expires)):
        raise ValueError("记忆时间无效")
    if note.due and note.expires and note.expires <= note.due:
        raise ValueError("失效时间应晚于提醒时间")
    if note.kind == "项目" and any(x.kind == "项目" and x.uid != note.uid and
                                   x.title.casefold() == note.title.casefold() for x in entries(db)):
        raise ValueError("已经有同名项目，请更新已有记录")
    row = db.execute("""INSERT INTO notes(uid,updated,item) VALUES(?,?,?)
        ON CONFLICT(uid) DO UPDATE SET updated=excluded.updated,item=excluded.item,vector=NULL
        RETURNING rowid""", (note.uid, note.updated, json.dumps(asdict(note), ensure_ascii=False))).fetchone()[0]
    db.execute("DELETE FROM terms WHERE rowid=?", (row,))
    db.execute("INSERT INTO terms(rowid,words) VALUES(?,?)",
               (row, " ".join(sorted(keywords(note.title + " " + note.body)))))
    return note


def save(note: Note) -> Note:
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if note.uid:
            old = db.execute("SELECT updated FROM notes WHERE uid=? AND item IS NOT NULL", (note.uid,)).fetchone()
            if old != (note.updated,):
                raise ValueError("记录已经变化，请重新打开")
        return _put(db, replace(note, title=note.title.strip(), body=note.body.strip(),
                                uid=note.uid or uuid4().hex, updated=time.time_ns()))


def _remove(db, uid, stamp):
    db.execute("DELETE FROM terms WHERE rowid IN (SELECT rowid FROM notes WHERE uid=?)", (uid,))
    db.execute("""INSERT INTO notes(uid,updated) VALUES(?,?) ON CONFLICT(uid)
                  DO UPDATE SET updated=excluded.updated,item=NULL,vector=NULL""", (uid, stamp))


def remove(uid):
    with connect() as db:
        _remove(db, uid, time.time_ns())


def command(text: str, model: str) -> str:
    """明确的本地指令由桌宠处理，不把管理指令交给模型。"""
    origin = "Codex" if model == "codex" else "千问"
    match = re.fullmatch(r"(?:请|帮我)?记住[：:，, ]*(偏好|经历|约定)?[：:，, ]*(.+)", text)
    if match and not text.endswith(("?", "？")):
        kind, value = match.groups()
        kind = kind or "偏好"
        title, sep, content = value.partition("＝" if "＝" in value else "=")
        title = title.strip() if sep else value[:30]
        existing = next((n for n in notes() if n.kind == kind and n.title == title), None)
        save(replace(existing or Note(kind, title, value), body=content if sep else value, origin=origin))
        return f"已保存{kind} · {title}"
    match = re.fullmatch(r"(?:项目|更新项目)[：: ]+([^：:]{1,80})[：:](.+)", text)
    if match:
        name, report = (s.strip() for s in match.groups())
        existing = next((n for n in notes() if n.kind == "项目" and n.title == name), None)
        state = next((s for s in STATES if report == s or report.startswith((s + " ", s + "，"))), "进行中")
        base = existing or Note("项目", name, report)
        body = base.body if report == state else report
        save(replace(base, body=body, state=state, origin=origin))
        return f"已更新项目 · {name} · {state}"
    return ""


def model_dir() -> Path:
    if getattr(sys, "frozen", False):
        return resource_path("bge")
    return Path(__file__).resolve().parents[2] / "work/himari-next/bge"


@lru_cache(maxsize=1)
def _encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    folder = model_dir()
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    return tokenizer, ort.InferenceSession(str(folder / "model.onnx"), opts, providers=["CPUExecutionProvider"])


def encode(texts):
    import numpy as np

    with _inference:
        tokenizer, engine = _encoder()
        items = tokenizer.encode_batch(texts)
        inputs = {name: np.asarray([getattr(t, attr) for t in items], dtype=np.int64)
                  for name, attr in (("input_ids", "ids"), ("attention_mask", "attention_mask"),
                                     ("token_type_ids", "type_ids"))}
        vectors = engine.run(["last_hidden_state"], inputs)[0][:, 0, :]
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def allowed(title: str, settings: Settings):
    return not settings.allow_projects or any(key.casefold() in title.casefold() for key in settings.allow_projects)


def recall(query: str, settings: Settings) -> list[dict]:
    if not settings.share_notes:
        return []
    with connect() as db:
        active = [n for n in entries(db) if n.active(time.time()) and
                  (n.kind != "项目" or allowed(n.title, settings))]
        prefs = [n for n in active if n.kind == "偏好"]
        terms = sorted(keywords(query))[:48]
        if not active or not terms:
            return [n.context() for n in prefs[:3]]
        import numpy as np

        lexical = {uid for uid, in db.execute("""SELECT uid FROM terms JOIN notes ON notes.rowid=terms.rowid
            WHERE terms MATCH ? ORDER BY rank LIMIT 30""", (" OR ".join(f'"{k}"' for k in terms),))}
        vectors = dict(db.execute("SELECT uid,vector FROM notes WHERE vector IS NOT NULL"))
        missing = [n for n in active if n.uid not in vectors]
        for start in range(0, len(missing), 8):
            batch = missing[start:start+8]
            for note, vec in zip(batch, encode([n.title + " " + n.body for n in batch]), strict=True):
                vectors[note.uid] = vec.tobytes()
                db.execute("UPDATE notes SET vector=? WHERE uid=? AND updated=?",
                           (vectors[note.uid], note.uid, note.updated))
            db.commit()
        q = encode(["为这个句子生成表示以用于检索相关文章：" + query])[0]
        scores = {n.uid: float(np.frombuffer(vectors[n.uid], dtype=np.float32) @ q) for n in active}
        best = sorted(scores.values(), reverse=True)
        # 较弱的纯语义匹配只保留有明显领先优势的第一项。
        distinct = len(best) >= 2 and best[0] >= .49 and best[0] - best[1] >= .12
        ranked = []
        for n in active:
            sim = scores[n.uid]
            if n.uid in lexical or sim >= .64 or (distinct and sim == best[0]):
                ranked.append((sim + .22 * (n.uid in lexical), n))
        winners = [n for _, n in sorted(ranked, key=lambda r: -r[0])[:4]]
        result = []
        for n in dict.fromkeys([*winners, *prefs[:3]]):
            if sum(len(r["记录"]) for r in result) + len(n.body) <= 2400:
                result.append(n.context())
        return result


def projects(settings: Settings, priority=""):
    if not settings.share_notes:
        return [], set()
    active, closed = [], set()
    for n in notes():
        if n.kind != "项目":
            continue
        if not n.active(time.time()) or not allowed(n.title, settings):
            closed.add(n.title.casefold())
        else:
            record = dict(source="桃信", title=n.title, messages=[n.body], **n.context())
            if n.uid == priority:
                record["文件事件"] = "结果文件刚有修改，尚未核实结果。不得推断任务已经完成。"
                active.insert(0, record)
            else:
                active.append(record)
    return active, closed


def next_alert(now: int) -> tuple[Note, str, int] | None:
    for n in sorted(notes(), key=lambda n: n.due or float("inf")):
        if not n.active(now):
            continue
        if n.due and n.due <= now and not n.notified:
            return n, f"提醒 · {n.title}\n{n.body[:65]}", n.stamp
        if n.kind == "项目" and n.watch and Path(n.watch).is_file():
            stamp = Path(n.watch).stat().st_mtime_ns
            if stamp != n.stamp:
                return n, f"项目 · {n.title} 的结果文件已更新。", stamp
    return None


def delivered(note, stamp):
    due = stamp == note.stamp
    save(replace(note, notified=note.notified or due, stamp=stamp,
                 state="进行中" if not due and note.state == "等待中" else note.state))


def begin_request(category: str, limit: int | None):
    today = date.today().isoformat()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if limit is not None and db.execute(
                "SELECT count(*) FROM requests WHERE day=? AND category IN ('工作','生活与二次元')",
                (today,)).fetchone()[0] >= limit:
            return None
        return db.execute("INSERT INTO requests VALUES(?,?,?,NULL,NULL)",
                          (int(time.time()), today, category)).lastrowid


def finish_request(key, elapsed, result):
    with connect() as db:
        db.execute("UPDATE requests SET elapsed=?,result=? WHERE rowid=?", (elapsed, result, key))


def stats():
    with connect() as db:
        return db.execute("""SELECT category,count(*),count(result),sum(result='成功'),avg(elapsed)
            FROM requests WHERE day=? GROUP BY category""", (date.today().isoformat(),)).fetchall()


def draft(model, value=None):
    with connect() as db:
        if value is not None:
            if value[0]:
                db.execute("INSERT OR REPLACE INTO drafts VALUES(?,?,?,?)", (model, *value))
            else:
                db.execute("DELETE FROM drafts WHERE model=?", (model,))
        return db.execute("SELECT text,request,quote FROM drafts WHERE model=?", (model,)).fetchone()


PORTABLE = ("reactions", "leisure_seconds", "work_seconds", "daily_limit", "studio_on_start")


def sync(folder: Path, settings: Settings):
    """按条目更新时间合并。监测文件、历史授权和模型凭据始终只属于本机。"""
    path = folder / "Himari-notes.json"
    before = path.read_bytes() if path.is_file() else None
    doc = json.loads(before) if before is not None else {"version": 1, "notes": [], "settings": {}}
    if doc["version"] != 1 or not isinstance(doc["notes"], list):
        raise ValueError("无法识别此记忆文件")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        local = {n.uid: n for n in entries(db)}
        for uid, stamp, data in doc["notes"]:
            if not re.fullmatch("[a-f0-9]{32}", uid) or type(stamp) is not int or stamp <= 0:
                raise ValueError("条目标识或日期无效")
            row = db.execute("SELECT updated FROM notes WHERE uid=?", (uid,)).fetchone()
            if row and row[0] >= stamp:
                continue
            if data is None:
                _remove(db, uid, stamp)
            else:
                old = local.get(uid)
                attrs = {key: data[key] for key in ("kind", "title", "body", "state", "origin",
                                                      "due", "expires", "notified")}
                _put(db, Note(**attrs, uid=uid, updated=stamp, watch=old.watch if old else "",
                              stamp=old.stamp if old else 0))
        current = db.execute("SELECT modified FROM preferences").fetchone()
        local_time = current[0] if current else 0
        remote_time = doc.get("modified", 0)
        if type(remote_time) is not int or not 0 <= remote_time < 2**63:
            raise ValueError("设置时间无效")
        new = replace(settings)
        if remote_time > local_time:
            for key in PORTABLE:
                setattr(new, key, doc["settings"][key])
            new.sanitize()
        changed = max(remote_time, local_time) or time.time_ns()
        db.execute("INSERT OR REPLACE INTO preferences VALUES(1,?)", (changed,))
        items = []
        for uid, stamp, raw in db.execute("SELECT uid,updated,item FROM notes ORDER BY uid"):
            item = json.loads(raw) if raw else None
            if item:
                for field in ("watch", "stamp", "uid", "updated"):
                    del item[field]
            items.append([uid, stamp, item])
        merged = dict(version=1, modified=changed, notes=items,
                      settings={k: getattr(new, k) for k in PORTABLE})
        if (path.read_bytes() if path.is_file() else None) != before:
            raise ValueError("同步文件已被另一端修改，请重新同步")
        tmp = path.with_suffix(f".{uuid4().hex}.part")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(path)
        for key in PORTABLE:
            setattr(settings, key, getattr(new, key))


def mark_settings():
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO preferences VALUES(1,?)", (time.time_ns(),))
