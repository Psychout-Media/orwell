"""ORW-174: editing or deleting one message goes straight to its search-index row, instead of reading the whole index.

The cost is measured the way it bites live: the number of database steps one delete takes, in a database that holds many messages and was first built by the OLD triggers.
"""
import sqlite3

import core.database as db

OLD = """
CREATE TABLE chat_messages(id TEXT PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, meta TEXT);
CREATE VIRTUAL TABLE chat_messages_fts USING fts5(content, message_id UNINDEXED, session_id UNINDEXED, role UNINDEXED);
CREATE TRIGGER chat_messages_fts_ai AFTER INSERT ON chat_messages BEGIN
  INSERT INTO chat_messages_fts(content, message_id, session_id, role) VALUES (COALESCE(new.content, ''), new.id, new.session_id, new.role); END;
CREATE TRIGGER chat_messages_fts_ad AFTER DELETE ON chat_messages BEGIN DELETE FROM chat_messages_fts WHERE message_id = old.id; END;
"""


def _built(tmp_path, monkeypatch, n=3000):
    path = str(tmp_path / "app.db")
    c = sqlite3.connect(path)
    c.executescript(OLD)
    c.executemany("INSERT INTO chat_messages VALUES (?,?,?,?,NULL)", [(f"m{i}", "s", "user", f"word{i} common") for i in range(n)])
    c.commit()
    c.close()
    monkeypatch.setattr(db, "DATABASE_URL", f"sqlite:///{path}")
    db._migrate_chat_messages_fts()
    return sqlite3.connect(path)


def _steps(conn, sql):
    count = [0]

    def tick():
        count[0] += 1
        return 0

    conn.set_progress_handler(tick, 100)
    conn.execute(sql)
    conn.set_progress_handler(None, 0)
    conn.commit()
    return count[0]


def _hits(conn, word):
    return [r[0] for r in conn.execute("SELECT message_id FROM chat_messages_fts WHERE chat_messages_fts MATCH ?", (word,))]


def test_edit_and_delete_do_not_read_the_whole_index(tmp_path, monkeypatch):
    conn = _built(tmp_path, monkeypatch)
    assert _steps(conn, "UPDATE chat_messages SET content = 'changed' WHERE id = 'm1500'") < 20
    assert _hits(conn, "changed") == ["m1500"] and _hits(conn, "word1500") == []
    assert _steps(conn, "UPDATE chat_messages SET content = 'twice' WHERE id = 'm1500'") < 20
    assert _hits(conn, "twice") == ["m1500"] and _hits(conn, "changed") == []
    assert _steps(conn, "DELETE FROM chat_messages WHERE id = 'm1500'") < 20
    assert _hits(conn, "twice") == [] and _hits(conn, "word1499") == ["m1499"]


def test_new_messages_are_indexed_and_a_map_an_older_release_left_behind_is_repaired(tmp_path, monkeypatch):
    conn = _built(tmp_path, monkeypatch, n=20)
    conn.execute("INSERT INTO chat_messages VALUES ('n1','s','user','fresh',NULL)")
    conn.execute("DELETE FROM chat_messages WHERE id = 'n1'")
    assert _hits(conn, "fresh") == []
    conn.execute("UPDATE chat_messages_fts_map SET fts_rowid = 9999 WHERE message_id = 'm3'")
    conn.commit()
    db._migrate_chat_messages_fts()
    conn.execute("DELETE FROM chat_messages WHERE id = 'm3'")
    assert _hits(conn, "word3") == []
    assert conn.execute("SELECT count(*) FROM chat_messages_fts").fetchone()[0] == 19
