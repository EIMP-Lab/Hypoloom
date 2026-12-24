"""Ephemeral Host reads must see commits and never leak mutated cached rows."""
import pytest
import sqlite3
from concurrent.futures import ThreadPoolExecutor

from hypoloom.state_store import HostWriterCapability, StateStore


def test_read_scope_reuses_reads_but_sees_commits_rollbacks_and_mutation(tmp_path):
    with StateStore(tmp_path / "state", HostWriterCapability.issue()) as store:
        with store.transaction() as tx:
            tx.execute("CREATE TABLE read_reuse_example(value INTEGER)")
            tx.execute("INSERT INTO read_reuse_example VALUES(1)")
        sql = "SELECT value FROM read_reuse_example"
        with store.cache_reads():
            first = store.inspect(sql)
            first[0]["value"] = 999
            assert store.inspect(sql)[0]["value"] == 1
            with store.transaction() as tx:
                tx.execute("UPDATE read_reuse_example SET value=2")
                assert store.inspect(sql)[0]["value"] == 1
            assert store.inspect(sql)[0]["value"] == 2
            with pytest.raises(RuntimeError):
                with store.transaction() as tx:
                    tx.execute("UPDATE read_reuse_example SET value=3")
                    raise RuntimeError("rollback")
            assert store.inspect(sql)[0]["value"] == 2
        assert not store._read_cache_active


def test_unchanged_idle_ticks_reuse_reads_but_writes_outside_scope_invalidate(tmp_path):
    reads = []
    with StateStore(tmp_path / "state", HostWriterCapability.issue()) as store:
        with store.transaction() as tx:
            tx.execute("CREATE TABLE read_reuse_example(value INTEGER)")
            tx.execute("INSERT INTO read_reuse_example VALUES(1)")
        def read():
            reads.append(1)
            return store.inspect("SELECT value FROM read_reuse_example")
        for _ in range(3):
            with store.cache_reads():
                assert store.cached_read("example", read) == ({"value": 1},)
        assert len(reads) == 1
        with store.transaction() as tx:
            tx.execute("UPDATE read_reuse_example SET value=2")
        with store.cache_reads():
            assert store.cached_read("example", read) == ({"value": 2},)
        assert len(reads) == 2


def test_read_scope_does_not_cache_an_independent_reader(tmp_path):
    root = tmp_path / "state"
    with StateStore(root, HostWriterCapability.issue()) as writer:
        with writer.transaction() as tx:
            tx.execute("CREATE TABLE read_reuse_example(value INTEGER)")
            tx.execute("INSERT INTO read_reuse_example VALUES(1)")
        with StateStore(root) as reader, reader.cache_reads():
            assert reader.inspect("SELECT value FROM read_reuse_example")[0]["value"] == 1
            with writer.transaction() as tx:
                tx.execute("UPDATE read_reuse_example SET value=2")
            assert reader.inspect("SELECT value FROM read_reuse_example")[0]["value"] == 2


def test_host_tick_uses_one_scoped_autocommit_reader_and_closes_on_error(tmp_path, monkeypatch):
    with StateStore(tmp_path / "state", HostWriterCapability.issue()) as store:
        opened = []
        original = store._connect

        def track(read_only, **options):
            db = original(read_only, **options)
            if read_only:
                opened.append(db)
            return db

        monkeypatch.setattr(store, "_connect", track)
        with pytest.raises(RuntimeError, match="end tick"):
            with store.cache_reads():
                assert store.inspect("SELECT 1 AS n") == ({"n": 1},)
                with store.cache_reads():
                    assert store.get_run("missing") is None
                    assert store.inspect("SELECT 2 AS n") == ({"n": 2},)
                assert len(opened) == 1
                assert not opened[0].in_transaction
                assert opened[0].execute("PRAGMA query_only").fetchone()[0] == 1
                with ThreadPoolExecutor(max_workers=1) as pool:
                    assert pool.submit(store.inspect, "SELECT 1 AS n").result() == ({"n": 1},)
                assert len(opened) == 2
                assert store.inspect("SELECT 3 AS n") == ({"n": 3},)
                assert len(opened) == 2
                raise RuntimeError("end tick")
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            opened[0].execute("SELECT 1")
        with store.cache_reads():
            assert store.inspect("SELECT 4 AS n") == ({"n": 4},)
        assert len(opened) == 3
