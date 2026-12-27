"""所有数据都保存在本插件的 data 目录:

groups.json   各群的订阅和设置, 只记录与默认值不同的项 {"群号": {"subscribed": true, "mode": "文字"}}
state.json    已经见过的重置、预告和预测, 以及尚未送达的推送
avatar.jpg    推文作者的头像
"""
import json
import os
from typing import List

from . import settings

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
AVATAR_FILE = os.path.join(DATA_DIR, "avatar.jpg")


def write(path: str, data: bytes):
    """先写临时文件再替换, 避免写到一半退出时损坏原文件"""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


class JsonFile:
    def __init__(self, name: str):
        self.path = os.path.join(DATA_DIR, name)
        self.data: dict = {}
        self._saved = ""
        if os.path.exists(self.path):
            # 文件损坏时直接报错, 避免以空数据覆盖已有订阅
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f)

    def save(self):
        text = json.dumps(self.data, ensure_ascii=False, indent=2)
        if text != self._saved:
            write(self.path, text.encode("utf-8"))
            self._saved = text


class Groups(JsonFile):
    def __init__(self):
        super().__init__("groups.json")

    def get(self, gid: int) -> dict:
        return {"subscribed": False, **settings.DEFAULTS, **self.data.get(str(gid), {})}

    def update(self, gid: int, **changes):
        self.data.setdefault(str(gid), {}).update(changes)
        self.save()

    def subscribed(self) -> List[int]:
        return [int(gid) for gid, config in self.data.items() if config.get("subscribed")]


groups = Groups()
state = JsonFile("state.json")
