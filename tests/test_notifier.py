from unittest.mock import AsyncMock, MagicMock, patch

from app.models import FailureAnalysis, FailureCategory
from app.notifier import JenkinsNotifier, _category_text, jenkins_job_path


def test_jenkins_job_path_handles_folders():
    assert jenkins_job_path("api") == "api"
    assert jenkins_job_path("team/api/main") == "team/job/api/job/main"


def test_category_text_uses_enum_value():
    # f"{enum}" prints "FailureCategory.BUILD_ERROR" on Python 3.12+.
    assert _category_text(FailureCategory.BUILD_ERROR) == "BUILD_ERROR"
    assert _category_text(None) == "UNKNOWN"


async def test_jenkins_comment_uses_folder_url_and_plain_category(monkeypatch):
    monkeypatch.setenv("JENKINS_URL", "http://jenkins")
    monkeypatch.setenv("JENKINS_USER", "u")
    monkeypatch.setenv("JENKINS_API_TOKEN", "t")
    analysis = FailureAnalysis(category="BUILD_ERROR", root_cause="r", confidence=0.9, suggested_fix="f")

    client = MagicMock()
    client.post = AsyncMock(return_value=MagicMock(raise_for_status=MagicMock()))
    ctx = MagicMock(__aenter__=AsyncMock(return_value=client), __aexit__=AsyncMock(return_value=False))
    with patch("app.notifier.httpx.AsyncClient", return_value=ctx):
        assert await JenkinsNotifier().post_build_comment("team/api", 7, analysis) is True

    url = client.post.call_args.args[0]
    assert url == "http://jenkins/job/team/job/api/7/submitDescription"
    assert "Category: BUILD_ERROR\n" in client.post.call_args.kwargs["data"]["description"]
