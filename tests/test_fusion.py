import json

import pytest

from evaluation.fusion import K, rrf, rrf_runs


def test_rrf_sums_reciprocal_ranks():
    fused = rrf([[1, 2, 3], [3, 1, 4]], k=60)
    # 1: 1/61 + 1/62; 3: 1/63 + 1/61; 2: 1/62; 4: 1/63
    assert fused == [1, 3, 2, 4]


def test_an_offer_two_systems_like_beats_one_system_s_first():
    fused = rrf([[9, 1, 2], [8, 1, 2], [7, 1, 2]], k=60)
    assert fused[0] == 1            # second for everyone beats first for one


def test_rrf_breaks_ties_by_offer_id_and_cuts_at_depth():
    assert rrf([[5, 2], [2, 5]]) == [2, 5]
    assert rrf([[1, 2, 3], [4, 5, 6]], depth=2) == [1, 4]


def test_rrf_with_a_single_ranking_returns_it():
    assert rrf([[3, 1, 2]]) == [3, 1, 2]


def test_rrf_rejects_a_negative_k():
    with pytest.raises(ValueError):
        rrf([[1]], k=-1)


def test_rrf_runs_fuses_cv_by_cv_and_checks_coverage():
    a = {"cv1": [1, 2], "cv2": [3, 4]}
    b = {"cv1": [2, 1], "cv2": [4, 3]}
    assert rrf_runs([a, b]) == {"cv1": [1, 2], "cv2": [3, 4]}
    with pytest.raises(ValueError):
        rrf_runs([a, {"cv1": [1]}])
    with pytest.raises(ValueError):
        rrf_runs([])


def test_fuse_command_writes_rrf_runs(tmp_path, monkeypatch):
    import scripts.run_experiments as rx
    from evaluation.experiments import RRF_SYSTEMS

    monkeypatch.setattr(rx, "RUNS_DIR", tmp_path)
    catalog = {"max_offer_id": 10}
    sources = {s for srcs in RRF_SYSTEMS.values() for s in srcs}
    for i, system in enumerate(sorted(sources)):
        rx.run_file(system).write_text(json.dumps({
            "system": system, "depth": 3, "catalog": catalog, "kit_id": "k",
            "ranking_ms": {"cv1": 10.0 * (i + 1)}, "runs": {"cv1": [i + 1, 7, 8]}}), encoding="utf-8")
    rx.cmd_fuse(None)
    out = json.loads(rx.run_file("rrf-main+e5+tfidf").read_text(encoding="utf-8"))
    assert out["fusion"] == {"method": "rrf", "k": K, "sources": list(RRF_SYSTEMS["rrf-main+e5+tfidf"])}
    assert out["runs"]["cv1"][:2] == [7, 8] and out["depth"] == 3
    assert out["ranking_ms"]["cv1"] == 60.0     # 10 + 20 + 30
