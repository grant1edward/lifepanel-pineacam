"""Rolling conversation notes in the board's volatile runtime directory."""

from contextlib import closing
from pathlib import Path
import os
import sqlite3
from time import monotonic

WINDOW = 3600
RUNTIME = Path('/run/lifepanel-cam')
MAX_NOTE = 200


class RecentContext:
    def __init__(self, path=None, clock=monotonic):
        self.path = Path(path) if path is not None else RUNTIME/'recent.sqlite3'
        self.clock = clock
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        descriptor = os.open(self.path,os.O_CREAT | os.O_WRONLY,0o600)
        os.close(descriptor)
        with closing(self.connect()) as database, database:
            database.execute('CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL, heard REAL NOT NULL)')
            database.execute('CREATE INDEX IF NOT EXISTS note_age ON notes(heard)')

    def connect(self):
        database = sqlite3.connect(self.path,timeout=2)
        database.execute('PRAGMA secure_delete=ON')
        return database

    def remove_expired(self, database, now):
        database.execute('DELETE FROM notes WHERE heard<=? OR heard>?',(now-WINDOW,now))

    def purge(self):
        with closing(self.connect()) as database, database:
            self.remove_expired(database,self.clock())

    def remember(self, notes):
        if not isinstance(notes,list) or not 1<=len(notes)<=3:
            raise ValueError('每次可保存 1 至 3 条近期要点。')
        cleaned = []
        for note in notes:
            if not isinstance(note,str):
                raise ValueError('近期要点需要文字。')
            value = ' '.join(note.split())
            if not 1<=len(value)<=MAX_NOTE:
                raise ValueError('近期要点须在 1 至 200 字之间。')
            value.encode('utf-8')
            if value not in cleaned:
                cleaned.append(value)
        with closing(self.connect()) as database, database:
            database.execute('BEGIN IMMEDIATE')
            now = self.clock()
            self.remove_expired(database,now)
            count = 0
            for item in cleaned:
                if database.execute('SELECT 1 FROM notes WHERE text=? AND heard>? LIMIT 1',(item,now-20)).fetchone():
                    continue
                database.execute('INSERT INTO notes(text,heard) VALUES(?,?)',(item,now))
                count += 1
        return {'ok':True,'saved':count}

    def recent(self, limit=12, offset=0, query=''):
        if type(limit) is not int or not 1<=limit<=25 or type(offset) is not int or offset<0:
            raise ValueError('请提供有效的翻页范围。')
        if not isinstance(query,str) or len(query)>80:
            raise ValueError('搜索词不能超过 80 字。')
        with closing(self.connect()) as database, database:
            database.execute('BEGIN IMMEDIATE')
            now = self.clock()
            self.remove_expired(database,now)
            rows = database.execute(
                "SELECT text,heard FROM notes WHERE ?='' OR instr(lower(text),lower(?))>0 "
                'ORDER BY heard DESC,id DESC LIMIT ? OFFSET ?',
                (query,query,limit,offset),
            ).fetchall()
        return [{'text':text,'minutes_ago':int((now-heard)/60)} for text,heard in rows]
