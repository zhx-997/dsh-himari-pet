from __future__ import annotations

import random
import re
from pathlib import Path


FOLLOW = "↳ "
FACE = re.compile(
    r"[（(](?=[^（）()\n]{1,28}[）)])(?=[^（）()\n]*[ω▽￣＾´｀〃☆＞＜﹏︶・¬‿⁄￢ーД])"
    r"[^（）()\n\u3400-\u9fff]+[）)]"
)


def spoken_text(text: str) -> str:
    # 只移除表情，保留括号里的正常文字和数字。
    return FACE.sub("", text).strip()


def read_groups(path: Path) -> dict[str, str]:
    groups = {}
    if path.is_file():
        previous = None
        for raw in path.read_text("utf-8-sig").splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith(FOLLOW):
                if not previous or groups[previous]:
                    raise ValueError(f"{path.name} 里有一条续话缺少对应的开场")
                groups[previous] = line.removeprefix(FOLLOW).strip()
            else:
                previous = line
                groups.setdefault(line, "")
    return groups


class DialogueDeck:
    def __init__(self):
        self.played: set[str] = set()
        self.last = ""

    def draw(self, lines: dict[str, str]) -> str:
        unseen = list(lines.keys() - self.played)
        if not unseen:
            self.played.clear()
            unseen = [line for line in lines if line != self.last] or list(lines)
        self.last = random.choice(unseen)
        self.played.add(self.last)
        return self.last
