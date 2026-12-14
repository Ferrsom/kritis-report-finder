import pytest

from kritis_finder import browser, pipeline, stage1b_search, stage3_download


def no_internet(url, timeout, max_bytes):
    raise AssertionError(f"a test tried to download {url}; use tests/fixtures/examples.fake_http_get")


def no_firefox(settings, project_dir):
    raise AssertionError("a test tried to start Firefox")


def no_google(link):
    raise AssertionError(f"a test tried to ask Google for {link}")


class SkippedSearch:
    @staticmethod
    def run(state):
        return {"skipped": "tests"}


def no_alert(driver=None):
    return None


def without_search(stages):
    changed_stages = []
    for label, module in stages:
        if module is stage1b_search:
            changed_stages.append((label, SkippedSearch))
        else:
            changed_stages.append((label, module))
    return changed_stages


def block(patch):
    patch.setattr(stage3_download, "http_get", no_internet)
    patch.setattr(browser, "start", no_firefox)
    patch.setattr(browser, "alert", no_alert)
    patch.setattr(stage1b_search, "resolve_goto", no_google)
    patch.setattr(pipeline, "STAGES", without_search(pipeline.STAGES))


@pytest.fixture(autouse=True)
def block_internet(monkeypatch):
    block(monkeypatch)
