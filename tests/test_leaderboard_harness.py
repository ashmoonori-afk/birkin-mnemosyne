"""Checks for the leaderboard harness (benchmarks/leaderboard).

The harness, not the systems, decides gold and computes metrics, so these
tests pin the scoring, the LongMemEval gold rules, that document ids cannot
leak into an index, and that the ml6 track agrees with bench_retrieval.py.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks" / "leaderboard"))
sys.path.insert(0, str(ROOT / "benchmarks" / "retrieval"))

import harness  # noqa: E402
import tracks  # noqa: E402
from systems import Doc, MnemosyneSystem, PlainBM25System  # noqa: E402


def test_score_single_and_multi_gold():
    m = harness.score(["a", "g", "b"], frozenset({"g"}))
    assert m["r@1"] == 0.0 and m["r@5"] == 1.0 and m["mrr"] == 0.5
    assert m["r_all@5"] == 1.0
    assert m["ndcg@10"] == pytest.approx(1 / 1.5849625007211562)

    m = harness.score(["g1", "x", "x2", "x3", "x4", "g2"], frozenset({"g1", "g2"}))
    assert m["r@5"] == 1.0 and m["r_all@5"] == 0.0 and m["r_all@10"] == 1.0
    assert m["mrr"] == 1.0

    m = harness.score(["x"] * 10, frozenset({"g"}))
    assert m == {"r@1": 0.0, "r@5": 0.0, "r@10": 0.0, "r_all@5": 0.0,
                 "r_all@10": 0.0, "mrr": 0.0, "ndcg@10": 0.0}


def test_plain_bm25_ranks_the_matching_document_first():
    s = PlainBM25System()
    s.index([Doc("a", "the cat sat on the mat"), Doc("b", "dogs chase cats"),
             Doc("c", "quarterly revenue report")])
    assert s.search("revenue", 3) == ["c"]
    assert s.search("cat mat", 3)[0] == "a"


def _lme_item(qid, sessions, question="Where did I park the bike?", qtype="single-session-user"):
    return {"question_id": qid, "question_type": qtype, "question": question,
            "haystack_session_ids": [sid for sid, _ in sessions],
            "haystack_sessions": [turns for _, turns in sessions]}


def _turn(role, content, has_answer=False):
    return {"role": role, "content": content, "has_answer": has_answer}


def test_longmemeval_gold_rules_follow_the_official_script(tmp_path):
    items = [
        _lme_item("q1", [
            ("answer_1", [_turn("user", "I parked the bike by the library", True),
                          _turn("assistant", "zebra")]),
            ("answer_2", [_turn("user", "nothing relevant here")]),       # no has_answer
            ("s_3", [_turn("user", "my bike is blue")]),
        ]),
        _lme_item("q2_abs", [("answer_9", [_turn("user", "x", True)])]),
        _lme_item("q3", [("s_1", [_turn("user", "x")])]),                 # no target
    ]
    path = tmp_path / "lme.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    track = tracks.longmemeval_s(path)
    cases = list(track.cases())
    assert track.skipped == {"abstention": 1, "no_target": 1}
    assert len(cases) == 1
    case = cases[0]
    assert case.queries[0].gold == frozenset({"answer_1"})
    texts = {d.id: d.text for d in case.docs}
    assert texts["answer_1"] == "I parked the bike by the library"   # user turns only
    # counted afresh on every pass
    list(track.cases())
    assert track.skipped == {"abstention": 1, "no_target": 1}


@pytest.mark.parametrize("system", [MnemosyneSystem, PlainBM25System])
def test_document_ids_never_reach_the_index(system):
    s = system()
    s.index([Doc("answer_secret", "alpha beta"), Doc("other", "gamma delta")])
    try:
        assert s.search("answer secret", 5) == []
        assert s.search("gamma", 5) == ["other"]
    finally:
        getattr(s, "close", lambda: None)()


def test_ml6_matches_bench_retrieval_within_tie_noise():
    """bench_retrieval.py keeps the library's tie order, which follows the
    directory listing; the harness orders ties by document position. Allow
    the two to differ by two queries per language, no more."""
    import bench_retrieval as br
    import retrieval_corpus as rc
    from engines import BM25Engine

    res = harness.run(tracks.ml6(160), "mnemosyne-core")
    with tempfile.TemporaryDirectory() as tmp:
        vault = Path(tmp) / "v"
        br.write_vault(vault, rc.corpus(160))
        engine = BM25Engine(vault)
        engine.build()
        ref = br.evaluate(engine, rc.queries())
    for lang in rc.LANGS:
        a, b = ref["by_lang"][("test", lang)], res["by"]["lang"][lang]
        assert a["n"] == b["n"]
        tol = 2 / a["n"]
        assert a["r@5"] == pytest.approx(b["r@5"], abs=tol)
        assert a["mrr"] == pytest.approx(b["mrr"], abs=tol)


def test_mnemosyne_ties_follow_document_order():
    """Identical notes score alike; the harness ranks them by position."""
    s = MnemosyneSystem()
    s.index([Doc(f"n{i}", "same words here") for i in range(12)])
    try:
        assert s.search("same words", 10) == [f"n{i}" for i in range(10)]
    finally:
        s.close()


def test_runs_repeat_exactly():
    a = harness.run(tracks.ml6(160), "bm25-plain")
    b = harness.run(tracks.ml6(160), "bm25-plain")
    assert a["overall"] == b["overall"] and a["queries"] == b["queries"]
    assert a["dataset"]["sha256"] == b["dataset"]["sha256"]


def test_render_lists_reported_rows_as_not_reproduced():
    text = harness.render()
    assert "Reported, not reproduced" in text
    reported = json.loads(harness.REPORTED.read_text(encoding="utf-8"))
    for e in reported["entries"]:
        assert e["source"].startswith("https://") and e["metrics"]
