"""Search probes retain typed failures without swallowing authorization failures."""

from types import SimpleNamespace

import pytest

from app.infrastructure.governed_http import ProviderRequestFailed
from app.infrastructure.llm.model_access_probe import ModelAccessProbe
from app.infrastructure.web_search.bing_browser import BingBrowserSearchProvider
from app.infrastructure.web_search.browser_common import BrowserSearchBlocked
from app.infrastructure.web_search.so_browser import SoBrowserSearchProvider


@pytest.mark.parametrize(
    "adapter,provider",
    [
        ("bing_browser", BingBrowserSearchProvider),
        ("so_browser", SoBrowserSearchProvider),
    ],
)
@pytest.mark.parametrize(
    "outcome", ["passed", "empty", "SEARCH_TIMEOUT", "SEARCH_VERIFICATION_REQUIRED", "forbidden"]
)
def test_browser_search_probe_preserves_results_and_authorization(
    monkeypatch, adapter, provider, outcome
):
    checks = []

    def authorize():
        checks.append(True)
        if outcome == "forbidden":
            raise PermissionError("permission revoked")

    def search(self, request, *, authorize):
        assert request.query == "Python official documentation"
        assert request.limit == 1
        authorize()
        if outcome.startswith("SEARCH_"):
            raise BrowserSearchBlocked(outcome)
        return SimpleNamespace(hits=() if outcome == "empty" else (object(),))

    monkeypatch.setattr(provider, "search", search)
    probe = ModelAccessProbe()
    connection = {"adapter_id": adapter, "base_url": "https://search.example.test"}
    if outcome == "passed":
        probe.test(connection, None, None, None, None, authorize)
    elif outcome == "forbidden":
        with pytest.raises(PermissionError):
            probe.test(connection, None, None, None, None, authorize)
    else:
        with pytest.raises(ProviderRequestFailed) as error:
            probe.test(connection, None, None, None, None, authorize)
        assert error.value.code == ("SEARCH_RESULTS_EMPTY" if outcome == "empty" else outcome)
    assert checks == [True]
