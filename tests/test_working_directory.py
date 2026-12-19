"""Handle directory defaults and SDK-only command overrides."""

import json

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
