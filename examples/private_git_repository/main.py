"""Clone a private GitHub repository using command-scoped credentials."""

import os
import re
from urllib.parse import urlsplit

from createos import (
    Client,
    CreateSandboxRequest,
    ExecOptions,
    RunCommandRequest,
)

CLONE_SCRIPT = r"""set -eu
umask 077
IFS= read -r GIT_ACCESS_TOKEN
export GIT_ACCESS_TOKEN
helper=$(mktemp)
trap 'rm -f "$helper"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cat > "$helper" <<'ASKPASS'
#!/bin/sh
case "$1" in
  *Username*) printf '%s\n' 'x-access-token' ;;
  *Password*) printf '%s\n' "$GIT_ACCESS_TOKEN" ;;
  *) exit 1 ;;
esac
ASKPASS
chmod 700 "$helper"
export GIT_ASKPASS="$helper" GIT_TERMINAL_PROMPT=0
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null LC_ALL=C
mkdir -p "$(dirname "$2")"
git -c credential.helper= -c http.followRedirects=false clone --depth=1 -- "$1" "$2"
unset GIT_ACCESS_TOKEN
"""  # noqa: E501


def repository_url(value: str) -> str:
    """Validate a credential-free GitHub HTTPS clone URL."""
    if not re.fullmatch(
        r"^https://github[.]com/[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_.-]+$",
        value,
    ):
        raise ValueError("GIT_REPO_URL must be a GitHub HTTPS repository URL")
    name = value.rsplit("/", 1)[1].removesuffix(".git")
    if name in ("", ".", ".."):
        raise ValueError("GIT_REPO_URL must name a GitHub repository")
    return value if value.endswith(".git") else value + ".git"


def main() -> None:
    """Create, clone with a temporary helper, and clean up the sandbox."""
    repo = repository_url(os.environ.get("GIT_REPO_URL", ""))
    token = os.environ.get("GIT_ACCESS_TOKEN", "")
    if not token or "\r" in token or "\n" in token:
        raise ValueError("GIT_ACCESS_TOKEN must be a single-line token")
    with Client(api_key=os.environ["CREATEOS_API_KEY"]) as client:
        if urlsplit(client.base_url).scheme != "https":
            raise ValueError("This example requires an HTTPS CreateOS API URL")
        sandbox = client.create_sandbox(
            CreateSandboxRequest(
                shape="s-1vcpu-1gb",
                rootfs="devbox:1",
                timeout_minutes=10,
                labels={"example": "private-git-repository"},
            )
        )
        try:
            options = ExecOptions(timeout=180.0, disable_retry=True)
            setup = sandbox.run_command(
                RunCommandRequest(
                    command="sh",
                    arguments=[
                        "-c",
                        "command -v git >/dev/null || (apt-get update -qq && "
                        "apt-get install -y --no-install-recommends "
                        "git ca-certificates -qq)",
                    ],
                ),
                options,
            )
            if setup.result.exit_code != 0 or setup.result.error_message:
                raise RuntimeError("Git prerequisite setup failed")
            cloned = sandbox.run_command(
                RunCommandRequest(
                    command="sh",
                    arguments=[
                        "-c",
                        CLONE_SCRIPT,
                        "private-git-clone",
                        repo,
                        "/workspace/repo",
                    ],
                    standard_input=token + "\n",
                ),
                options,
            )
            if cloned.result.exit_code != 0 or cloned.result.error_message:
                raise RuntimeError("Private clone failed")
            print("Private repository cloned into /workspace/repo")
            # Run build or analysis commands here without passing the token.
        finally:
            sandbox.destroy()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Suppress raw API error bodies and credentialed command output.
        raise SystemExit(
            "Private clone failed; check credentials, repository access, "
            "and sandbox connectivity"
        ) from None
