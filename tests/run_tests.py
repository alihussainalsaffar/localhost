#!/usr/bin/env python3
"""Integration test suite for the localhost HTTP server.

Usage:
    cargo build --release
    python3 tests/run_tests.py [path-to-binary]

The script starts the server with config/default.conf, runs every check
against it and reports a summary. It only uses the Python standard library.
"""
import http.client
import os
import socket
import subprocess
import sys
import time
import urllib.request

HOST = "127.0.0.1"
PORT = 8080
PORT2 = 8081

passed = 0
failed = []


def check(name, condition, detail=""):
    global passed
    if condition:
        passed += 1
        print(f"  ok    {name}")
    else:
        failed.append(name)
        print(f"  FAIL  {name}  {detail}")


def request(method, path, body=None, headers=None, port=PORT, host_header=None):
    connection = http.client.HTTPConnection(HOST, port, timeout=5)
    headers = dict(headers or {})
    if host_header:
        headers["Host"] = host_header
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response, data


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "target/release/localhost"
    server = subprocess.Popen(
        [binary, "config/default.conf"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(0.6)
    try:
        run_all()
    finally:
        server.terminate()
        server.wait()

    print(f"\n{passed} passed, {len(failed)} failed")
    if failed:
        for name in failed:
            print(f"  - {name}")
        sys.exit(1)


def run_all():
    print("[static files]")
    response, data = request("GET", "/")
    check("GET / serves the index file", response.status == 200 and b"localhost" in data)
    check("content-type is html", "text/html" in response.getheader("Content-Type", ""))
    response, data = request("GET", "/style.css")
    check("GET css with the right mime", response.status == 200
          and response.getheader("Content-Type") == "text/css")
    response, data = request("GET", "/", port=PORT2)
    check("second port serves the same site", response.status == 200 and b"localhost" in data)

    print("[error handling]")
    response, data = request("GET", "/definitely-not-here")
    check("404 for a missing page", response.status == 404)
    check("custom 404 page is used", b"wrong turn" in data)
    response, data = request("GET", "/%2e%2e/secret")
    check("403 for path traversal", response.status == 403)
    response, data = request("PUT", "/uploads/x")
    check("405 for a method not allowed", response.status == 405)
    check("405 carries an Allow header", "GET" in (response.getheader("Allow") or ""))
    response, data = request("POST", "/", body=b"x" * (1048576 + 1),
                             headers={"Content-Type": "text/plain"})
    check("413 for a body over the limit", response.status == 413)
    response, data = request("POST", "/", body=b"small body",
                             headers={"Content-Type": "text/plain"})
    check("POST under the limit is accepted", response.status == 200)

    print("[bad requests never kill the server]")
    raw = socket.create_connection((HOST, PORT), timeout=5)
    raw.sendall(b"THIS IS NOT HTTP\r\n\r\n")
    answer = raw.recv(4096)
    raw.close()
    check("malformed request answers 400", b"400" in answer.split(b"\r\n")[0])
    response, _ = request("GET", "/")
    check("server still alive afterwards", response.status == 200)

    print("[directory listing and defaults]")
    response, data = request("GET", "/files/")
    check("directory listing renders", response.status == 200 and b"readme.txt" in data)
    check("subdirectories are listed", b"notes/" in data)
    response, data = request("GET", "/files")
    check("directory redirects to a trailing slash",
          response.status == 301 and response.getheader("Location") == "/files/")
    response, data = request("GET", "/files/notes/todo.txt")
    check("nested files are served", response.status == 200 and b"server is done" in data)

    print("[redirections]")
    response, data = request("GET", "/old")
    check("configured redirect answers 301",
          response.status == 301 and response.getheader("Location") == "/about.html")

    print("[uploads: post, get back, delete]")
    payload = os.urandom(4096)
    boundary = "PyTestBoundary42"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="blob.bin"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    response, data = request("POST", "/uploads/", body=body,
                             headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    check("multipart upload answers 201", response.status == 201)
    response, data = request("GET", "/uploads/blob.bin")
    check("uploaded file comes back intact", response.status == 200 and data == payload)
    response, data = request("DELETE", "/uploads/blob.bin")
    check("DELETE removes the file", response.status == 200)
    response, data = request("GET", "/uploads/blob.bin")
    check("deleted file is now 404", response.status == 404)
    response, data = request("DELETE", "/uploads/blob.bin")
    check("DELETE on a missing file is 404", response.status == 404)

    print("[cookies and sessions]")
    response, data = request("GET", "/session")
    cookie = response.getheader("Set-Cookie", "")
    check("first visit sets a session cookie", cookie.startswith("SID="))
    sid = cookie.split(";")[0]
    response, data = request("GET", "/session", headers={"Cookie": sid})
    check("session counts visits", b"<b>2</b>" in data)
    response, data = request("GET", "/session", headers={"Cookie": sid})
    check("session persists across requests", b"<b>3</b>" in data)

    print("[cgi]")
    response, data = request("GET", "/cgi/hello.py?name=auditor")
    check("cgi GET runs the script", response.status == 200 and b"Hello, auditor!" in data)
    response, data = request("POST", "/cgi/hello.py", body=b"cgi body here",
                             headers={"Content-Type": "text/plain"})
    check("cgi POST receives the body (unchunked)", b"cgi body here" in data)

    # Chunked request straight through a raw socket.
    raw = socket.create_connection((HOST, PORT), timeout=5)
    raw.sendall(
        b"POST /cgi/hello.py HTTP/1.1\r\nHost: localhost\r\n"
        b"Transfer-Encoding: chunked\r\nContent-Type: text/plain\r\n\r\n"
        b"7\r\nchunked\r\n6\r\n-body!\r\n0\r\n\r\n"
    )
    time.sleep(0.5)
    answer = raw.recv(65536)
    raw.close()
    check("cgi POST receives a chunked body", b"chunked-body!" in answer)
    response, data = request("GET", "/cgi/time.py")
    check("second cgi script works, cwd is the script dir",
          response.status == 200 and b"cgi" in data)

    print("[virtual hosts]")
    response, data = request("GET", "/", host_header="test.com")
    check("Host: test.com routes to the vhost", b"Virtual host" in data)
    response, data = request("GET", "/", host_header="unknown.example")
    check("unknown Host falls back to the default server", b"localhost" in data)

    print("[keep-alive]")
    raw = socket.create_connection((HOST, PORT), timeout=5)
    raw.sendall(b"GET /about.html HTTP/1.1\r\nHost: localhost\r\n\r\n")
    first = read_response(raw)
    raw.sendall(b"GET /style.css HTTP/1.1\r\nHost: localhost\r\n\r\n")
    second = read_response(raw)
    raw.close()
    check("two requests on one connection", b"200" in first[:16] and b"200" in second[:16])

    print("[availability under load]")
    ok = 0
    total = 300
    start = time.time()
    for _ in range(total):
        try:
            response, _ = request("GET", "/about.html")
            if response.status == 200:
                ok += 1
        except OSError:
            pass
    elapsed = time.time() - start
    rate = ok / total * 100
    check(f"availability {rate:.1f}% over {total} requests "
          f"({total / elapsed:.0f} req/s)", rate >= 99.5)


def read_response(sock):
    """Read exactly one keep-alive response (headers + content-length body)."""
    data = b""
    while b"\r\n\r\n" not in data:
        data += sock.recv(4096)
    head, rest = data.split(b"\r\n\r\n", 1)
    length = 0
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":")[1])
    while len(rest) < length:
        rest += sock.recv(4096)
    return data


if __name__ == "__main__":
    main()
