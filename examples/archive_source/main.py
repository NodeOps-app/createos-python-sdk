"""Create a sandbox from an HTTPS source archive."""

from __future__ import annotations

import os

from createos import (
    ArchiveSource,
    Client,
    CreateSandboxRequest,
    ExecOptions,
    RunCommandRequest,
)

with Client(api_key=os.environ["CREATEOS_API_KEY"]) as client:
    sandbox = client.create_sandbox(
        CreateSandboxRequest(
            shape="s-1vcpu-1gb",
            rootfs="devbox:1",
            timeout_minutes=10,
            source=ArchiveSource(
                url=os.environ["ARCHIVE_URL"],
                strip_components=int(
                    os.getenv("ARCHIVE_STRIP_COMPONENTS", "1")
                ),
            ),
        )
    )
    print(f"created: {sandbox.id}")
    try:
        result = sandbox.run_command(RunCommandRequest(command="pwd"))
        if (
            result.result.exit_code
            or result.result.error_message
            or result.result.standard_output.strip() != "/workspace/repo"
        ):
            raise RuntimeError("Archive inspection failed")
        override = sandbox.run_command(
            RunCommandRequest(command="pwd"), ExecOptions(cwd="/tmp")
        )
        if (
            override.result.exit_code
            or override.result.error_message
            or override.result.standard_output.strip() != "/tmp"
        ):
            raise RuntimeError("Archive directory override failed")
        print("Archive ready in /workspace/repo")
    finally:
        sandbox.destroy()
        print(f"destroyed: {sandbox.id}")
