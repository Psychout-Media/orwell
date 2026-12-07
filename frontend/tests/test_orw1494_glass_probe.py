"""ORW-1494: the pure parts of scripts/glass_perf_probe.py (no browser launched here)."""
import importlib.util
import os

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "glass_perf_probe.py")
_spec = importlib.util.spec_from_file_location("glass_perf_probe", PATH)
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)  # importing must not launch a browser or a server


def test_percentile_math():
    assert probe.percentile([], 0.95) == 0.0
    assert probe.percentile([5], 0.5) == 5
    assert probe.percentile([1, 2, 3, 4], 0.5) == 2.5
    assert probe.percentile([4, 1, 3, 2], 1.0) == 4
    assert probe.percentile([1, 2, 3, 4], 0.0) == 1


def test_summarise_shape():
    s = probe.summarise([16.0, 16.0, 40.0], [60.0, 80.0])
    assert s["frames"] == 3 and s["max_ms"] == 40.0
    assert s["long_tasks"] == 2 and s["long_task_total_ms"] == 140.0
    assert probe.summarise([], [])["max_ms"] == 0.0


def test_ranking_orders_by_p95_gain():
    res = {"baseline": {"p95_ms": 50}, "no-a": {"p95_ms": 40}, "no-b": {"p95_ms": 20}, "no-c": {"p95_ms": 55}, "all-off": {"p95_ms": 5}}
    assert probe.rank_layers(res) == [("no-b", 30), ("no-a", 10), ("no-c", -5)]
    assert probe.rank_layers({}) == []


def test_variant_table_is_baseline_all_off_and_each_layer_once():
    assert set(probe.VARIANTS) == {"baseline", "no-backdrop-blur", "no-svg-refraction", "no-adaptive-sampler", "no-mesh-background", "all-off"}
    assert probe.VARIANTS["baseline"] == ()
    assert set(probe.VARIANTS["all-off"]) == set(probe.LAYERS)
    singles = [v for k, v in probe.VARIANTS.items() if k not in ("baseline", "all-off")]
    assert all(len(v) == 1 for v in singles)
    assert sorted(v[0] for v in singles) == sorted(probe.LAYERS)


def test_injected_snippets_never_write_repo_files():
    snip = probe.injected_snippets(probe.LAYERS)
    text = "\n".join(snip["css"] + snip["js"])
    for bad in ("fetch(", "XMLHttpRequest", "writeFile", "open(", "localStorage.setItem", "sendBeacon"):
        assert bad not in text
    assert snip["block"] == ["**/adaptiveGlass.js*"]
    assert probe.injected_snippets(()) == {"css": [], "js": [], "block": []}


def test_viewports_and_honesty_header():
    assert probe.VIEWPORTS == {"phone": (390, 844), "laptop": (1440, 900), "tv": (3840, 2160)}
    assert "NOT real-GPU" in probe.HEADER and "SOFTWARE" in probe.__doc__
