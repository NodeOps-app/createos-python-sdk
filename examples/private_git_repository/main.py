"""Create a sandbox from a private GitHub source and clean up afterward."""

import os

from createos import (
    Client,
    CreateSandboxRequest,
    ExecOptions,
    GitSource,
    RunCommandRequest,
)


def main() -> None:
    """Clone through source configuration, then inspect the checkout."""
    with Client(api_key=os.environ["CREATEOS_API_KEY"]) as client:
        sandbox = client.create_sandbox(
            CreateSandboxRequest(
                shape="s-1vcpu-1gb",
                rootfs="devbox:1",
                timeout_minutes=10,
                source=GitSource(
                    url=os.environ["GIT_REPO_URL"],
                    username="x-access-token",
                    password=os.environ["GIT_ACCESS_TOKEN"],
                    depth=1,
                    revision=os.getenv("GIT_REVISION"),
                ),
            )
        )
        print(f"created: {sandbox.id}")
        try:
            location = sandbox.run_command(
                RunCommandRequest(command="pwd"), ExecOptions(cwd="/tmp")
            )
            if (
                location.result.exit_code
                or location.result.error_message
                or location.result.standard_output.strip() != "/tmp"
            ):
                raise RuntimeError("Working directory override failed")
            result = sandbox.run_command(
                RunCommandRequest(
                    command="git",
                    arguments=["status", "--short"],
                )
            )
            if result.result.exit_code or result.result.error_message:
                raise RuntimeError("Repository inspection failed")
            print("Private repository cloned into /workspace/repo")
            # Run build or analysis commands here without the token.
        finally:
            sandbox.destroy()


if __name__ == "__main__":
    main()
