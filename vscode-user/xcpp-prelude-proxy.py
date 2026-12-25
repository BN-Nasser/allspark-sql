#!/usr/bin/env python3
"""Proxy in front of xeus-cling: prepends the user's C++ prelude file to
every cell execution, so lines he defines run in every new cell."""
import hashlib, hmac, json, subprocess, sys, threading, time, uuid
import zmq

DELIM = b"<IDS|MSG>"

def sign(key, parts):
    if not key:
        return b""
    h = hmac.new(key.encode(), digestmod=hashlib.sha256)
    for p in parts:
        h.update(p)
    return h.hexdigest().encode()

def maybe_prepend(frames, key, prelude_path):
    try:
        i = frames.index(DELIM)
        header = json.loads(frames[i + 2])
        if header.get("msg_type") != "execute_request":
            return frames
        content = json.loads(frames[i + 5])
        code = content.get("code", "")
        try:
            prelude = open(prelude_path).read().strip()
        except OSError:
            prelude = ""
        if not prelude or code.lstrip().startswith(prelude.splitlines()[0]):
            return frames
        content["code"] = prelude + "\n" + code
        frames = list(frames)
        frames[i + 5] = json.dumps(content).encode()
        frames[i + 1] = sign(key, frames[i + 2:i + 6])
        return frames
    except Exception:
        return frames

def pump(src, dst, key=None, prelude_path=None):
    while True:
        frames = src.recv_multipart()
        if prelude_path:
            frames = maybe_prepend(frames, key, prelude_path)
        dst.send_multipart(frames)

def main():
    conn_path, prelude_path = sys.argv[1], sys.argv[2]
    conn = json.load(open(conn_path))
    key = conn.get("key", "")
    ip = conn.get("ip", "127.0.0.1")
    # Inner kernel gets its own connection file/ports, same key.
    inner = dict(conn)
    ctx = zmq.Context()
    inner_socks = {}
    for name, sock_type in [("shell", zmq.DEALER), ("control", zmq.DEALER),
                            ("stdin", zmq.DEALER), ("iopub", zmq.SUB),
                            ("hb", zmq.REQ)]:
        s = ctx.socket(sock_type)
        port = s.bind_to_random_port(f"tcp://{ip}")
        inner[name + "_port"] = port
        inner_socks[name] = s
    inner_socks["iopub"].setsockopt(zmq.SUBSCRIBE, b"")
    inner_path = "/tmp/datalab-inner-connection.json"
    json.dump(inner, open(inner_path, "w"))
    proc = subprocess.Popen(["/opt/conda/envs/cling/bin/xcpp", "-f", inner_path])
    # Frontend-facing sockets on the editor's ports.
    front = {}
    for name, sock_type in [("shell", zmq.ROUTER), ("control", zmq.ROUTER),
                            ("stdin", zmq.ROUTER), ("iopub", zmq.PUB),
                            ("hb", zmq.REP)]:
        s = ctx.socket(sock_type)
        s.bind(f"tcp://{ip}:{conn[name + '_port']}")
        front[name] = s
    threads = [
        threading.Thread(target=pump, args=(front["shell"], inner_socks["shell"], key, prelude_path), daemon=True),
        threading.Thread(target=pump, args=(inner_socks["shell"], front["shell"]), daemon=True),
        threading.Thread(target=pump, args=(front["control"], inner_socks["control"]), daemon=True),
        threading.Thread(target=pump, args=(inner_socks["control"], front["control"]), daemon=True),
        threading.Thread(target=pump, args=(front["stdin"], inner_socks["stdin"]), daemon=True),
        threading.Thread(target=pump, args=(inner_socks["stdin"], front["stdin"]), daemon=True),
        threading.Thread(target=pump, args=(inner_socks["iopub"], front["iopub"]), daemon=True),
    ]
    def hb():
        while True:
            msg = front["hb"].recv_multipart()
            inner_socks["hb"].send_multipart(msg)
            front["hb"].send_multipart(inner_socks["hb"].recv_multipart())
    threads.append(threading.Thread(target=hb, daemon=True))
    for t in threads:
        t.start()
    proc.wait()

if __name__ == "__main__":
    main()
