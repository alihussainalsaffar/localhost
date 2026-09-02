# localhost

An HTTP/1.1 server written in Rust — **one process, one thread, one epoll
instance**. No `tokio`, no `nix`: only the standard library plus the `libc`
crate for the `epoll` system calls.

> The server targets Linux (epoll). On Windows, run it inside WSL.

## Documentation

| File | What is in it |
| ---- | ------------- |
| [HOW_TO_RUN.md](HOW_TO_RUN.md) | Prerequisites, build, run, test, manual checks, troubleshooting |
| [AUDIT.md](AUDIT.md) | Every audit question with the command that answers it |
| [SUBJECT.md](SUBJECT.md) | The project subject, and where each requirement is implemented |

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

```
main.rs      read the config file, report broken blocks, start the loop
config.rs    tokenize and validate server / route blocks
server.rs    the one epoll instance: accept, read, parse, write, time out
http.rs      request parsing (Content-Length + chunked) and response building
handlers.rs  virtual hosts, routes, files, listings, uploads, sessions, errors
cgi.rs       fork an interpreter, feed it the body, parse what it prints
```

- All sockets (listeners and clients) are **non-blocking** and registered in
  a single **epoll** instance. Every read and write happens only after epoll
  reports readiness, at most one read and one write per event per client.
- `epoll_wait` runs with a 1 s tick that also drives **timeouts**: idle
  connections are dropped after 15 s, and clients with a half-sent request
  receive a `408 Request Timeout` first — queued through epoll like any other
  write, so nothing ever bypasses the event loop.
- Request handling is wrapped in `catch_unwind`, so even a bug in a handler
  answers `500` instead of crashing the server.
- HTTP/1.1 **keep-alive** is honoured, **pipelined** requests are answered
  from the buffer without waiting for another read event, and both
  **Content-Length** and **chunked** request bodies are decoded.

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

The longest matching route prefix wins. `#` comments are accepted.

Configuration errors are **reported and skipped**, never fatal:

- the same port listed twice inside one `server` block;
- the same `host:port` claimed by two blocks that no `server_name` tells apart;
- a route with neither a `root` nor a `redirect`;
- an unknown directive, or a port that cannot be bound.

Every other server keeps running. `config/broken.conf` demonstrates all of it.

Ready-made configs: [single.conf](config/single.conf) (one server, one port),
[ports.conf](config/ports.conf) (three servers, three ports),
[vhosts.conf](config/vhosts.conf) (two hostnames on one port),
[broken.conf](config/broken.conf) (error recovery).

## Features

- **GET / POST / DELETE**, plus `HEAD` wherever `GET` is allowed; correct
  status codes and an `Allow` header on 405
- Custom error pages for 400, 403, 404, 405, 413 and 500, with built-in
  fallbacks (also for 408, 411, 501, 505) if a page is missing
- File **uploads**: browser `multipart/form-data` forms or raw bodies;
  uploaded files can be fetched back byte-identical and deleted
- **Cookies & sessions**: every client gets a `SID` cookie; `/session`
  demonstrates per-session visit counting. The server-side store is
  time-expired and hard-capped, so anonymous traffic costs no memory
- **CGI** (Python demo included): body on stdin with EOF as terminator,
  `PATH_INFO` set to the script's full path, runs in the script's directory,
  works with chunked and unchunked bodies, 8 s timeout, `Status:` and
  arbitrary CGI headers honoured
- Directory listings, index files, trailing-slash redirects
- Path-traversal protection (403), per-server body-size limits (413)
- `Date`, `Server`, `Content-Length`, `Content-Type` and `Connection` on
  every response

## Tests

```console
cargo test                     # 27 unit tests (config, http, cgi, handlers)
cargo build --release
python3 tests/run_tests.py     # 57 end-to-end checks against a live server
```

The integration suite covers: static serving and MIME types, both ports,
`HEAD`, every custom error page, path traversal, 405/413/400, per-server body
limits, server survival after malformed requests, listings, redirects, the
upload round trip and DELETE, cookies and sessions, CGI (GET, POST, chunked
POST, cwd), virtual hosts via the `Host` header, keep-alive, pipelining,
`Connection: close`, availability under concurrent load, and a second server
instance proving a broken configuration still serves its valid blocks.

For stress, memory and hanging-connection checks:

```console
./target/release/localhost config/default.conf &
siege -b 127.0.0.1:8080/about.html
python3 tests/stress.py 30 64   # if siege is not installed
```

Availability stays at 100% and resident memory is flat at roughly 3 MiB — the
single-threaded loop never blocks on any client, and every connection's
buffers are dropped with it.
