"""Create-time Git source behavior and credential isolation."""

import json
import os
import subprocess

import httpx
import pytest

from createos import Client, CreateOSError, CreateSandboxRequest, GitSource
from createos._git_source import _CLONE_SCRIPT, prepare_git_source
from createos.models import RetryOptions

PASSWORD = "offline-source-test-value"


def response(data):
    return httpx.Response(200, json={"status": "success", "data": data})


def test_source_create_and_serialization():
    calls = []
    source = GitSource(
        url="https://github.com/team/.github-private",
        password=PASSWORD,
        depth=2,
    )

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == "/v1/sandboxes":
            assert "source" not in body
            assert PASSWORD not in request.content.decode()
            return response({"id": "sb-source", "status": "running"})
        assert body["stdin"] == f"x-access-token\n{PASSWORD}\n"
        assert PASSWORD not in repr(body["args"])
        assert body["args"][-2:] == [
            "https://github.com/team/.github-private.git",
            "2",
        ]
        return response({"result": {"exit_code": 0}})

    with Client(
        api_key="offline",
        base_url="https://api.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        box = client.create_sandbox(CreateSandboxRequest(source=source))
        assert box.id == "sb-source"
        assert box.workdir == "/workspace/repo"
    assert len(calls) == 2
    assert PASSWORD not in repr(source)
    assert "source" not in CreateSandboxRequest(source=source).to_dict()
    assert (
        CreateSandboxRequest.from_dict(
            {"source": {"url": "https://bad.example"}}
        ).source
        is None
    )


@pytest.mark.parametrize("failure", ["exit", "agent", "transport", "cleanup"])
def test_failure_cleanup_and_redaction(failure):
    calls = []

    def handler(request):
        calls.append(request.method)
        if request.method == "DELETE":
            if failure == "cleanup":
                raise httpx.ConnectError(PASSWORD)
            return response({"status": "destroyed"})
        if request.url.path.endswith("/exec"):
            if failure == "transport":
                raise httpx.ConnectError(PASSWORD)
            return response(
                {"result": {"error": PASSWORD}}
                if failure == "agent"
                else {"result": {"exit_code": 1, "stderr": PASSWORD}}
            )
        return response({"id": "sb-source", "status": "running"})

    with Client(
        api_key="offline",
        base_url="https://api.example.test",
        retry=RetryOptions(max_retries=0),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        with pytest.raises(CreateOSError) as caught:
            client.create_sandbox(
                CreateSandboxRequest(
                    source=GitSource(
                        url="https://github.com/team/repo.git",
                        password=PASSWORD,
                    )
                )
            )
    assert calls == ["POST", "POST", "DELETE"]
    assert caught.value.__context__ is None
    assert PASSWORD not in str(caught.value)
    assert "sb-source" in str(caught.value)
    if failure == "cleanup":
        assert "cleanup failed" in str(caught.value)


@pytest.mark.parametrize(
    "patch",
    [
        {"url": "http://github.com/team/repo"},
        {"url": "https://user:pass@github.com/team/repo"},
        {"url": "https://github.com/team/..git"},
        {"url": "https://github.com/team/.git"},
        {"url": "https://github.com/team/repo?"},
        {"url": "https://github.com/team/repo#"},
        {"url": "https://github.com/team/repo\n"},
        {"type": "zip"},
        {"depth": 0},
        {"depth": True},
        {"depth": 1.5},
        {"depth": 2147483648},
        {"username": "user", "password": None},
        {"password": "bad\nvalue"},
    ],
)
def test_source_validation(patch):
    values = {
        "url": "https://github.com/team/repo.git",
        "password": PASSWORD,
        **patch,
    }
    with pytest.raises(ValueError):
        prepare_git_source(GitSource(**values), "https://api.example.test")


def test_http_and_snapshot_rejected_before_allocation():
    def handler(request):
        pytest.fail("invalid source must not allocate a sandbox")

    with Client(
        api_key="offline",
        base_url="http://localhost:8080",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        source = GitSource(url="https://github.com/team/repo.git")
        with pytest.raises(ValueError, match="HTTPS"):
            client.create_sandbox(CreateSandboxRequest(source=source))
        with pytest.raises(ValueError, match="snapshot_id"):
            client.create_sandbox(
                CreateSandboxRequest(source=source, snapshot_id="snap-test")
            )


def test_public_and_generic_https_sources():
    prepared = prepare_git_source(
        GitSource(url="https://git.example.test/group/repo.git"),
        "https://api.example.test",
    )
    assert prepared.password == ""
    assert prepared.depth == 1
    assert prepared.url == "https://git.example.test/group/repo.git"


@pytest.mark.parametrize(
    ("prompt", "expected", "status"),
    [
        ("Username for 'https://Username.example.test':", "UsernameBot\n", 0),
        (
            "Password for 'https://UsernameBot@Username.example.test':",
            PASSWORD + "\n",
            0,
        ),
        ("Unexpected Username prompt", "", 1),
    ],
)
def test_askpass_matches_prompt_prefix(prompt, expected, status):
    helper = _CLONE_SCRIPT.split("<<'ASKPASS'\n", 1)[1].split("\nASKPASS", 1)[0]
    result = subprocess.run(
        ["sh", "-c", helper, "askpass-test", prompt],
        env={
            **os.environ,
            "CREATEOS_GIT_USERNAME": "UsernameBot",
            "CREATEOS_GIT_PASSWORD": PASSWORD,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == status
    assert result.stdout == expected
    assert result.stderr == ""
