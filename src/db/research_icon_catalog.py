"""Independent offline catalog. PNG samples and metadata commit together."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class ResearchEntry:
    building: str
    name: str
    seconds: int
    png: bytes


class ResearchCatalog:
    def __init__(self, path):
        self.path = path
        with self.connection() as database:
            tables = {row[0] for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            if not tables:
                database.execute("BEGIN")
                database.execute("""CREATE TABLE research (
                    id INTEGER PRIMARY KEY, building TEXT NOT NULL, name TEXT NOT NULL,
                    seconds INTEGER NOT NULL CHECK(seconds > 0), UNIQUE(building, name))""")
                database.execute("""CREATE TABLE icon (
                    research_id INTEGER NOT NULL REFERENCES research(id), png BLOB NOT NULL,
                    PRIMARY KEY(research_id, png))""")
                database.execute("PRAGMA user_version=1")
            elif tables != {"research", "icon"} or database.execute(
                "PRAGMA user_version"
            ).fetchone()[0] != 1:
                raise ValueError("不是受支持的科技图标库，请选择其他文件")
            database.execute("SELECT building,name,seconds,png FROM research JOIN icon "
                             "ON research.id=icon.research_id LIMIT 0")

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("PRAGMA foreign_keys=ON")
            yield database

    def entries(self):
        return self.read_entries(self.path)

    @staticmethod
    def read_entries(path):
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as database:
            if database.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("不是受支持的科技图标库")
            return [ResearchEntry(*row) for row in database.execute(
                "SELECT building,name,seconds,png FROM research JOIN icon "
                "ON research.id=icon.research_id ORDER BY building,name,icon.rowid"
            )]

    def save(self, entries):
        with self.connection() as database:
            for entry in entries:
                if not entry.building.strip() or not entry.name.strip() or not entry.png:
                    raise ValueError("所属建筑、科技名称和图标不能为空")
                if type(entry.seconds) is not int or entry.seconds <= 0:
                    raise ValueError("研发时长必须为正整数（游戏秒）")
                key = (entry.building.strip(), entry.name.strip())
                database.execute("INSERT INTO research(building,name,seconds) VALUES(?,?,?) "
                                 "ON CONFLICT(building,name) DO NOTHING", (*key, entry.seconds))
                ident, seconds = database.execute(
                    "SELECT id,seconds FROM research WHERE building=? AND name=?", key
                ).fetchone()
                if seconds != entry.seconds:
                    raise ValueError(f"{key[0]} / {key[1]} 已登记为 {seconds} 秒；"
                                     "请使用原时长追加样本，或在图库中修改时长")
                database.execute("INSERT OR IGNORE INTO icon(research_id,png) VALUES(?,?)",
                                 (ident, entry.png))

    def change_seconds(self, building, name, seconds):
        if type(seconds) is not int or seconds <= 0:
            raise ValueError("研发时长必须为正整数")
        with self.connection() as database:
            database.execute("UPDATE research SET seconds=? WHERE building=? AND name=?",
                             (seconds, building, name))
