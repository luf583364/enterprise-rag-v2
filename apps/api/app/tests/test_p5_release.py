from app.application.shadow_compare import ShadowSample, compare, summarize
from app.core.gray_release import GrayReleaseConfig, route_to_v2


def test_gray_release_whitelist_wins_and_percentage_bounds():
    assert route_to_v2("s1", GrayReleaseConfig(percentage=0, whitelist=("s1",))) is True
    assert route_to_v2("s2", GrayReleaseConfig(percentage=0)) is False
    assert route_to_v2("s2", GrayReleaseConfig(percentage=100)) is True
    assert route_to_v2("", GrayReleaseConfig(percentage=100)) is False


def test_gray_release_is_sticky_and_roughly_proportional():
    config = GrayReleaseConfig(percentage=30)
    sessions = [f"session-{i}" for i in range(2000)]
    first = {s: route_to_v2(s, config) for s in sessions}
    # sticky: same verdict on repeat
    assert all(route_to_v2(s, config) == first[s] for s in sessions)
    share = sum(first.values()) / len(sessions)
    assert 0.24 < share < 0.36  # ~30% within tolerance


def test_shadow_compare_flags_route_and_citation_regression():
    v2 = ShadowSample(request_id="r1", route="chat", citation_count=0, latency_ms=1000)
    v1 = ShadowSample(request_id="r1", route="doc", citation_count=2, latency_ms=900)
    result = compare(v2, v1)
    assert result.regressed is True
    assert not result.route_match
    assert result.citation_delta == -2
    assert any("route" in r for r in result.reasons)


def test_shadow_compare_no_regression_and_summary_gate():
    v2 = ShadowSample(request_id="r2", route="doc", citation_count=3, latency_ms=800)
    v1 = ShadowSample(request_id="r2", route="doc", citation_count=3, latency_ms=1200)
    good = compare(v2, v1)
    assert good.regressed is False

    bad = compare(
        ShadowSample(request_id="r3", route="chat"),
        ShadowSample(request_id="r3", route="doc", citation_count=1),
    )
    report = summarize([good, bad])
    assert report.total == 2
    assert report.regressed == 1
    assert report.passed is False
