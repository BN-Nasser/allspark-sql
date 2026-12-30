#!/usr/bin/env python3
"""Proxy in front of xeus-cpp: prepends the user's C++ prelude file to
every cell execution, so lines he defines run in every new cell."""
import glob, hashlib, hmac, json, queue, re, socket, subprocess, sys, threading, time, uuid
import zmq

DELIM = b"<IDS|MSG>"
SESSION_PRELUDE = ""  # per-notebook: lives only in this kernel session
STDIN_FRONT = None
STDIN_KEY = ""
STDIN_REPLIES = queue.Queue()
STDIN_IDENTITY = None  # learned from the first input_reply
DECLARED = set()  # variable names already declared in this kernel session
OLD_REQ_IDS = set()  # input_request ids already answered (stale replies)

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
        go = handle_go(code, prelude_path)
        if go is not None:
            content["code"] = go
            frames = list(frames)
            frames[i + 5] = json.dumps(content).encode()
            frames[i + 1] = sign(key, frames[i + 2:i + 6])
            return frames
        if "#include <Eigen/" in code and "EIGEN_DONT_VECTORIZE" not in code:
            code = "#define EIGEN_DONT_VECTORIZE\n" + code
        if "#include <spdlog/" in code and "FMT_CONSTEVAL" not in code:
            code = "#define FMT_CONSTEVAL\n#define SPDLOG_HEADER_ONLY\n" + code
        code = auto_scope(handle_cin(code, frames, header))
        content["code"] = code
        prelude = prelude_for_cell(SESSION_PRELUDE)
        if not prelude or code.lstrip().startswith(prelude.splitlines()[0]):
            frames = list(frames)
            frames[i + 5] = json.dumps(content).encode()
            frames[i + 1] = sign(key, frames[i + 2:i + 6])
            return frames
        content["code"] = prelude + "\n" + code
        frames = list(frames)
        frames[i + 5] = json.dumps(content).encode()
        frames[i + 1] = sign(key, frames[i + 2:i + 6])
        return frames
    except Exception:
        return frames

_NOT_TYPES = {
    "alignof", "assert", "break", "case", "catch", "class", "co_await",
    "co_return", "co_yield", "continue", "default", "delete", "do", "else",
    "enum", "explicit", "for", "friend", "goto", "if", "namespace", "new",
    "operator", "private", "protected", "public", "return", "sizeof",
    "static_assert", "struct", "switch", "template", "throw", "try",
    "typedef", "typeid", "typename", "union", "using", "virtual", "while",
}
# A declaration may start at the beginning of a cell/line or right after
# a statement/block boundary on the SAME line: the exhaustive TYPES cell
# is one line (`int i; float f; ... bool b;`), and anchoring to line
# starts recorded only `i`, so the next cell's `bool b;` redefined b.
# The type may be builtin, qualified (Eigen::Matrix2d, std::string), a
# template, or a user/typedef name (`myint x;`).
_DECL_RE = re.compile(
    r"(?m)(?:^|(?<=[;{}]))[ \t]*"
    r"(?:(?:const|constexpr|static|extern|mutable|volatile|register|"
    r"thread_local|inline|unsigned|signed|long|short)\s+)*"
    r"([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)(?![A-Za-z0-9_])"
    r"(?:\s*<[^;{}]*>)?(?:\s+const)?"
    r"(?=\s*(?:[*&]+\s*(?:const\s+)?[A-Za-z_]\w*|[A-Za-z_]\w*|\[\s*[A-Za-z_]|\(\s*\*))")

def _clean_code(code):
    # Blank strings/chars/comments/preprocessor lines (keeping newlines
    # and positions) so their ';'/'{' cannot fake statement boundaries.
    def blank(m):
        return "".join("\n" if ch == "\n" else " " for ch in m.group(0))
    return re.sub(
        r'(?ms)R"([A-Za-z_]\w*)\(.*?\)\1"|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
        r"|//[^\n]*|/\*.*?\*/|^[ \t]*#[^\n]*",
        blank, code)

def _statement_text(clean, start):
    """Text from `start` to the ';' ending this statement (depth-aware,
    so commas/semicolons inside (), [] and {} initializers don't split)."""
    depth = {"(": 0, "[": 0, "{": 0}
    pairs = {")": "(", "]": "[", "}": "{"}
    for i in range(start, len(clean)):
        ch = clean[i]
        if ch in depth:
            depth[ch] += 1
        elif ch in pairs:
            depth[pairs[ch]] = max(0, depth[pairs[ch]] - 1)
        elif ch == ";" and not any(depth.values()):
            return clean[start:i]
    return clean[start:]

def _declarator_names(rest):
    """Names from a declarator list: `x = 1, *p = &x, arr[3]` -> x,p,arr;
    structured bindings `[a, b] = ...` -> a,b. Empty if not a declaration."""
    rest = rest.strip()
    if rest.startswith("["):
        end = rest.find("]")
        if end < 0:
            return set()
        return set(re.findall(r"[A-Za-z_]\w*", rest[1:end]))
    chunks, depth, cur = [], {"(": 0, "[": 0, "{": 0}, ""
    pairs = {")": "(", "]": "[", "}": "{"}
    for ch in rest:
        if ch in depth:
            depth[ch] += 1
        elif ch in pairs:
            depth[pairs[ch]] = max(0, depth[pairs[ch]] - 1)
        if ch == "," and not any(depth.values()):
            chunks.append(cur); cur = ""
        else:
            cur += ch
    chunks.append(cur)
    names = set()
    for chunk in chunks:
        m = re.match(r"\s*(?:[*&]+\s*(?:const\s+|volatile\s+|restrict\s+)?)*"
                     r"\(?\s*(?:[*&]+\s*)?([A-Za-z_]\w*)", chunk)
        if not m or m.group(1) in _NOT_TYPES:
            return set()
        tail = chunk[m.end():].lstrip()
        # After the name only an initializer/array/function tail may
        # follow; `a * b + c;` is an expression, not a declaration.
        if tail and tail[0] not in "=({[:)":
            return set()
        names.add(m.group(1))
    return names

def declared_names(code):
    clean = _clean_code(code)
    # Only top-level declarations persist in the kernel session;
    # declarations inside blocks/functions/classes are already scoped.
    brace_depth, depth = [], 0
    for ch in clean:
        brace_depth.append(depth)
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
    names = set()
    for m in _DECL_RE.finditer(clean):
        if brace_depth[m.start()] or m.group(1).split("::")[0] in _NOT_TYPES:
            continue
        names |= _declarator_names(_statement_text(clean, m.end()))
    return names

def _has_top_level_defs(code):
    # The injected cin helper lambda is not a user definition.
    lines, skip = [], False
    for l in code.splitlines():
        if "__datalab_input_" in l or "__DatalabInput_" in l:
            skip = True
        if not skip:
            lines.append(l)
        if skip and l.strip() == "};":
            skip = False
    code = "\n".join(lines)
    return bool(re.search(r"(?m)^[ \t]*(?:class|struct|enum|namespace|template)\b", code)
                or re.search(r"(?m)^[ \t]*[\w:<>,&* ]+?\b(?!if\b|for\b|while\b|switch\b|catch\b|constexpr\b|else\b|return\b)"
                             r"[A-Za-z_]\w*\s*\([^;{}]*\)\s*\{", code))

def _split_statements(line):
    """Split one line into top-level statements, so a mixed line like
    `using namespace std; int x;` can hoist/strip only the right part.
    Semicolons inside (), [] or {} (for-headers, lambdas, the cin
    helper struct) do not split."""
    if line.lstrip().startswith("#"):
        return [line]
    clean = _clean_code(line)
    parts, depth, start = [], {"(": 0, "[": 0, "{": 0}, 0
    pairs = {")": "(", "]": "[", "}": "{"}
    for i, ch in enumerate(clean):
        if ch in depth:
            depth[ch] += 1
        elif ch in pairs:
            depth[pairs[ch]] = max(0, depth[pairs[ch]] - 1)
        elif ch == ";" and not any(depth.values()):
            parts.append(line[start:i + 1]); start = i + 1
    if line[start:].strip():
        parts.append(line[start:])
    return parts or [line]

_HOIST_RE = re.compile(r"\s*(#|using\s+(namespace\s+)?[\w:]+;|typedef\b)")

def auto_scope(code):
    """Re-running a cell must never die with 'redefinition': if the cell
    re-declares a variable from an earlier run, run it inside a block
    scope so its declarations shadow the old ones. First runs stay
    unscoped, so variables still persist across cells."""
    names = declared_names(code)
    if not names:
        return code
    if not (names & DECLARED) or _has_top_level_defs(code):
        DECLARED.update(names)
        return code
    hoisted, body = [], []
    for line in code.splitlines():
        for stmt in _split_statements(line):
            (hoisted if _HOIST_RE.match(stmt) else body).append(stmt)
    return "\n".join(hoisted + ["{"] + body + ["}"])

def prelude_for_cell(prelude):
    # The %go body already ran once when saved; only its includes/using/
    # defines may repeat in later cells, never its variable declarations.
    keep = []
    for line in prelude.splitlines():
        for stmt in _split_statements(line):
            if declared_names(stmt) and not _HOIST_RE.match(stmt):
                continue
            keep.append(stmt)
    return "\n".join(keep).strip()

def clean_prompt(raw):
    text = (raw.replace("\\n", "\n").replace("\\t", " ")
               .replace("\\r", "").replace('\\"', '"').replace("\\\\", "\\"))
    return text.strip()


def _printf(text):
    esc = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return '#include <cstdio>\nstd::printf("' + esc + '");'

def handle_go(code, prelude_path):
    """%go commands: set/add/show/stop/del N. Returns code to execute, or None."""
    lines = code.splitlines()
    first = lines[0].strip()
    if not lines or not (first.startswith("%go") and (len(first) == 3 or first[3] in " \t")):
        return None
    arg = first[3:].strip()
    body = "\n".join(lines[1:]).strip()
    current = SESSION_PRELUDE
    if arg == "show":
        if not current:
            return _printf("[go] nothing saved\n")
        numbered = "\n".join(f"{n}. {l}" for n, l in enumerate(current.splitlines(), 1))
        return _printf("[go] running in every cell:\n" + numbered + "\n")
    if arg in ("stop", "clear"):
        globals()["SESSION_PRELUDE"] = ""
        return _printf("[go] stopped\n")
    if arg.startswith("del"):
        parts = arg.split()
        cur = current.splitlines()
        if len(parts) == 2 and parts[1].isdigit() and 1 <= int(parts[1]) <= len(cur):
            removed = cur.pop(int(parts[1]) - 1)
            globals()["SESSION_PRELUDE"] = "\n".join(cur)
            return _printf(f"[go] removed: {removed}\n")
        return _printf("[go] usage: %go del <number> (see %go show)\n")
    if arg == "add":
        new = (current + "\n" + body).strip()
    elif arg == "":
        new = body
    else:
        return _printf("[go] usage: %go | %go add | %go show | %go del N | %go stop\n")
    globals()["SESSION_PRELUDE"] = new
    DECLARED.update(declared_names(body))
    numbered = "\n".join(f"{n}. {l}" for n, l in enumerate(new.splitlines(), 1))
    return body + "\n" + _printf("[go] saved, runs in every cell:\n" + numbered + "\n")


def handle_cin(code, frames, header):
    """xeus-cpp has no stdin: prompt via Jupyter input_request ourselves,
    then feed the answers to std::cin through an istringstream."""
    if STDIN_FRONT is None or not re.search(r"\bcin\s*>>|\bgetline\s*\(\s*(?:std::)?cin\s*,", code):
        return code
    last_cin = max(m.start() for m in re.finditer(r"\bcin\s*>>|\bgetline\s*\(\s*(?:std::)?cin\s*,", code))
    prompts = [m.group(1) for m in re.finditer(r'(?:std::)?cout\s*<<\s*"((?:\\.|[^"\\])*)"', code) if m.start() < last_cin]
    count = sum(stmt.count(">>") for stmt in code.split(";") if re.search(r"\bcin\s*>>", stmt))
    count += len(re.findall(r"\bgetline\s*\(\s*(?:std::)?cin\s*,", code))
    # Literal-bound loop around a single cin: prompt once per iteration.
    loop = re.search(r"for\s*\([^;]*;\s*\w+\s*<\s*(\d+)\s*;", code)
    loop_n = int(loop.group(1)) if loop and count == 1 else 1
    count *= loop_n
    values = []
    # Drop any stale replies from an earlier cancelled cell.
    while True:
        try:
            STDIN_REPLIES.get_nowait()
        except queue.Empty:
            break
    identity = frames[:frames.index(DELIM)]
    for n in range(count):
        prompt = clean_prompt(prompts[min(n, len(prompts)-1)]) if prompts else ""
        req_header = {
            "msg_id": uuid.uuid4().hex, "username": "kernel",
            "session": header.get("session", ""), "msg_type": "input_request",
            "version": "5.3",
        }
        parts = [json.dumps(req_header).encode(), json.dumps(header).encode(),
                 b"{}", json.dumps({"prompt": prompt, "password": False}).encode()]
        # Route to the client's stdin peer. Its identity differs by
        # client: jupyter_client uses the session id on every channel,
        # VS Code may use the shell identity. The stdin ROUTER is
        # MANDATORY, so an unroutable identity raises instead of
        # silently dropping the request (run #51 timeout); fall back
        # to the next candidate. Once a reply arrives we learn the
        # real stdin identity and use only it afterwards.
        candidates = []
        for cand in (STDIN_IDENTITY, identity, [header.get("session", "").encode()]):
            if cand and cand not in candidates:
                candidates.append(cand)
        sent = False
        for _ in range(50):
            for cand in candidates:
                try:
                    STDIN_FRONT.send_multipart(cand + [DELIM, sign(STDIN_KEY, parts)] + parts)
                    sent = True
                    break
                except Exception:
                    continue
            if sent:
                break
            time.sleep(0.1)
        if not sent:
            return '#include <cstdio>\nstd::printf("[cin] cancelled\\n");'
        print(f"[datalab-proxy] cin prompt {n + 1}/{count}: {prompt!r}", file=sys.stderr, flush=True)
        reply = None
        wait_deadline = time.time() + 120
        while time.time() < wait_deadline:
            try:
                parent_id, value = STDIN_REPLIES.get(timeout=max(0, wait_deadline - time.time()))
            except queue.Empty:
                break
            # Discard only replies known to belong to earlier requests;
            # some clients parent replies to a different message id.
            if parent_id in OLD_REQ_IDS:
                print(f"[datalab-proxy] discarding stale reply parent={parent_id}", file=sys.stderr, flush=True)
                continue
            reply = value
            break
        OLD_REQ_IDS.add(req_header["msg_id"])
        print(f"[datalab-proxy] cin reply {n + 1}/{count}: {reply!r}", file=sys.stderr, flush=True)
        if reply is None:
            return '#include <cstdio>\nstd::printf("[cin] cancelled\\n");'
        # Grace-drain duplicates of this request (no-parent clients).
        deadline = time.time() + 0.25
        while time.time() < deadline:
            try:
                STDIN_REPLIES.get(timeout=max(0, deadline - time.time()))
            except queue.Empty:
                break
        if reply == "":
            return '#include <cstdio>\nstd::printf("[cin] cancelled\\n");'
        values.append(reply)
    # Each input box owns its whole answer: joining answers into one
    # stream let a multi-word name ("mohamed nasser") leak into the
    # next extraction and break numeric parsing (age became 0).
    # Rewrite standalone cin statements so every target receives its
    # own answer: strings get it verbatim, other types parse it alone.
    answers = [v.strip() for v in values]
    loop_answers = answers if loop_n > 1 else None
    stmt_re = re.compile(r"(?m)(^|(?<=[;{}])[ \t]*)(?:(?:std::)?cin\s*((?:>>\s*[^;>\n]+)+)|(?:std::)?getline\s*\(\s*(?:std::)?cin\s*,\s*([^);]+)\));")
    used = [0]

    def cpp_str(text):
        esc = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return 'std::string("' + esc + '")'

    helper_name = '__datalab_input_' + uuid.uuid4().hex[:8]
    type_name = '__DatalabInput_' + helper_name.rsplit('_', 1)[1]

    def repl(m):
        if m.group(3):
            targets = [m.group(3).strip()]
        else:
            targets = [t.strip() for t in m.group(2).split(">>") if t.strip()]
        out = []
        for target in targets:
            used[0] += 1
            out.append(f"{helper_name}({target});")
        return m.group(1) + " ".join(out)

    rewritten = stmt_re.sub(repl, code)
    if used[0] * loop_n != count or re.search(r"\bcin\s*>>|\bgetline\s*\(\s*(?:std::)?cin\s*,", rewritten):
        joined = " ".join(answers).replace("\\", "\\\\").replace('"', '\\"')
        return ('#include <sstream>\n#include <iostream>\n'
                'std::cin.rdbuf((new std::istringstream("' + joined + '"))->rdbuf());\n' + code)
    # Functor struct (not generic lambda, which hangs clang-repl, and
    # not if-constexpr outside a template, whose discarded branch is
    # still type-checked). Single typedef line so auto_scope hoists it
    # out of the re-run block scope; unique name avoids redefinition.
    embedded = ", ".join(cpp_str(a) for a in answers)
    header = (
        '#include <sstream>\n#include <string>\n#include <vector>\n'
        'typedef struct ' + type_name + ' { mutable std::vector<std::string> __answers; mutable int __i; '
        'void operator()(std::string& __t) const { __t = __answers[__i++ % (int)__answers.size()]; } '
        'void operator()(bool& __t) const { const std::string __a = __answers[__i++ % (int)__answers.size()]; __t = (__a == "true" || __a == "1" || __a == "yes"); } '
        'template <typename __T> void operator()(__T& __t) const { std::istringstream __ss(__answers[__i++ % (int)__answers.size()]); __ss >> __t; } '
        '} ' + type_name + ';\n'
        + type_name + ' ' + helper_name + '{{' + embedded + '}, 0};\n')
    return header + rewritten


def pump(src, dst, key=None, prelude_path=None, stdin_front=False, control_front=False):
    while True:
        frames = src.recv_multipart()
        if control_front:
            try:
                i = frames.index(DELIM)
                if json.loads(frames[i + 2]).get("msg_type") in ("interrupt_request", "shutdown_request"):
                    STDIN_REPLIES.put(("", ""))
            except Exception:
                pass
        if stdin_front:
            try:
                i = frames.index(DELIM)
                if json.loads(frames[i + 2]).get("msg_type") == "input_reply":
                    globals()["STDIN_IDENTITY"] = frames[:i]
                    parent = json.loads(frames[i + 3]) if frames[i + 3] else {}
                    STDIN_REPLIES.put((parent.get("msg_id", ""),
                                       json.loads(frames[i + 5]).get("value", "")))
                    continue
            except Exception:
                pass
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
        # Inner kernel binds these ports; the proxy connects to them.
        probe = socket.socket()
        probe.bind((ip, 0))
        port = probe.getsockname()[1]
        probe.close()
        inner[name + "_port"] = port
        s = ctx.socket(sock_type)
        s.connect(f"tcp://{ip}:{port}")
        inner_socks[name] = s
    inner_socks["iopub"].setsockopt(zmq.SUBSCRIBE, b"")
    inner_path = "/tmp/datalab-inner-connection.json"
    json.dump(inner, open(inner_path, "w"))
    inc = sorted(glob.glob("/opt/conda/envs/cling/lib/gcc/x86_64-conda-linux-gnu/*/include/c++"))[-1]
    proc = subprocess.Popen(["/opt/conda/envs/cling/bin/xcpp", "-f", inner_path, "-std=c++23",
                             "-nostdinc++", "-I" + inc, "-I" + inc + "/x86_64-conda-linux-gnu"])
    # Frontend-facing sockets on the editor's ports.
    front = {}
    for name, sock_type in [("shell", zmq.ROUTER), ("control", zmq.ROUTER),
                            ("stdin", zmq.ROUTER), ("iopub", zmq.PUB),
                            ("hb", zmq.REP)]:
        s = ctx.socket(sock_type)
        if name == "stdin":
            s.setsockopt(zmq.ROUTER_MANDATORY, 1)
        s.bind(f"tcp://{ip}:{conn[name + '_port']}")
        front[name] = s
    globals()["STDIN_FRONT"] = front["stdin"]
    globals()["STDIN_KEY"] = key
    threads = [
        threading.Thread(target=pump, args=(front["shell"], inner_socks["shell"], key, prelude_path), daemon=True),
        threading.Thread(target=pump, args=(inner_socks["shell"], front["shell"]), daemon=True),
        threading.Thread(target=pump, args=(front["control"], inner_socks["control"]), kwargs={"control_front": True}, daemon=True),
        threading.Thread(target=pump, args=(inner_socks["control"], front["control"]), daemon=True),
        threading.Thread(target=pump, args=(front["stdin"], inner_socks["stdin"]), kwargs={"stdin_front": True}, daemon=True),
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
