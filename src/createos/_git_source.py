"""SDK-side Git initialization; credentials are never create-request data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

from .models import ExecOptions, GitSource, RequestOptions, RunCommandRequest

if TYPE_CHECKING:
    from .instance import SandboxInstance


@dataclass(frozen=True, slots=True)
class PreparedGitSource:
    """Validated, copied settings used for one initialization."""

    url: str
    username: str
    password: str = field(repr=False)
    depth: int
    revision: str | None


def prepare_git_source(source: GitSource, base_url: str) -> PreparedGitSource:
    """Validate source settings before creating a sandbox."""
    if not isinstance(source, GitSource):
        raise ValueError("source must be a GitSource")
    if urlsplit(base_url).scheme != "https":
        raise ValueError("Git sources require an HTTPS CreateOS API URL")
    if (
        source.type != "git"
        or not isinstance(source.url, str)
        or any(
            character.isspace() or ord(character) < 32 or ord(character) == 127
            for character in source.url
        )
    ):
        raise ValueError("Invalid Git source type or URL")
    try:
        parsed = urlsplit(source.url)
        host = parsed.hostname
    except ValueError:
        raise ValueError("Invalid Git source URL") from None
    if (
        parsed.scheme != "https"
        or not host
        or "@" in parsed.netloc
        or any(character in source.url for character in "?#")
    ):
        raise ValueError(
            "Git sources require HTTPS without credentials, query, or fragment"
        )
    path = parsed.path
    if host == "github.com":
        parts = path.removeprefix("/").split("/")
        if (
            len(parts) != 2
            or parts[0].startswith(".")
            or not _git_name(parts[0])
            or not _git_name(parts[1].removesuffix(".git"))
        ):
            raise ValueError("Invalid GitHub repository URL")
        if not path.endswith(".git"):
            path += ".git"
    username = (
        source.username if source.username is not None else "x-access-token"
    )
    password = source.password if source.password is not None else ""
    if (
        not isinstance(username, str)
        or not username
        or not isinstance(password, str)
        or any(character in username + password for character in "\r\n\x00")
        or (source.username is not None and not password)
    ):
        raise ValueError(
            "Git credentials must be single-line; username requires a password"
        )
    if (
        isinstance(source.depth, bool)
        or not isinstance(source.depth, int)
        or not 1 <= source.depth <= 2147483647
    ):
        raise ValueError("Git depth must be a positive 32-bit integer")
    if source.revision is not None:
        validate_revision(source.revision)
    return PreparedGitSource(
        urlunsplit(parsed._replace(path=path)),
        username,
        password,
        source.depth,
        source.revision,
    )


def _git_name(value: str) -> bool:
    return value not in ("", ".", "..") and all(
        character.isascii() and (character.isalnum() or character in "_.-")
        for character in value
    )


_CLONE_SCRIPT = r"""set -eu
umask 077
command -v git >/dev/null
IFS= read -r CREATEOS_GIT_USERNAME
IFS= read -r CREATEOS_GIT_PASSWORD
export CREATEOS_GIT_USERNAME CREATEOS_GIT_PASSWORD
helper_dir=$(mktemp -d)
trap 'rm -rf "$helper_dir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cat > "$helper_dir/askpass" <<'ASKPASS'
#!/bin/sh
case "$1" in
  'Username for '*) printf '%s\n' "$CREATEOS_GIT_USERNAME" ;;
  'Password for '*) printf '%s\n' "$CREATEOS_GIT_PASSWORD" ;;
  *) exit 1 ;;
esac
ASKPASS
chmod 700 "$helper_dir/askpass"
unset GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS GIT_DIR GIT_WORK_TREE GIT_TEMPLATE_DIR
unset GIT_TRACE GIT_TRACE_PACKET GIT_TRACE_CURL GIT_CURL_VERBOSE
export GIT_ASKPASS="$helper_dir/askpass" GIT_TERMINAL_PROMPT=0 LC_ALL=C
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
mkdir -p /workspace
if [ -z "${3-}" ]; then
  git -c credential.helper= -c http.followRedirects=false clone --depth="$2" -- "$1" /workspace/repo
else
  mkdir /workspace/repo
  git -C /workspace/repo init --quiet
  git -C /workspace/repo remote add origin "$1"
  case "$3" in
    HEAD|refs/*)
      git -C /workspace/repo -c credential.helper= -c http.followRedirects=false fetch --depth="$2" --no-tags origin "$3"
      ;;
    *)
      is_commit=0
      case "$3" in
        *[!0-9a-fA-F]*) ;;
        *) case "${#3}" in 40|64) is_commit=1 ;; esac ;;
      esac
      if [ "$is_commit" = 1 ]; then
        git -C /workspace/repo -c credential.helper= -c http.followRedirects=false fetch --depth="$2" --no-tags origin "$3"
      else
        git -C /workspace/repo -c credential.helper= -c http.followRedirects=false fetch --depth="$2" --no-tags origin "refs/heads/$3" ||
          git -C /workspace/repo -c credential.helper= -c http.followRedirects=false fetch --depth="$2" --no-tags origin "refs/tags/$3"
      fi
      ;;
  esac
  git -C /workspace/repo checkout --quiet --detach FETCH_HEAD
fi
unset CREATEOS_GIT_USERNAME CREATEOS_GIT_PASSWORD
"""  # noqa: E501


def initialize_git_source(
    sandbox: SandboxInstance,
    source: PreparedGitSource,
    options: RequestOptions | None,
) -> None:
    """Clone once, without exposing command output through SDK errors."""
    response = sandbox.run_command(
        RunCommandRequest(
            command="sh",
            arguments=[
                "-c",
                _CLONE_SCRIPT,
                "createos-git-source",
                source.url,
                str(source.depth),
                *([source.revision] if source.revision is not None else []),
            ],
            standard_input=source.username + "\n" + source.password + "\n",
        ),
        ExecOptions(
            headers=dict(options.headers) if options else {},
            timeout=(options.timeout if options else None) or 180.0,
            disable_retry=True,
        ),
    )
    if response.result.exit_code != 0 or response.result.error_message:
        raise RuntimeError("Git clone failed")


def validate_revision(value: str) -> None:
    """Reject revision syntax that Git interprets as expressions or options."""
    if (
        not isinstance(value, str)
        or not value
        or value == "@"
        or value.startswith(("-", "/"))
        or value.endswith(("/", "."))
        or ".." in value
        or "@{" in value
        or any(ord(c) <= 32 or ord(c) == 127 or c in "~^:?*[\\" for c in value)
        or any(
            not part or part.startswith(".") or part.endswith(".lock")
            for part in value.split("/")
        )
    ):
        raise ValueError("Invalid Git revision")
