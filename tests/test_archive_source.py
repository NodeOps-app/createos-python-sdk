"""Archive source preflight, request boundary, extraction and cleanup."""

from __future__ import annotations

import io
import json
import tarfile
import zipfile

import httpx
import pytest

from createos import (
    ArchiveSource,
    Client,
    CreateOSError,
    CreateSandboxRequest,
    GitSource,
)
from createos._archive_source import prepare_archive_source
from createos._git_source import prepare_git_source

URL = "https://example.test/repo.zip?signature=offline-test-value"


def test_archive_stdin_only_and_workdir():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if request.url.path.endswith("/exec"):
            assert body["cmd"] == "python3"
            assert body["stdin"] == URL + "\n"
            assert URL not in repr(body["args"])
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {"result": {"exit_code": 0}},
                },
            )
        assert "source" not in body
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"id": "sb-archive", "status": "running"},
            },
        )

    with Client(
        api_key="offline",
        base_url="https://api.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        source = ArchiveSource(URL, strip_components=1)
        sandbox = client.create_sandbox(CreateSandboxRequest(source=source))
        assert sandbox.workdir == "/workspace/repo"
        source.url = "changed"
    assert "signature" not in repr(ArchiveSource(URL))
    assert len(calls) == 2
    assert calls[-1]["args"][-1] == "1"
    script = calls[-1]["args"][1]
    assert "MAX_DOWNLOAD = 100 * 1024 * 1024" in script


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test/repo.zip",
        "https://user:pass@example.test/repo.zip",
        "https://example.test/repo.zip#fragment",
        "https://example.test/back\\slash",
        "https://example.test/white space",
    ],
)
def test_archive_bad_urls(url):
    with pytest.raises(ValueError):
        prepare_archive_source(ArchiveSource(url), "https://api.example.test")


@pytest.mark.parametrize("strip", [-1, 33, True, 1.5])
def test_archive_bad_strip(strip):
    with pytest.raises(ValueError):
        prepare_archive_source(
            ArchiveSource(URL, strip_components=strip),
            "https://api.example.test",
        )


@pytest.mark.parametrize(
    "revision",
    [
        "",
        "@",
        "-flag",
        "/start",
        "end/",
        "end.",
        "a..b",
        "a@{b",
        "a:b",
        "a\\b",
        "a//b",
        ".start",
        "a/.part",
        "a/end.lock",
        "space value",
    ],
)
def test_revision_preflight(revision):
    with pytest.raises(ValueError):
        prepare_git_source(
            GitSource("https://example.test/repo.git", revision=revision),
            "https://api.example.test",
        )


@pytest.mark.parametrize(
    "revision", ["feature/nested", "v1.0", "a" * 40, "b" * 64]
)
def test_revision_valid(revision):
    prepared = prepare_git_source(
        GitSource("https://example.test/repo.git", revision=revision),
        "https://api.example.test",
    )
    assert prepared.revision == revision


def test_archive_cleanup_uses_generic_error():
    methods = []

    def handler(request):
        methods.append(request.method)
        data = {"id": "sb-archive", "status": "running"}
        if request.url.path.endswith("/exec"):
            data = {"result": {"exit_code": 1, "stderr": URL}}
        return httpx.Response(200, json={"status": "success", "data": data})

    with Client(
        api_key="offline",
        base_url="https://api.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        with pytest.raises(CreateOSError) as caught:
            client.create_sandbox(
                CreateSandboxRequest(source=ArchiveSource(URL))
            )
    assert URL not in str(caught.value)
    assert methods == ["POST", "POST", "DELETE"]


@pytest.mark.parametrize("kind", ["zip", "tar", "tar.gz"])
def test_effective_archive_script_extracts_and_rejects_bad_entries(
    tmp_path, kind
):
    from createos._archive_source import _ARCHIVE_SCRIPT

    scope = {}
    exec(_ARCHIVE_SCRIPT.rsplit("\ntry:\n    main()", 1)[0], scope)
    download = tmp_path / "archive"

    def fixture(name, link=False):
        (tmp_path / "expanded.tar").unlink(missing_ok=True)
        if kind == "zip":
            with zipfile.ZipFile(download, "w") as archive:
                archive.writestr(name, b"content")
        else:
            with tarfile.open(
                download, "w:gz" if kind == "tar.gz" else "w"
            ) as archive:
                entry = tarfile.TarInfo(name)
                entry.size = 7
                if link:
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = "outside"
                archive.addfile(entry, io.BytesIO(b"content"))

    fixture("wrapper/readme.txt")
    destination = tmp_path / "out"
    destination.mkdir()
    scope["extract_archive"](download, tmp_path, destination, 1)
    assert (destination / "readme.txt").read_text() == "content"
    fixture("../outside")
    with pytest.raises(ValueError):
        scope["extract_archive"](download, tmp_path, destination, 1)
    if kind != "zip":
        fixture("link", True)
        with pytest.raises(ValueError):
            scope["extract_archive"](download, tmp_path, destination, 0)
    fixture("large")
    scope["MAX_EXPANDED"] = 1
    with pytest.raises(ValueError):
        scope["extract_archive"](download, tmp_path, destination, 0)


@pytest.mark.parametrize(
    "revision", ["feature/nested", "v1", "commit", "tag", "+plus"]
)
def test_effective_git_script_checks_out_revision_detached(tmp_path, revision):
    import subprocess

    from createos._git_source import _CLONE_SCRIPT

    remote = tmp_path / "remote"

    def git(*args):
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    git("init", "--quiet", str(remote))
    (remote / "readme").write_text("revision fixture")
    git("-C", str(remote), "add", "readme")
    git(
        "-C",
        str(remote),
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.test",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "--quiet",
        "-m",
        "fixture",
    )
    git("-C", str(remote), "branch", "feature/nested")
    git("-C", str(remote), "branch", "tag")
    git("-C", str(remote), "branch", "+plus")
    git("-C", str(remote), "tag", "v1")
    sha = git("-C", str(remote), "rev-parse", "HEAD")
    workspace = tmp_path / "workspace"
    script = _CLONE_SCRIPT.replace("/workspace", str(workspace))
    result = subprocess.run(
        [
            "sh",
            "-c",
            script,
            "git-revision",
            remote.as_uri(),
            "1",
            sha if revision == "commit" else revision,
        ],
        input="x-access-token\n\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert git("-C", str(workspace / "repo"), "rev-parse", "HEAD") == sha
    assert (
        subprocess.run(
            [
                "git",
                "-C",
                str(workspace / "repo"),
                "symbolic-ref",
                "-q",
                "HEAD",
            ],
            capture_output=True,
            check=False,
        ).returncode
        != 0
    )


def test_revision_request_argument_and_preflight():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        data = (
            {"id": "sb-revision", "status": "running"}
            if not request.url.path.endswith("/exec")
            else {"result": {"exit_code": 0}}
        )
        return httpx.Response(200, json={"status": "success", "data": data})

    with Client(
        api_key="offline",
        base_url="https://api.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        box = client.create_sandbox(
            CreateSandboxRequest(
                source=GitSource(
                    "https://example.test/repo.git", revision="feature/nested"
                )
            )
        )
        assert box.workdir == "/workspace/repo"
        assert calls[-1]["args"][-1] == "feature/nested"
        assert "source" not in calls[0]
        before = len(calls)
        with pytest.raises(ValueError):
            client.create_sandbox(
                CreateSandboxRequest(
                    source=GitSource(
                        "https://example.test/repo.git", revision="-bad"
                    )
                )
            )
        with pytest.raises(ValueError):
            client.create_sandbox(
                CreateSandboxRequest(
                    snapshot_id="snap-existing", source=ArchiveSource(URL)
                )
            )
        assert len(calls) == before
