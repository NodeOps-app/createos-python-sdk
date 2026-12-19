"""Handle directory defaults and SDK-only command overrides."""

import json
import subprocess

import httpx
import pytest

from createos import Client, CreateSandboxRequest, GitSource, RunCommandRequest
from createos.models import ExecOptions, ManagedProcessCreateRequest


def test_directory_defaults_and_overrides():
    calls = []

    def handler(request):
        body = json.loads(request.content or b"{}")
        calls.append(body)
        if request.url.params.get("stream") == "true":
            return httpx.Response(
                200,
                text='{"exit_code":0}\n',
                headers={"content-type": "application/x-ndjson"},
            )
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "id": "sb-directory",
                    "status": "running",
                    "result": {"exit_code": 0},
                },
            },
        )

    with Client(
        api_key="offline",
        base_url="https://api.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        box = client.create_sandbox(
            CreateSandboxRequest(
                source=GitSource(url="https://github.com/team/repo.git")
            )
        )
        assert box.workdir == "/workspace/repo"
        assert "createos-cwd" not in calls[-1]["args"]
        request = RunCommandRequest(
            command="printf", arguments=["%s", "literal ; $(value)"]
        )
        box.run_command(
            request,
            ExecOptions(
                standard_input="input", environment_variables={"TEST": "value"}
            ),
        )
        assert calls[-1]["args"][3:] == [
            "/workspace/repo",
            "printf",
            "%s",
            "literal ; $(value)",
        ]
        assert calls[-1]["stdin"] == "input" and calls[-1]["env"] == {
            "TEST": "value"
        }
        assert "cwd" not in calls[-1]
        assert request.command == "printf" and len(request.arguments) == 2
        box.run_command(request, ExecOptions(cwd="/tmp"))
        assert calls[-1]["args"][3] == "/tmp"
        with box.stream_command(request) as stream:
            assert list(stream)[0].type.value == "exit"
        assert calls[-1]["args"][3] == "/workspace/repo"
        box.processes.create(ManagedProcessCreateRequest(command="pwd"))
        assert calls[-1]["cwd"] == "/workspace/repo"
        box.processes.create(
            ManagedProcessCreateRequest(command="pwd", working_directory="/tmp")
        )
        assert calls[-1]["cwd"] == "/tmp"
        assert box.with_access_token("offline-delegated").workdir == box.workdir
        plain = client.get_sandbox(box.id)
        assert plain.workdir is None
        plain.run_command(request)
        assert calls[-1]["cmd"] == "printf"
        for cwd in ["", "relative", "/bad\0path"]:
            with pytest.raises(ValueError, match="absolute path"):
                box.run_command(request, ExecOptions(cwd=cwd))


@pytest.mark.parametrize("streaming", [False, True])
def test_directory_wrapper_resolves_symlink_parent_physically(
    tmp_path, streaming
):
    lexical = tmp_path / "lexical"
    lexical.mkdir()
    physical = tmp_path / "physical"
    target = physical / "child"
    target.mkdir(parents=True)
    link = lexical / "link"
    link.symlink_to(target, target_is_directory=True)
    executed = []

    def handler(request):
        body = json.loads(request.content or b"{}")
        result = subprocess.run(
            [body["cmd"], *body["args"]],
            capture_output=True,
            text=True,
            check=False,
        )
        executed.append(result)
        if streaming:
            return httpx.Response(
                200,
                text='{"exit_code":0}\n',
                headers={"content-type": "application/x-ndjson"},
            )
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": {
                        "exit_code": result.returncode,
                        "stdout": result.stdout,
                    }
                },
            },
        )

    from createos.instance import SandboxInstance
    from createos.models import Sandbox, SandboxStatus

    with Client(
        api_key="offline",
        base_url="https://api.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        box = SandboxInstance(
            client._transport,
            Sandbox(id="sb-directory", status=SandboxStatus.RUNNING),
        )
        request = RunCommandRequest(command="pwd", arguments=["-P"])
        options = ExecOptions(cwd=str(link) + "/..")
        if streaming:
            with box.stream_command(request, options) as stream:
                list(stream)
        else:
            box.run_command(request, options)
    assert executed[0].returncode == 0
    assert executed[0].stdout.strip() == str(physical.resolve())
