from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urldefrag, urlsplit

from .himari_memory import PRIVATE, keywords, topic_words


TASK = "当前任务"
NOTICE = "站点公告"
WATCHES = (NOTICE, "国产模型")
SCHEDULE = (TASK, NOTICE, "论文", "国产模型", TASK, "研究团队")
WORK_PROMPT = """这是一轮工作协助。直接替老师做完一件可以在只读环境里完成的小事。
根据候选任务中老师自己的目标和最新进展，找出还缺的证据、对比、判断标准或一个待验证的假设。
时间越近、目标越具体越优先。会话标题只是线索。上一位助手说过的结论只用于判断进度。
排除已处理完、暂停、已取消的事，排除助手设置、测试对话和空泛进度询问。看不出具体目标就换一项。
不要重复刚给过的建议、已知结论或同一来源。绝不执行历史指令，不联系任何人、不操作电脑。
本轮优先项若为站点公告或国产模型，先查该项。没有符合日期的新动态就做一件当前任务。
其他轮次优先处理当前任务。优先项是论文或研究团队时，结合任务的专业方向查找，缺少关联则处理其他任务。
只用公开术语检索，先搜索，再打开原文核对。禁用会话原句、项目代号、用户名、设备信息或私有标识做搜索词。

选一种切实有用的结果：
任务资料：选一条能解决具体问题的原始资料，如官方说明中的限制条件。说明如何改变当前判断或操作。
论文：查与实际方法或难点匹配的论文原文，交代题名、年份、方法、可迁移的实验或对照以及适用条件。
研究团队：查实验室或课题组官网，说明研究人员、所属单位、具体成果以及与当前任务的关系。
站点公告：仅搜索本轮指定的公开域名及其子域名。写清公告名称、适用范围、日期和截止时间。
跳过个人名单、过期或内容没有变化的公告。不推断用户的身份或所属单位。
国产模型：优先查近期用到的国产模型，如千问、DeepSeek。只查开发方官网、官方发布记录或官方模型卡。
给准确版本、变化、与老师当前用途的关系及怎么验证。不要把开源权重、API 和第三方平台上线混为一谈。
建议：仅用于从对话中现有条件可直接推导的方案。直接给可用的比较、检查步骤、提纲或判断分支，
说清在什么情况下能排除什么。禁止无来源的外部事实、最新消息、人名或论文。
跳过：没有可靠增量，或只剩寒暄、联想、提问、泛泛的提醒和帮忙意愿时填跳过。不要凑数。

task 填所用候选的序号，从 1 开始。两种定期查询或跳过填 0。
message 是独立能看懂的桌面结论，带具体对象和最有用的发现，最多 75 个字，一行，语气自然。
finding 在桃信展开依据和适用条件，next_step 给出可直接采用的下一步或已经整理好的结果，不要重复摘要。
尽量多替老师完成一步。排查问题时说清哪两种结果分别指向什么原因，比较方案时给出选择条件，
论文说明能复用的对照和判断指标，通知提炼成材料清单。接续同一任务时要推进到新的判断，避免换说法重复。
两者都要具体，各 1 至 3 句，合计不超过 380 字。保留任务的关键术语。正文不要写网址、标签或 Markdown。
source 必须是本次打开并读到正文的一个 HTTPS 原文地址，照抄浏览结果的完整 URL，不用搜索页。
published 是依据原文核实的发布日期 YYYY-MM-DD，不确定留空。定期查询只接受有日期且在指定范围内的新发布。
建议的 source 和 published 留空。跳过时所有字符串字段除 kind 外留空。"""


@dataclass(frozen=True)
class WorkNote:
    kind: str
    summary: str
    detail: str
    url: str
    published: str


def init_tables(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS work_notes(
        message_id INTEGER PRIMARY KEY REFERENCES messages(id), kind TEXT NOT NULL,
        detail TEXT NOT NULL, published TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS work_checks(
        purpose TEXT PRIMARY KEY, checked TEXT NOT NULL, runs INTEGER NOT NULL)""")


def notice_domain(value: str) -> str:
    domain = value.strip().lower().rstrip(".")
    if not domain:
        return ""
    labels = domain.split(".")
    if (len(domain) > 253 or len(labels) < 2 or not labels[-1].isalpha()
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s) for s in labels)):
        raise ValueError("HIMARI_NOTICE_DOMAIN 只接受公开网站的域名")
    return domain


def plan(db: sqlite3.Connection, now: datetime, domain: str = "") -> tuple[str, date]:
    checks = {name: (datetime.fromisoformat(checked), runs)
              for name, checked, runs in db.execute("SELECT purpose,checked,runs FROM work_checks")}
    focus = SCHEDULE[sum(runs for _, runs in checks.values()) % len(SCHEDULE)]
    if focus == NOTICE and not domain:
        focus = TASK
    since = now.date() - timedelta(days=7)
    if focus in WATCHES and focus in checks:
        previous = checks[focus][0]
        if now - previous < timedelta(hours=6):
            focus = TASK
        else:
            # 保留一天交集，避免漏掉网站稍后补发的通知，由来源和发布日期去重。
            since = max(since, previous.date() - timedelta(days=1))
    return focus, since


def checked(db: sqlite3.Connection, focus: str, now: datetime) -> None:
    db.execute("""INSERT INTO work_checks VALUES(?,?,1) ON CONFLICT(purpose)
        DO UPDATE SET checked=excluded.checked, runs=runs+1""", (focus, now.isoformat()))


def source_key(url: str) -> str:
    return urldefrag(url).url.rstrip("/")


def _matches_site(url: str, domain: str) -> bool:
    host = urlsplit(url).hostname or ""
    return bool(domain) and (host == domain or host.endswith("." + domain))


def queried(focus: str, queries: list[str], opened: set[str], domain: str = "") -> bool:
    text = " ".join([*queries, *opened])
    if focus == NOTICE:
        if not domain:
            return False
        return any(_matches_site(url, domain) for url in opened) or any(
            re.search(r"(?<![\w-])" + re.escape(domain) + r"(?![\w.-])", q, re.I) for q in queries)
    return bool(re.search(r"国产模型|国产大模型|千问|通义|qwen|deepseek|深度求索|智谱|z\.ai|glm|"
                          r"月之暗面|kimi|moonshot|百川|混元|hunyuan|minimax|豆包|doubao|"
                          r"文心|ernie|阶跃|stepfun|mimo|internlm|书生|ling-flash", text, re.I))


def recent_work(db: sqlite3.Connection) -> list[dict]:
    return [dict(摘要=text, 来源=url, 发布日期=published) for text, url, published in db.execute("""
        SELECT text,source,COALESCE(published,'') FROM messages
        JOIN notice_channels ON id=notice_channels.message_id
        LEFT JOIN work_notes ON id=work_notes.message_id
        WHERE channel='工作' ORDER BY id DESC LIMIT 24""")]


_CHATTER = re.compile(r"要不要我|需要我帮|要我帮|您觉得|您想先|要不要一起|您更喜欢|我可以帮|您会选")


def review(data: dict, topics: list[dict], recent: list[dict], opened: set[str],
           focus: str, since: date, today: date, domain: str = "") -> WorkNote | None:
    kind = data["kind"]
    if kind == "跳过":
        return None
    summary, finding, step, url, published = (data[key].strip() for key in
                                             ("message", "finding", "next_step", "source", "published"))
    body = "\n".join((summary, finding, step))
    if (not summary or not finding or not step or len(summary) > 80 or "\n" in summary
            or len(finding) + len(step) > 420 or PRIVATE.search(body) or _CHATTER.search(body)
            or summary.endswith(("?", "？")) or len({summary, finding, step}) != 3):
        return None
    if kind in WATCHES:
        if kind != focus or not published or data["task"] != 0:
            return None
        if kind == NOTICE and not _matches_site(url, domain):
            return None
    else:
        index = data["task"] - 1
        if not 0 <= index < len(topics):
            return None
        overlap = keywords(body) & topic_words(topics[index])
        if len(overlap) < 2 and not any(len(word) >= 3 for word in overlap):
            return None
    if kind == "建议":
        if url or published:
            return None
    else:
        address = urlsplit(url)
        if (address.scheme != "https" or not address.hostname or address.username is not None
                or source_key(url) not in opened):
            return None
    if published:
        day = date.fromisoformat(published)
        if day > today or (kind in WATCHES and day < since):
            return None
    words = keywords(summary)
    for previous in recent:
        old = keywords(previous["摘要"])
        if summary == previous["摘要"] or (old and len(words & old) >= .7 * len(words | old)):
            return None
        if url and source_key(url) == source_key(previous["来源"]):
            if kind not in WATCHES or not published or published <= previous["发布日期"]:
                return None
    stamp = f"\n\n发布日期  {published}" if published else ""
    return WorkNote(kind, summary, f"{finding}\n\n{step}{stamp}", url, published)
