# Archive source

Set `CREATEOS_API_KEY` and `ARCHIVE_URL` (HTTPS TAR/ZIP; signed queries allowed).
Optional `ARCHIVE_STRIP_COMPONENTS` defaults to 0. Run from the SDK checkout:
`python examples/archive_source/main.py`. Uses devbox:1 (Python3 and CA installed),
a ten-minute lifetime, and always destroys the returned sandbox.
