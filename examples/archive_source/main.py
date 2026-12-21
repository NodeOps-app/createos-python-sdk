"""Create a sandbox from an HTTPS source archive."""

from __future__ import annotations

import os

from createos import (
    ArchiveSource,
    Client,
    CreateSandboxRequest,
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
                    os.getenv("ARCHIVE_STRIP_COMPONENTS", "0")
                ),
            ),
        )
    )
    try:
        result = sandbox.run_command(RunCommandRequest(command="pwd"))
        if result.result.exit_code or result.result.error_message:
            raise RuntimeError("Archive inspection failed")
        print("Archive ready in /workspace/repo")
    finally:
        sandbox.destroy()
