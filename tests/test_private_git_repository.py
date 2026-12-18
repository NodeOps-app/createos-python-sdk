"""Offline tests for private Git clone credentials and cleanup."""

import importlib.util
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

_MODULE = Path(__file__).parents[1] / "examples/private_git_repository/main.py"
_SPEC = importlib.util.spec_from_file_location("private_git", _MODULE)
assert _SPEC and _SPEC.loader
example = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(example)


@pytest.mark.parametrize(
    "value",
    [
        "https://user:password@github.com/team/repo.git",
        "https://github.com.evil.test/team/repo",
        "http://github.com/team/repo",
        "https://github.com/team/repo?token=value",
        "https://github.com/team/repo#fragment",
        "https://github.com/team/..",
        "https://github.com/team/repo;echo",
        "https://github.com/team/repo\n",
    ],
)
def test_rejects_unsafe_urls(value):
    with pytest.raises(ValueError):
        example.repository_url(value)


def test_canonical_repository_url():
    for suffix in ("", ".git"):
        assert example.repository_url(
            "https://github.com/team/repo" + suffix
        ) == ("https://github.com/team/repo.git")


@pytest.mark.parametrize("clone_exit", [0, 1])
def test_scoped_stdin_and_sandbox_cleanup(monkeypatch, clone_exit):
    requests = []
    created = []
    destroyed = []
    token = "offline-test-value"

    class FakeSandbox:
        def run_command(self, request, options):
            requests.append(request)
            code = clone_exit if len(requests) == 2 else 0
            return SimpleNamespace(result=SimpleNamespace(exit_code=code))

        def destroy(self):
            destroyed.append(True)

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create_sandbox(self, request):
            created.append(request)
            return FakeSandbox()

    monkeypatch.setattr(example, "Client", FakeClient)
    monkeypatch.setenv("CREATEOS_API_KEY", "offline-createos-key")
    monkeypatch.setenv("GIT_REPO_URL", "https://github.com/team/repo")
    monkeypatch.setenv("GIT_ACCESS_TOKEN", token)
    if clone_exit:
        with pytest.raises(RuntimeError, match="Private clone failed"):
            example.main()
    else:
        example.main()
    assert destroyed == [True]
    assert created[0].timeout_minutes == 10
    assert token not in repr(created[0])
    assert requests[0].standard_input == ""
    assert requests[1].standard_input == token + "\n"
    assert token not in repr(requests[1].arguments)


@pytest.mark.parametrize("clone_exit", [0, 1])
def test_helper_cleanup(tmp_path, clone_exit):
    fake_git = tmp_path / "git"
    trace = tmp_path / "helper-path"
    fake_git.write_text("""#!/bin/sh
set -eu
if [ "$1" = '-C' ]; then
    test -z "${GIT_ACCESS_TOKEN+x}"
    exit 0
fi
test "$2" = 'credential.helper='
test "$4" = 'http.followRedirects=false'
test "$8" = 'https://github.com/team/repo.git'
test "$("$GIT_ASKPASS" 'Username:')" = 'x-access-token'
test "$("$GIT_ASKPASS" 'Password:')" = "$EXPECTED_TOKEN"
! grep -F "$EXPECTED_TOKEN" "$GIT_ASKPASS"
printf '%s' "$GIT_ASKPASS" > "$TRACE_FILE"
exit "$CLONE_EXIT"
""")
    fake_git.chmod(0o700)
    token = "offline-value-$-with-spaces"
    result = subprocess.run(
        [
            "sh",
            "-c",
            example.CLONE_SCRIPT,
            "clone-test",
            "https://github.com/team/repo.git",
            str(tmp_path / "repo"),
        ],
        input=token + "\n",
        text=True,
        capture_output=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "TMPDIR": str(tmp_path),
            "EXPECTED_TOKEN": token,
            "TRACE_FILE": str(trace),
            "CLONE_EXIT": str(clone_exit),
        },
    )
    assert result.returncode == clone_exit
    assert not Path(trace.read_text()).exists()
    assert token not in result.stdout + result.stderr
