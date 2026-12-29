import os

import pytest

from engine import keep as K, storage

DB = os.getenv("ORB_TEST_DB")


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path / "a")); K._seen.clear(); K._size.clear()


def test_off_without_a_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    K.start()
    assert not K.STATUS["on"]


def test_never_starts_empty_when_the_database_is_away(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:hidden-word@127.0.0.1:1/x")
    with pytest.raises(RuntimeError) as e:
        K.restore(tries=2, wait=0)
    assert "hidden-word" not in str(e.value)


@pytest.mark.skipif(not DB, reason="needs a test database in ORB_TEST_DB")
def test_files_survive_a_wiped_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB)
    storage.save("t_guard.json", {"a": 1})
    assert K.save() == 0 and K.save() == 1 and K.save() == 0           # waits until the file is quiet, then copies once
    storage.save("t_guard.json", {"a": 22})
    assert K.save(force=True) == 1
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path / "b")); K._seen.clear(); K._size.clear()
    K.restore()
    assert storage.load("t_guard.json", None) == {"a": 22} and K.save(force=True) == 0


def test_chart_comes_back_after_a_sleep(monkeypatch):
    monkeypatch.setenv("ORB_NO_BG", "1")
    import pandas as pd
    import app as A
    from engine import data as D
    monkeypatch.setitem(K.STATUS, "on", True)
    df = D.synthetic(days=60)
    A.STATE.update(df=df, source="test chart"); A.CHART["df"] = None
    A._keep_chart()
    A.STATE.update(df=None, source=None)
    A._bring_chart()
    pd.testing.assert_frame_equal(A.STATE["df"], df.round(2), check_freq=False, check_names=False, check_dtype=False, check_index_type=False, atol=.011)
    assert A.STATE["source"] == "test chart" and str(A.STATE["df"].index.tz) == str(df.index.tz)
    A.STATE.update(df=None, source=None)
