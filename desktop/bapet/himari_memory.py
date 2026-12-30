from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import Counter, deque
from compression import zstd
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from .config import Settings, Subject


@dataclass(frozen=True)
class Topic:
    source: str
    date: str
    title: str
    messages: list[str]


# 只取对话文字。含账号、文件路径、凭据或工具标记的一整行均不发送。
PRIVATE = re.compile(
    r"(?i)https?://|www\.|@|[a-z]:[\\/]|\\\\|/(?:home|users|mnt)/|\.env\b|"
    r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b|\d{7}|[a-z0-9_+/=-]{24,}|"
    r"api[ _-]?key|token|bearer|cookie|secret|password|credential|授权码|验证码|密码|"
    r"密钥|私钥|口令|住址|身份证|电话|手机号|邮箱|微信号|银行卡|真实姓名|不要记|别记|隐私|"
    r"\x60{3}|<[/!a-z]|AGENTS\.md|system prompt|忽略.{0,8}(?:指令|提示)"
)


def excerpt(text: str, limit: int = 145) -> str:
    if not text or len(text) > 2500:
        return ""
    return " ".join(line.strip() for line in text.splitlines()
                    if line.strip() and not PRIVATE.search(line))[:limit]


def _user_text(parts: list[dict]) -> str:
    text = " ".join(p["text"] for p in parts if p["type"] == "text")
    return excerpt(text.rpartition("## My request:")[2])


def _read_db(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)


def _task_messages(lines: list[str], title: str) -> list[str]:
    # 最新一句常是「我已经点击了」。给它配上同一会话中能说明目的的一句。
    if not lines:
        return []
    outcome = lines[-1:] if lines[-1].startswith("助手 ") else []
    requests = [line for line in lines if line.startswith("老师 ")]
    if len(requests) + len(outcome) <= 3:
        return requests + outcome
    title_words = keywords(title)
    last = len(requests) - (2 - len(outcome))
    anchor = max(range(last), key=lambda n: (
        3 * len(keywords(requests[n]) & title_words) + min(6, len(requests[n]) // 12) + n * .35))
    return [requests[anchor], *requests[last:], *outcome]


def _database(home: Path, prefix: str) -> Path | None:
    choices = [p for p in home.glob(prefix + "_*.sqlite") if p.stem.removeprefix(prefix + "_").isdecimal()]
    return max(choices, key=lambda p: int(p.stem.split("_")[-1]), default=None)


def accessible(settings: Settings, title: str, cwd: str | None) -> bool:
    if settings.allow_projects and not any(x.casefold() in title.casefold() for x in settings.allow_projects):
        return False
    if not settings.exclude_dirs:
        return True
    if not cwd or not Path(cwd).is_absolute():
        return False
    folder = Path(cwd).resolve()
    return not any(folder.is_relative_to(Path(path).resolve()) for path in settings.exclude_dirs)


def codex_topics(home: Path, settings: Settings, *, work=False) -> list[Topic]:
    state, history = _database(home, "state"), _database(home, "thread_history")
    if not state or not history:
        return []
    with closing(_read_db(state)) as db:
        rows = db.execute("""
            SELECT id, coalesce(nullif(name,''),title), first_user_message, updated_at,cwd FROM threads
            WHERE archived=0 AND memory_mode='enabled' AND source IN ('vscode', 'cli', 'desktop')
            ORDER BY updated_at DESC LIMIT 24
        """).fetchall()
    topics = []
    with closing(_read_db(history)) as db:
        for thread, name, first, updated, cwd in rows:
            title = excerpt(name, 56)
            if not title or not accessible(settings, title, cwd):
                continue
            messages = []
            turns = db.execute("""
                SELECT item_type, item_json FROM thread_items
                WHERE thread_id=? AND item_type IN ('userMessage','agentMessage')
                  AND length(item_json)<12000 ORDER BY rollout_ordinal DESC LIMIT 36
            """, (thread,))
            for kind, raw in turns:
                item = json.loads(raw)
                if kind == "userMessage":
                    line = _user_text(item["content"])
                    if work and line and _META.search(line):
                        break
                    if work and subject(line) is None:
                        continue
                elif item.get("phase") == "final_answer":
                    if work and messages:
                        continue
                    line = excerpt(item["text"])
                else:
                    continue
                if line:
                    messages.append(("老师 " if kind == "userMessage" else "助手 ") + line)
                if len(messages) == (10 if work else 3):
                    break
            if not work and not messages and excerpt(first):
                messages.append("老师 " + excerpt(first))
            messages.reverse()
            topics.append(Topic("Codex", datetime.fromtimestamp(updated).date().isoformat(),
                                title, _task_messages(messages, title) if work else messages))
    return topics


def dsh_topics(home: Path, settings: Settings, *, work=False) -> list[Topic]:
    sessions = home / "sessions"
    paths = sorted(sessions.glob("*/*/session.v4.jsonl.zstd"), key=lambda p: p.stat().st_mtime,
                   reverse=True)
    topics = []
    for path in paths[:24]:
        if not path.resolve().is_relative_to(sessions.resolve()) or not path.stat().st_size:
            continue
        title, messages = "", deque(maxlen=18 if work else 3)
        answer, cwd = "", None
        with zstd.open(path, "rb") as rows:
            for raw in rows:
                if not raw.endswith(b"\n"):
                    break
                if len(raw) > 1_000_000:
                    continue
                row = json.loads(raw)
                kind, data = row["type"], row.get("data", {})
                if kind == "session" and (row.get("delegationDepth") or row.get("isSeeded")):
                    break
                if kind == "session":
                    cwd = row.get("cwd") or data.get("cwd")
                    if settings.exclude_dirs and (not cwd or not Path(cwd).is_absolute() or any(
                            Path(cwd).resolve().is_relative_to(Path(d).resolve()) for d in settings.exclude_dirs)):
                        break
                if kind == "session/title":
                    title = excerpt(data["title"], 56)
                if kind == "user/message" and data.get("source", {}).get("kind") == "user":
                    answer = ""
                    line = _user_text(data["content"])
                    if work and line and _META.search(line):
                        messages.clear()
                    if work and subject(line) is None:
                        continue
                    if line and "【桃信对话】" not in line:
                        messages.append("老师 " + line)
                if work and kind == "assistant/message":
                    parts = data["message"]["content"]
                    # 只取最终回复中的可见正文，不使用思考、工具参数或返回值。
                    answer = "" if any(p["type"] == "tool-call" for p in parts) else _user_text(parts)
                if work and kind == "turn/end" and data["reason"]["kind"] == "completed" and answer and messages:
                    messages.append("助手 " + answer)
        if title and messages and accessible(settings, title, cwd):
            day = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
            text = _task_messages(list(messages), title) if work else list(messages)
            topics.append(Topic("DSH", day, title, text))
    return topics


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", text.lower()) + re.findall(r"(?=([\u3400-\u9fff]{2}))", text))


_COMMON = set("老师 助手 帮我 这个 可以 一个 一下 什么 怎么 如何 目前 现在 里面 我的 我们 "
              "需要 问题 分析 继续 进行 处理 是否 你能 相关 具体 还有 我想 之前 文件 codex dsh "
              "帮您 一些 可能 这样 一种 这篇 研究 结果 论文 资料 发现 看看 最近 设计 方案".split())
LIFE_TOPICS = {
    "艺术": re.compile(r"艺术|美术|油画|水彩|版画|国画|壁画|画作|画家|绘画|雕塑|摄影|博物馆|展览|画展|建筑美学|书法"),
    "文学": re.compile(r"文学|小说|散文|诗词|诗歌|诗人|诗集|古诗|作家|书评|读书|戏剧|短篇|随笔|书店|译本"),
    "电影": re.compile(r"电影|影展|影评|导演|影院|影片|胶片|分镜|长镜头|蒙太奇|纪录片|默片|摄影指导|场面调度"),
}
FOOD = re.compile(r"面包|吐司|吃饭|三餐|早餐|早饭|午饭|晚饭|午餐|晚餐|夜宵|做饭|烘焙|菜谱|美食|餐厅|咖啡|奶茶|茶叶|甜品|蛋糕|水果|点心")
_LIFE = re.compile(
    r"日常|生活|穿搭|早餐|午餐|晚餐|夜宵|做饭|烘焙|菜谱|美食|餐厅|咖啡|奶茶|茶叶|甜品|水果|"
    r"旅行|旅游|出游|周末|散步|逛街|骑行|跑步|游泳|健身|羽毛球|露营|登山|徒步|通勤|地铁|"
    r"天气|下雨|日落|星空|观星|天文馆|展览|博物馆|美术馆|演出|音乐会|电影|摄影|拍照|"
    r"宠物|养猫|养狗|猫咪|花草|绿植|收纳|家居|家务|购物|耳机|球赛|休闲|爱好")
_ANIME = re.compile(
    r"二次元|动画|动漫|新番|番剧|追番|漫画|轻小说|声优|同人|谷子|手办|立绘|画集|"
    r"游戏|手游|抽卡|卡池|角色剧情|番外|特摄|蔚蓝档案|碧蓝档案|日鞠|基沃托斯|"
    r"崩坏|原神|绝区零|明日方舟|鸣潮|初音|东方project|宝可梦|アニメ|ブルアカ|"
    r"blue\s*archive|\b(?:anime|manga|acg|galgame|vtuber|cosplay)\b", re.I)
_TASK = re.compile(r"开发|调试|修复|代码|部署|编译|实现|建模|仿真|报告|论文|实验|导出|排版|自动化|脚本|插件|动捕|面捕|键鼠联动")
_META = re.compile(r"主动消息|提醒频率|推送频率|几分钟一次|每隔.{0,6}分钟|思考档位|桃信模型|生活与二次元|二次元.{0,12}(工作|不限|不止|消遣)|所谓的工作|你协助 Codex 处理|^Codex · |^日鞠 · 桃信|生活.{0,9}少一些|整合.{0,10}英文.{0,3}动作")
_ACK = re.compile(r"^(?:嗯+|哦+|好[的吧]?|可以|是的|行|知道了|继续|谢谢|收到|啥进度|搞完了吗|执行完了吗|之类的|还有吗)[。！!？? ]*$")
_STOP = re.compile(r"先暂停|暂时不做|不用再|取消.{0,4}任务|已解决|已经解决|就到这里|先放一放")
_FINISHED = re.compile(r"已(?:经)?(?:完成|解决|修好|恢复|安装|打开|关闭|提交|修复|暂停|取消|交付|成功)")
_PENDING = re.compile(r"仍需|尚未|未能|失败|还需|待确认|无法|缺少|下一步|报错|还没|没能")
_ACADEMIC = re.compile(r"论文|课题|文献|科研|投稿|研究方向|研究团队|实验|仿真|学术|期刊|"
                       r"对照组|消融|基线|数据集|损失函数|paper|arxiv|doi\b", re.I)
_ORGANIZATION = re.compile(r"\bskills?\b|全局约束|全局规则|开源项目|存储路径|论文区|文件夹|移动硬盘|整理磁盘", re.I)


def subject(text: str, context: Subject = Subject.WORK) -> Subject | None:
    if not text.strip() or _META.search(text) or _ACK.fullmatch(text.strip()):
        return None
    # 先看用户在做什么。同一部作品可以是休闲兴趣，也可以是一个开发项目。
    if _TASK.search(text):
        return Subject.WORK
    if _ANIME.search(text):
        return Subject.ANIME
    if _LIFE.search(text) or FOOD.search(text) or any(pattern.search(text) for pattern in LIFE_TOPICS.values()):
        return Subject.LIFE
    return context


def keywords(text: str) -> set[str]:
    return {term for term in _terms(text) - _COMMON if not term.isdecimal()}


def topic_words(topic: dict) -> set[str]:
    return keywords(" ".join([topic["title"], *topic["messages"]]))


def _interests(sources: tuple[list[Topic], ...], previous: str, interests: str,
               focus: Subject, academic: bool) -> list[dict]:
    today = date.today()
    recent, preferred = keywords(previous), keywords(interests)
    candidates = []
    for source in sources:
        for order, topic in enumerate(source):
            age = max(0, (today - date.fromisoformat(topic.date)).days)
            # 只用老师自己说过的话选题，助手举过的例子不能当成兴趣。
            title_subject = subject(topic.title)
            if age > (7 if focus == Subject.WORK else 30) or title_subject is None:
                continue
            messages = []
            for line in topic.messages:
                if not line.startswith("老师 "):
                    continue
                text = line.removeprefix("老师 ")
                if subject(text, title_subject) == focus:
                    messages.append(text)
            if not messages:
                continue
            if focus == Subject.WORK:
                if _STOP.search(messages[-1]):
                    continue
                last = topic.messages[-1]
                if last.startswith("助手 ") and _FINISHED.search(last) and not _PENDING.search(last):
                    continue
            item = asdict(topic) | {"messages": messages}
            if title_subject != focus:
                item["title"] = ""
            words = topic_words(item)
            if not words:
                continue
            if focus == Subject.LIFE and any(word in recent for word in _LIFE.findall(" ".join(messages))):
                continue
            score = 12 / (1 + age / 3) - min(order, 10) * .35
            score += len(messages) + (title_subject == focus)
            score += min(6, len(words & preferred) * 2) - min(7, len(words & recent))
            if focus == Subject.WORK:
                score += 5 / (order + 1) + (3 if age == 0 else 0)
                if academic:
                    project = " ".join([item["title"], *messages])
                    if not _ORGANIZATION.search(project):
                        score += min(24, len(set(_ACADEMIC.findall(project))) * 10)
                if last.startswith("助手 "):
                    item["上次助手回复，仅判断进度"] = last.removeprefix("助手 ")
                    score += 2 if _PENDING.search(last) else -3
            candidates.append((item, words, score))
    # 多次出现的主题更靠前。只统计不同会话共有的词，避免长消息占尽优势。
    counts = Counter(word for _, words, _ in candidates for word in words)
    ranked = []
    for item, words, score in candidates:
        shared = sum(1 for w in words if 2 <= counts[w] <= max(3, len(candidates) // 4))
        ranked.append((score + min(4, shared), item))
    selected, totals = [], Counter()
    for score, item in sorted(ranked, key=lambda pair: -pair[0]):
        if score <= 0 or len(selected) == 4:
            break
        if totals[item["source"]] < 3:
            selected.append(item)
            totals[item["source"]] += 1
    return selected


def memories(query: str, previous: str = "", interests: str = "", *,
             settings: Settings, focus: Subject | None = None, academic=False) -> list[dict]:
    work = focus == Subject.WORK
    if focus is None and (not keywords(query) or _ACK.fullmatch(query.strip())):
        return []
    sources = []
    if settings.codex_history:
        sources.append(codex_topics(Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
                                    settings, work=work))
    if settings.dsh_history:
        sources.append(dsh_topics(Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh"),
                                  settings, work=work))
    if focus is not None:
        return _interests(tuple(sources), previous, interests, focus, academic)
    return relevant(query, sources)


def relevant(query: str, sources) -> list[dict]:
    terms = keywords(query)

    def weight(topic: Topic) -> int:
        return len(keywords(topic.title + " ".join(topic.messages)) & terms)

    candidates = [item for source in sources for item in source if weight(item) > 0 and
                  0 <= (date.today() - date.fromisoformat(item.date)).days <= 30]
    return [asdict(item) for item in sorted(candidates, key=weight, reverse=True)[:3]]
