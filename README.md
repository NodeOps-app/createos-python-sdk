# CreateOS Python SDK

Launch an isolated cloud sandbox, run real commands, stream output, move files,
open a preview URL, and tear everything down from Python.

## Your first sandbox

```sh
pip install createos-sandbox
```

Python 3.10 or newer is required.
The distribution is named `createos-sandbox`; Python code imports `createos`.

```python
from createos import Client, CreateSandboxRequest, RunCommandRequest


with Client(api_key="your-api-key") as client:
    sandbox = client.create_sandbox(
        CreateSandboxRequest(
            name="hello-python",
            shape="s-4vcpu-4gb",
            rootfs="devbox:1",
        )
    )
    try:
        response = sandbox.run_command(
            RunCommandRequest(
                command="sh",
                arguments=[
                    "-c",
                    'printf "Python says hello from $(uname -m)\\n"',
                ],
            )
        )
        print(response.result.standard_output, end="")
    finally:
        sandbox.destroy()
```

```text
Python says hello from x86_64
```

Do not commit a real API key to source control; inject it through your
application's secret manager. You can configure the endpoint, default request
timeout, and retry policy when constructing the client:

```python
from createos import Client, RetryOptions


client = Client(
    api_key=api_key,
    base_url="http://localhost:8080",
    timeout=30,
    retry=RetryOptions(max_retries=3, base_delay=0.25, max_delay=10),
)
```

Timeout and retry delays are in seconds.

As an alternative, `Client()` reads `CREATEOS_API_KEY` and
`CREATEOS_SANDBOX_BASE_URL`. Explicit constructor arguments take precedence.

## Organize sandboxes with labels

```python
from createos import CreateSandboxRequest, ListSandboxesOptions

sandbox = client.create_sandbox(
    CreateSandboxRequest(
        shape="s-1vcpu-1gb",
        rootfs="alpine:3.20",
        labels={"team": "backend", "environment": "test"},
    )
)
matches = client.list_sandboxes(
    ListSandboxesOptions(labels={"team": "backend"})
)
sandbox.set_labels({"environment": "production"})
```

List filters use AND semantics. `set_labels()` merges the supplied keys into
the existing label map.

## Limit sandbox lifetime

```python
sandbox = client.create_sandbox(
    CreateSandboxRequest(
        shape="s-1vcpu-1gb",
        rootfs="devbox:1",
        timeout_minutes=10,
        sigterm_before_expiry=True,
    )
)
print(sandbox.data.expires_at)
```

`timeout_minutes` accepts 2–1440 whole minutes and starts when the sandbox first
reaches `running`. Activity and pause/resume do not extend the deadline.
`sigterm_before_expiry` requests a best-effort warning to managed workloads
during the final minute and requires `timeout_minutes`.

## Capture and restore snapshots

```python
snapshot = sandbox.create_snapshot(
    CreateSnapshotRequest(type=SnapshotType.DISK, name="configured-workspace")
)
snapshot = client.snapshots.get(snapshot.id)  # poll until READY
restored = client.create_sandbox(CreateSandboxRequest(snapshot_id=snapshot.id))
```

Disk snapshots capture the filesystem. Full snapshots also retain memory and
must be restored with their captured CPU, memory, and disk sizes. Snapshot
capture requires a running source sandbox with no attached external disks.
Each account may retain up to five snapshots across both types.

## Checkpoint a directory

Checkpoints keep local file history inside one running sandbox. Stop
writers before create or restore; processes are not paused automatically.

```python
from createos import CreateCheckpointRequest

checkpoint = sandbox.checkpoints.create(
    CreateCheckpointRequest(
        path="/workspace/project", name="before-update"
    )
)
checkpoints = sandbox.checkpoints.list()
restored = sandbox.checkpoints.restore(checkpoint.id)
sandbox.checkpoints.delete(checkpoint.id)
```

Restore always uses the checkpoint's original path. Checkpoints remain on the
sandbox disk and disappear with it. See the
[runnable example](examples/checkpoints/).

## Delegate access to one sandbox

The owner can create one token for a sandbox. Creation and rotation return the
plaintext token once; inspection returns only a redacted hint.

```python
created = sandbox.create_access_token()
worker = sandbox.with_access_token(created.token)
result = worker.run_command(RunCommandRequest(command="echo", arguments=["hello"]))
print(result.result.standard_output)

metadata = sandbox.get_access_token()
print(metadata.token_hint)
replacement = sandbox.rotate_access_token()
# Give replacement.token to the worker instead of the old token.
sandbox.disable_access_token()
```

Use the owner's handle to manage tokens. A delegated handle can operate its
bound sandbox, including commands, files, processes, computer use, pause,
resume, and destroy; it cannot manage tokens or account resources. Creating
another enabled token returns HTTP 409; rotation requires an existing token.
Disabling is idempotent. Revocation is immediate in the home region and
propagates asynchronously to other regions.

## Documentation

- [CreateOS Sandbox overview](https://createos.sh/docs/Sandbox/Overview)
  explains the sandbox model, lifecycle, networking, storage, and isolation.
- [CreateOS Sandbox documentation](https://createos.sh/docs) contains the REST
  API reference and product guides.
- [`CLAUDE.md`](CLAUDE.md) is the agent guide: repository conventions plus the
  generated cross-repo mesh block.
- [Runnable examples](#examples) demonstrate complete SDK workflows.
- The public Python API is typed and documented with Python docstrings.
- [Contributing guide](CONTRIBUTING.md) documents development checks and commit
  conventions.

### SDKs

- [TypeScript](https://github.com/NodeOps-app/createos-sandbox-sdk)
- [Go](https://github.com/NodeOps-app/createos-go-sdk)
- [Python](https://github.com/NodeOps-app/createos-python-sdk)
- [C#](https://github.com/NodeOps-app/createos-csharp-sdk)
- [Java](https://github.com/NodeOps-app/createos-java-sdk)
- [Rust](https://github.com/NodeOps-app/createos-rust-sdk)

## Stream output as it happens

Long-running commands do not need to disappear behind a buffered HTTP call:

```python
import sys

from createos import ExecStreamEventType, RunCommandRequest


request = RunCommandRequest(
    command="sh",
    arguments=[
        "-c",
        'for n in 1 2 3; do echo "step $n"; sleep 1; done',
    ],
)

with sandbox.stream_command(request) as stream:
    for event in stream:
        if event.type is ExecStreamEventType.STDOUT:
            print(event.data, end="")
        elif event.type is ExecStreamEventType.STDERR:
            print(event.data, end="", file=sys.stderr)
        elif event.type is ExecStreamEventType.EXIT:
            print(f"exit code: {event.exit_code}")
```

Stopping early is safe: leaving the `with` block closes the response body and
releases the underlying HTTP connection.

## Move files without shell escaping

```python
sandbox.files.upload(
    "/workspace/config.json",
    b'{"mode":"production"}',
)

with sandbox.files.download("/workspace/config.json") as download:
    contents = download.read()
```

`upload()` also accepts a binary file-like object, allowing large files to be
transferred without reading them all into memory first.

For large transfers, override the timeout for that operation without changing
the client's default timeout:

```python
from createos import RequestOptions


transfer_options = RequestOptions(timeout=30 * 60)
sandbox.files.upload(
    "/workspace/archive.tar",
    source,
    options=transfer_options,
)
with sandbox.files.download(
    "/workspace/archive.tar",
    options=transfer_options,
) as download:
    consume(download)
```

The timeout applies to connection-pool waits and to each connect, read, and write
operation. For downloads, the configured read timeout remains active until the
body reaches EOF or the stream is closed. Uploads are not retried because an
arbitrary file-like object may not be safe to replay after a partial write.

## Keep a process alive after disconnecting

Managed processes are resources rather than fragile terminal sessions. Start
one, reconnect from its output sequence, send input or signals, and wait for
either the leader or its complete process tree:

```python
from createos import (
    ManagedProcessCreateRequest,
    ManagedProcessWaitOptions,
    ManagedProcessWaitScope,
)


process = sandbox.processes.create(
    ManagedProcessCreateRequest(
        command="sh",
        arguments=["-c", "sleep 1; echo managed process finished"],
    )
)

finished = sandbox.processes.wait(
    process.process_id,
    ManagedProcessWaitOptions(
        scope=ManagedProcessWaitScope.TREE,
        wait_timeout=30,
    ),
)
```

## Turn a service into a URL

Create a sandbox with ingress enabled, wait for the server to listen, then ask
the instance for its public URL:

```python
from createos import CreateSandboxRequest, ManagedProcessCreateRequest


sandbox = client.create_sandbox(
    CreateSandboxRequest(
        shape="s-4vcpu-4gb",
        rootfs="devbox:1",
        ingress_enabled=True,
    )
)

sandbox.processes.create(
    ManagedProcessCreateRequest(
        command="python3",
        arguments=[
            "-m",
            "http.server",
            "8080",
            "--bind",
            "0.0.0.0",
        ],
    )
)

sandbox.wait_for_port(8080, host="127.0.0.1", timeout=15)
print(sandbox.preview_url(8080))
```

## Everything is already connected

Account-level services are initialized by `Client`:

```python
templates = client.templates
networks = client.networks
disks = client.disks

custom_templates = templates.list()
print(
    f"{len(custom_templates)} templates ready; "
    f"networks={type(networks).__name__} disks={type(disks).__name__}"
)
```

Instance-level services are initialized when a sandbox handle is created or
retrieved:

```python
sandbox.files
sandbox.processes
sandbox.computer.mouse
sandbox.computer.keyboard
sandbox.computer.windows
sandbox.computer.screens
```

## Connect sandboxes on a private network

Create an overlay network, attach a running sandbox, and inspect the resulting
membership. Cleanup runs in reverse order, so the sandbox detaches before the
network is deleted:

```python
from createos import NetworkCreateRequest


network = client.networks.create(NetworkCreateRequest(name="agent-mesh"))
try:
    sandbox.attach_network(network.id)
    try:
        connected = client.networks.get(network.id)
        for member in connected.members:
            print(
                f"sandbox={member.sandbox_id} "
                f"private-ip={member.ip_address} "
                f"status={member.status}"
            )
    finally:
        sandbox.detach_network(network.id)
finally:
    client.networks.delete(network.id)
```

## Lifecycle reads like the domain

```python
sandbox.pause().wait_until_paused()

clone = sandbox.fork()
try:
    sandbox.resume().wait_until_running()
finally:
    clone.destroy()

sandbox.destroy()
```

The `SandboxInstance` handle safely caches the latest server projection.
Lifecycle mutations and `refresh()` update it, while `id`, `name`, `status`,
`ip_address`, and `data` provide safe reads.

## Build reusable templates

Build a sandbox root filesystem from a Dockerfile, follow its build logs, and
wait until the template is ready before creating a sandbox from its ID. See the
[custom template example](examples/custom_template/README.md) for the complete
workflow and cleanup.

## Automate a desktop

The desktop root filesystem supports screenshots, mouse and keyboard control,
clipboard access, and temporary noVNC connections. The
[desktop example](examples/desktop/README.md) exercises these operations.

## Errors stay inspectable

```python
from createos import APIError, OperationTimeout


try:
    sandbox.wait_until_running()
except APIError as error:
    print(
        f"HTTP {error.status_code}, code={error.code}, "
        f"request={error.request_id}"
    )
except OperationTimeout:
    # A lifecycle or readiness wait exhausted its budget.
    pass
```

GET, HEAD, PUT, and DELETE requests are retried for transient network failures
and retryable server responses. HTTP 429 and 503 are retried for every method.
Configure the client with `RetryOptions`, or disable retries for one request
with `RequestOptions(disable_retry=True)`.

## Create from a Git repository

Pass a Git source to the create request. The SDK clones into `/workspace/repo`
before returning the handle, excludes source settings from the create API body,
and attempts sandbox destruction if cloning fails. Both API and clone URLs must
use HTTPS. The root filesystem must include Git and CA certificates (`devbox:1`
does). Credentials are supplied only through clone-command stdin; raw clone
errors are withheld.

```python
from createos import CreateSandboxRequest, GitSource

sandbox = client.create_sandbox(CreateSandboxRequest(
    shape="s-1vcpu-1gb", rootfs="devbox:1",
    source=GitSource(
        url="https://github.com/your-org/private-repo.git",
        username="x-access-token", password=os.environ["GIT_ACCESS_TOKEN"], depth=1,
    ),
))
try:
    # The repository is ready at /workspace/repo.
    pass
finally:
    sandbox.destroy()
```

Requires the upcoming `0.2.0` SDK release; until it is published, use the source
checkout. See the [runnable example](examples/private_git_repository/README.md) for setup, credential handling, and
cleanup. Omit credentials for public HTTPS repositories.

## Examples

Runnable examples live under [`examples/`](examples/):

- [Clone a private Git repository](examples/private_git_repository/README.md)
- [Hello world](examples/hello_world/README.md)
- [HTTP execution server](examples/execution_server/README.md)
- [Command streaming](examples/command_streaming/README.md)
- [Files and snapshots](examples/files_and_snapshots/README.md)
- [Reusable snapshots](examples/reusable_snapshots/README.md)
- [Ingress preview](examples/ingress_preview/README.md)
- [Private overlay network](examples/network/README.md)
- [Custom template](examples/custom_template/README.md)
- [Managed process lifecycle](examples/managed_process/README.md)
- [Desktop and noVNC](examples/desktop/README.md)

Together these examples cover command execution, file transfer, streaming,
ingress, snapshots, networking, templates, managed processes, and desktop use.

## Development

Create a virtual environment and install the development dependencies:

```sh
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Run the same checks used while developing the SDK:

```sh
.venv/bin/ruff format --check src tests examples
.venv/bin/ruff check src tests examples
.venv/bin/mypy src/createos --ignore-missing-imports
.venv/bin/pytest --cov=createos --cov-fail-under=70
```

The project follows the
[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html).
Formatting, import ordering, public docstrings, and static analysis are enforced
through the project configuration.

GitHub Actions runs these quality checks, tests Python 3.10 through 3.14, builds
both package distributions, and verifies that the generated wheel imports.

Commits follow Conventional Commits. See
[CONTRIBUTING.md](CONTRIBUTING.md) for accepted types, examples, and the checks
to run before opening a pull request.

## Package layout

```text
src/createos/client.py      client configuration and account-level operations
src/createos/instance.py    stateful sandbox lifecycle and command operations
src/createos/services.py    files, processes, desktop, templates, disks, networks, snapshots
src/createos/models.py      public requests, responses, options, and enums
src/createos/_transport.py  HTTP, authentication, retries, and JSend handling
src/createos/_streams.py    NDJSON, SSE, command, process, and binary streams
examples/                   runnable Python programs
tests/                      mocked API contract tests
```

## About CreateOS

[CreateOS](https://createos.sh) is an execution and governance platform for AI
agents and applications. Learn more about isolated Firecracker-based workloads
on the [CreateOS Sandbox product page](https://createos.sh/products/sandbox).

## License

This SDK is available under the [MIT License](LICENSE).

Sandboxes created from a Git source default commands, streams, and managed
processes to `/workspace/repo`. A per-command absolute working directory
overrides this default for that call. The default belongs to the SDK handle,
is preserved by delegated handles and forks, and is not restored when connecting
to an existing sandbox by ID. File-transfer paths keep their existing behavior.


## Archive sources and Git revisions (0.2.0)

Create from an HTTPS TAR, tar.gz/tgz, or ZIP archive with `ArchiveSource`.
Signed URL query parameters are supported; the URL travels only through command
stdin. Archive images require Python 3 and CA certificates (`devbox:1` includes
both). Extraction defaults to no component stripping; set `strip_components`
(Python) or `StripComponents` (Go) from 0 to 32 explicitly. The SDK rejects
archive traversal, absolute paths, links, and special files. Limits are 100 MiB
downloaded, 512 MiB expanded, and 10,000 entries.

Git sources accept an optional revision selecting a branch, tag, or full commit
ID. Revision checkouts use detached HEAD and retain the requested shallow depth.
Set `GIT_REVISION` in the private Git example. Successful archive and Git handles
default commands to `/workspace/repo`; initialization failures trigger cleanup.
Source settings stay SDK-only. These versions are prepared, not published.
