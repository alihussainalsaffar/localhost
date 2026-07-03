# localhost

An HTTP/1.1 server written in Rust — **one process, one thread, one epoll
instance**. No `tokio`, no `nix`: only the standard library plus the `libc`
crate for the `epoll` system calls.

> The server targets Linux (epoll). On Windows, run it inside WSL.

## Run

```console
cargo build --release
./target/release/localhost                      # uses config/default.conf
./target/release/localhost config/broken.conf   # demo of config-error recovery
```

Then open <http://127.0.0.1:8080/> in a browser: the demo site links to every
feature (static pages, directory listing, uploads, sessions, CGI, redirects,
custom error pages).

## Architecture

- All sockets (listeners and clients) are **non-blocking** and registered in
  a single **epoll** instance. Every read and write happens only after epoll
  reports readiness, at most one read/one write per event per client.
- `epoll_wait` runs with a 1 s tick that also drives **timeouts**: idle
  connections are dropped after 15 s, and clients with a half-sent request
  receive a `408 Request Timeout` first — the server can never hang on a
  slow client.
- Request handling is wrapped in `catch_unwind`, so even a bug in a handler
  answers `500` instead of crashing the server.
- HTTP/1.1 **keep-alive** is honoured; both **Content-Length** and
  **chunked** request bodies are decoded.

## Configuration

See [config/default.conf](config/default.conf). Supported per server:
`host`, one or more `port`s, `server_name` (virtual hosts on a shared port —
the first server for a host:port is the default), `error_page <code> <file>`,
`client_max_body_size <bytes>`, and `route <prefix> { ... }` blocks with:

| Directive | Meaning |
| --------- | ------- |
| `root <dir>` | filesystem directory the route maps to |
| `index <file>` | default file when the URL is a directory |
| `methods GET POST DELETE` | accepted methods (others answer 405 + `Allow`) |
| `redirect <url>` | 301 redirection |
| `cgi <.ext> <interpreter>` | run matching files through a CGI interpreter |
| `directory_listing on` | HTML listing when no index file applies |
| `upload on` | accept `POST` uploads (multipart or raw body) |

A `server` block with an error (for example the **same port configured
twice**) is reported and skipped without stopping the valid servers. A port
that cannot be bound is also skipped with a message.

## Features

- **GET / POST / DELETE**, correct status codes, `Allow` on 405
- Default error pages for 400, 403, 404, 405, 408, 413, 500 + custom pages
- File **uploads**: browser `multipart/form-data` forms or raw bodies;
  uploaded files can be fetched back byte-identical and deleted
- **Cookies & sessions**: every client gets a `SID` cookie backed by a
  server-side store; `/session` demonstrates per-session visit counting
- **CGI** (Python demo included): body on stdin with EOF as terminator,
  `PATH_INFO` set to the script's full path, runs in the script's directory,
  works with chunked and unchunked bodies, 8 s timeout, `Status:` and
  arbitrary CGI headers honoured
- Directory listings, index files, trailing-slash redirects
- Path-traversal protection (403), body-size limits (413)

## Tests

```console
cargo test                     # 20 unit tests (config, http, cgi, handlers)
cargo build --release
python3 tests/run_tests.py     # 34 end-to-end checks against a live server
```

The integration suite covers: static serving and MIME types, both ports,
custom error pages, traversal, 405/413/400, server survival after malformed
requests, listings, redirects, upload round-trip and DELETE, sessions, CGI
(GET, POST, chunked POST, cwd), virtual hosts via the `Host` header,
keep-alive, and availability under load (100% over 300 requests).

For a heavier stress test:

```console
siege -b 127.0.0.1:8080
```

Availability stays at 100% — the single-threaded loop never blocks on any
client, and memory use is flat (no leaks: every connection's buffers are
dropped with it).
