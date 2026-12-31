"""`gitd-web` against a real `gitd serve`, with a repository full of nasty names and contents.

usage: python3 -I tests/run.py WEB_BINARY GITD_BINARY [CASE ...]
The browser case is skipped without chromium, the swarm case without gitd-swarm on PATH.
"""
import hashlib, html.parser, http.client, json, os, pathlib, random, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.parse

EVIL = '"><script>alert(1)</script>'
OWN_SCRIPT = "/-/live.js"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def until(what, fn, secs=20):
    end = time.time() + secs
    while time.time() < end:
        if value := fn():
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class Page(html.parser.HTMLParser):
    """Fails on anything a repository could have smuggled in."""
    def __init__(self, text):
        super().__init__()
        self.links, self.parts = [], []
        self.feed(text)
        self.text = "".join(self.parts)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        assert tag not in ("iframe", "object", "embed", "form", "base", "style"), (tag, attrs)
        assert tag != "script" or a.get("src") == OWN_SCRIPT, attrs
        for name, value in attrs:
            assert not name.startswith("on") and name != "style", attrs
            if name in ("href", "src"):
                scheme = urllib.parse.urlsplit(value).scheme
                assert scheme in ("", "http", "https", "mailto"), attrs
        if tag in ("a", "link", "script", "img"):
            self.links.append(a.get("href") or a.get("src"))

    def handle_data(self, data):
        self.parts.append(data)


class World:
    def __init__(self, web, gitd, tmp):
        self.web, self.binary, self.tmp = web, gitd, tmp
        (tmp / "bin").mkdir()
        (tmp / "bin" / "gitd").symlink_to(gitd)
        (tmp / "bin" / "gitd-web").symlink_to(web)
        if swarm := shutil.which("gitd-swarm"):
            (tmp / "bin" / "gitd-swarm").symlink_to(swarm)
        self.root = tmp / "keeper"
        self.root.mkdir()
        self.port, self.at = free_port(), free_port()
        (self.root / "config").write_text(f"role = keeper\nnode = box\nlocal_port = {self.port}\ntailnet_port = {free_port()}\nmaintenance = off\n")
        self.env = {"PATH": f"{tmp / 'bin'}:/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp), "TMPDIR": str(tmp), "GIT_CONFIG_NOSYSTEM": "1", "GITD_ROOT": str(self.root),
                    "LC_ALL": "C.UTF-8", **{f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "Ada"), ("EMAIL", "a@example.com"))}}
        self.children = []
        self.gitd("init", "proj")
        self.gitd("init", "group/empty")
        self.serve = self.start("serve", self.binary, "serve")
        until("gitd", lambda: self.open(self.port))
        self.src = tmp / "src"
        self.git("init", "-q", "-b", "main", self.src, cwd=tmp)
        self.git("remote", "add", "origin", f"http://127.0.0.1:{self.port}/proj")
        self.fill()
        # What the user or whoever starts it has set must not reach its git.
        (tmp / ".gitconfig").write_text("[grep]\n lineNumber = true\n column = true\n[log]\n showSignature = true\n[color]\n ui = always\n[diff]\n noprefix = true\n")
        run = "touch " + str(tmp / "pwned")
        self.env |= {"GIT_DIR": "/nowhere", "GIT_EXTERNAL_DIFF": run, "GIT_PAGER": run, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "diff.external", "GIT_CONFIG_VALUE_0": run}
        for key in ("diff.external", "diff.evil.textconv", "diff.evil.command", "core.fsmonitor", "core.pager", "gpg.program"):
            self.run("git", "config", "--file", self.bare / "config", key, run)
        (self.bare / "info").mkdir(exist_ok=True)
        (self.bare / "info" / "attributes").write_text("* diff=evil\n")
        self.server = self.start("web", self.binary, "web", "--port", self.at, "--host", "Box.example.ts.net", "--user", "ada@example.com")
        until("gitd-web", lambda: self.open(self.at))
        self.env = {k: v for k, v in self.env.items() if k not in ("GIT_DIR", "GIT_EXTERNAL_DIFF", "GIT_PAGER") and not k.startswith("GIT_CONFIG_")} | {"GIT_CONFIG_GLOBAL": "/dev/null"}

    def open(self, port):
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) == 0

    def start(self, name, *args):
        p = subprocess.Popen([str(a) for a in args], env=self.env, cwd=self.tmp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=open(self.tmp / f"{name}.log", "ab"), start_new_session=True)
        self.children.append(p)
        return p

    def run(self, *args, code=0, cwd=None, inp=None):
        r = subprocess.run([a if isinstance(a, bytes) else str(a) for a in args], cwd=cwd or self.src, env=self.env, capture_output=True, timeout=120, input=inp)
        assert code is None or r.returncode == code, f"{args} -> {r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
        return r.stdout.decode(errors="replace").strip()

    def git(self, *args, **k):
        return self.run("git", *args, **k)

    def gitd(self, *args, **k):
        return self.run(self.binary, *args, **{"cwd": self.tmp, **k})

    def commit(self, message, **files):
        for name, text in files.items():
            (self.src / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-F", "-", inp=message.encode())
        return self.git("rev-parse", "HEAD")

    def fill(self):
        s = self.src
        (s / "docs").mkdir()
        (s / "docs" / "guide.md").write_text("# Guide\n\n[up](../README.md)\n")
        (s / "README.md").write_text(f"# Hello\n\n{EVIL}\n\n[bad](javascript:alert(1)) [good](docs/guide.md) ![pic](pic.svg)\n\n<img src=x onerror=alert(1)>\n")
        (s / "pic.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        (s / "page.html").write_text("<script>alert(1)</script>")
        (s / "code.py").write_text(f"def f():\n    return '{EVIL}'  # x\u202ey\n")
        (s / "bin").write_bytes(b"\0\1\2" * 100)
        (s / "long.txt").write_text("é" * 50_000 + "\n")
        (s / "latin.txt").write_bytes(b"caf\xe9 \xff\n")
        (s / "crlf.txt").write_bytes(b"a\r\nb\r\n")
        (s / "none").write_text("")
        (s / "with space & ünï %41.txt").write_text("odd name\n")
        (s / EVIL.replace("/", "_")).write_text("x\n")
        (s / "link").symlink_to("/etc/passwd")
        with open(os.fsencode(s) + b"/bad\xff.txt", "wb") as f:
            f.write(b"x\n")
        self.first = self.commit("first\n\nbody & <b>more</b>")
        self.git("rm", "-q", "none")
        self.git("mv", "crlf.txt", "renamed.txt")
        (s / "bin").write_bytes(b"\0\1\3" * 100)
        self.second = self.commit(f"second {EVIL}", **{"code.py": "def f():\n    return 2\n--- a/fake\n+++ b/fake\ndiff --git a/fake b/fake\n"})
        self.git("tag", "-a", "v1", "-m", f"tag {EVIL}")
        self.git("push", "-q", "origin", "main", "v1")
        self.evil = 'x"><script>alert`1`<|script>;$(touch$IFS$HOME|pwned)\'é'
        self.git("checkout", "-q", "-b", self.evil)
        self.third = self.commit("on a branch", **{"new.txt": "hi\n"})
        self.git("push", "-q", "origin", self.evil)
        self.git("checkout", "-q", "main")
        self.git("push", "-q", "origin", "main:refs/heads/card/done")
        self.bare = self.root / "repos" / "proj.git"
        self.git("--git-dir", self.bare, "update-ref", "refs/heads/conflict/other/main", self.third)

    def ask(self, path, method="GET", **headers):
        """Status, headers and body; `path` is sent as it is."""
        c = http.client.HTTPConnection("127.0.0.1", self.at, timeout=60)
        c.putrequest(method, path, skip_host="Host" in headers, skip_accept_encoding=True)
        for k, v in headers.items():
            c.putheader(k.replace("_", "-"), v)
        c.endheaders()
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, body

    def page(self, path, code=200):
        status, headers, body = self.ask(path)
        assert status == code, (path, status, body[-500:])
        assert headers["content-security-policy"].startswith("default-src 'none'"), headers
        return Page(body.decode())

    def alive(self):
        assert self.server.poll() is None, "gitd-web ended: " + (self.tmp / "web.log").read_text()[-2000:]

    def close(self):
        for p in self.children:
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(10)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)


def ref(name):
    return urllib.parse.quote(name.replace("/", "~"), safe="~")


def snapshot(root):
    seen = {}
    for p in sorted(root.rglob("*")):
        # gitd's own journal under `gitd/` moves with its sync rounds.
        if p.is_file() and "gitd" not in p.relative_to(root).parts:
            seen[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return seen


def pages(w):
    front = w.page("/")
    assert "/proj" in front.links and "/group/empty" in front.links and "empty" in front.text and "1 to merge" in front.text
    repo = w.page("/proj")
    assert w.evil in repo.text and "To merge" in repo.text and "Finished" in repo.text and "card/done" in repo.text and "1 ahead" in repo.text
    assert "Nothing has been pushed" in w.page("/group/empty").text
    branch = w.page(f"/proj/-/branch/{ref(w.evil)}")
    assert "on a branch" in branch.text and "new.txt" in branch.text and "+hi" in branch.text and "second" not in branch.text
    # What it offers to paste does what it says and no more.
    offered = next(line for line in branch.text.splitlines() if "gitd land" in line)
    offered = offered[offered.index("gitd land"):offered.index("Only if")]
    out = w.run("sh", "-c", "gitd() { printf '%s\\n' \"$@\"; }; " + offered)
    assert out.splitlines() == ["land", "proj", f"{w.evil}:{w.third}"], out
    assert "Everything here is in main" in w.page("/proj/-/branch/card~done").text
    tag = w.page("/proj/-/log/v1/")
    assert "second" in tag.text and "first" in tag.text


def commits(w):
    c = w.page(f"/proj/-/commit/{w.second}")
    assert f"second {EVIL}" in c.text and "Not text" in c.text and "renamed from crlf.txt" in c.text and "deleted" in c.text
    assert "+++ b/fake" in c.text and "+diff --git a/fake b/fake" in c.text, "contents that look like a patch"
    root = w.page(f"/proj/-/commit/{w.first}")
    assert "body & <b>more</b>" in root.text and "Parent" not in root.text and "docs/guide.md" in root.text
    odd = EVIL.replace("/", "_")
    assert odd in root.text and f"/proj/-/files/{w.first}/{urllib.parse.quote(odd)}" in root.links, "a name that git quotes"
    assert f"{w.first[:9]}" in c.text and w.page(f"/proj/-/commit/{w.second[:7]}")
    w.git("checkout", "-q", "-b", "side", w.first)
    w.commit("side work", side="1\n")
    w.git("merge", "-q", "--no-edit", "main")
    merge = w.git("rev-parse", "HEAD")
    w.git("push", "-q", "origin", "side")
    w.git("checkout", "-q", "main")
    assert "Compared with the first" in w.page(f"/proj/-/commit/{merge}").text


def files(w):
    top = w.page("/proj/-/files/HEAD/")
    assert "Hello" in top.text and "bad\ufffd.txt" in top.text and "/proj/-/files/main/docs/" in top.links
    assert not [x for x in top.links if "%FF" in x or "%EF%BF%BD" in x], "a name that no address can hold"
    assert not [x for x in top.links if x and "javascript" in x]
    for link in ("docs/guide.md", "pic.svg"):
        assert link in top.links
        assert w.ask(urllib.parse.urljoin("/proj/-/files/main/", link))[0] == 200
    assert EVIL.replace("/", "_") in top.text
    code = w.page("/proj/-/files/main/code.py")
    assert "return 2" in code.text
    old = w.page(f"/proj/-/files/{w.first}/code.py")
    assert EVIL in old.text and "x[U+202E]y" in old.text
    assert "odd name" in w.page("/proj/-/files/main/" + urllib.parse.quote("with space & ünï %41.txt")).text
    assert "(100000 bytes)" in w.page("/proj/-/files/main/long.txt").text
    assert "caf\ufffd" in w.page("/proj/-/files/main/latin.txt").text
    assert "Not text" in w.page("/proj/-/files/main/bin").text
    assert "/etc/passwd" in w.page("/proj/-/files/main/link").text and "root:" not in w.page("/proj/-/files/main/link").text
    w.page(f"/proj/-/files/{w.first}/none")
    for path in ("nope", "docs/nope", "../proj", "docs/../code.py", "./code.py", "docs//guide.md", "%2e%2e/x"):
        status = w.ask(f"/proj/-/files/main/{path}")[0]
        assert status in (400, 404), (path, status)


def raw(w):
    for name, kind, sandboxed in (("page.html", "text/plain; charset=utf-8", True), ("pic.svg", "image/svg+xml", True), ("bin", "application/octet-stream", True)):
        status, headers, body = w.ask(f"/proj/-/raw/main/{name}")
        assert status == 200 and headers["content-type"] == kind and headers["x-content-type-options"] == "nosniff", headers
        assert "sandbox" in headers["content-security-policy"] and "script-src" not in headers["content-security-policy"]
        assert body == (w.src / name).read_bytes()
    # A picture in a README asks for the address of its page.
    status, headers, body = w.ask("/proj/-/files/main/pic.svg", Sec_Fetch_Dest="image")
    assert headers["content-type"] == "image/svg+xml" and "sandbox" in headers["content-security-policy"]


def who(w):
    port = w.at
    for host, user, want in ((f"localhost:{port}", None, 200), ("127.0.0.1", None, 200), ("[::1]:1", None, 200), ("box.example.ts.net", "Ada@example.com", 200),
                             ("box.example.ts.net", None, 403), ("box.example.ts.net", "eve@example.com", 403), ("evil.example", "ada@example.com", 403), ("localhost.evil.example", None, 403)):
        extra = {"Tailscale_User_Login": user} if user else {}
        for path in ("/", "/proj/-/raw/main/code.py", "/-/live.js"):
            status, headers, body = w.ask(path, Host=host, **extra)
            assert status == want, (host, user, path, status)
            assert want == 200 or b"proj" not in body
    # `tailscale serve` passes on the name its caller claims, so that name must not count.
    for extra in ({"X_Forwarded_For": "100.64.0.9", "Tailscale_User_Login": "eve@example.com"}, {"X_Forwarded_For": "100.64.0.9"}, {"Tailscale_User_Login": "ada@example.com"}, {"X_Forwarded_For": b"\xff"}, {"Forwarded": ""}):
        for host in ("localhost", f"127.0.0.1:{port}", "[::1]"):
            assert w.ask("/proj", Host=host, **extra)[0] == 403, (host, extra)
    for method in ("POST", "PUT", "DELETE"):
        assert w.ask("/proj", method=method, Content_Length="0")[0] == 405
    status, headers, body = w.ask("/proj", method="HEAD")
    assert status == 200 and body == b""
    assert "access-control-allow-origin" not in headers and headers["cross-origin-resource-policy"] == "same-origin"
    # It listens on this machine only.
    listening = pathlib.Path("/proc/net/tcp").read_text().splitlines()[1:]
    assert {x.split()[1].split(":")[0] for x in listening if x.split()[1].endswith(f":{port:04X}") and x.split()[3] == "0A"} == {"0100007F"}
    assert not [x for x in pathlib.Path("/proc/net/tcp6").read_text().splitlines()[1:] if x.split()[1].endswith(f":{port:04X}")]


def work(w):
    """Agents, notes and check results show up, and a page that did not change is not sent again."""
    out = json.loads(w.gitd("worker", "start", "proj", "--task", f"fix {EVIL}", "--json"))
    worker, checkout = out["worker"], out["dir"]
    w.gitd("worker", "note", "--set", "half way & <i>there</i>", cwd=checkout)
    w.run("sh", "-c", "echo ok > done.txt && git add done.txt && git commit -qm agent-step && git push -q", cwd=checkout)
    tip = w.git("rev-parse", "HEAD", cwd=checkout)
    w.gitd("result", "add", tip, "--name", "tests", "--status", "fail", "--note", EVIL, "--repo", "proj")
    for path in ("/", "/proj", f"/proj/-/branch/{ref(worker['branch'])}"):
        assert f"fix {EVIL}" in until("the agent", lambda: w.page(path)).text and "<i>there</i>" in w.page(path).text, path
    for path in ("/proj", f"/proj/-/branch/{ref(worker['branch'])}", f"/proj/-/commit/{tip}", f"/proj/-/log/{ref(worker['branch'])}/"):
        assert "tests failed" in w.page(path).text, path
    time.sleep(1.1)
    w.gitd("result", "add", tip, "--name", "tests", "--status", "pass", "--repo", "proj")
    shown = w.page("/proj").text
    assert "tests passed" in shown and "tests failed" not in shown, "the last word counts"
    # One machine's results cannot push out another's, and the page says that some are missing.
    w.git("checkout", "-q", "--orphan", "large")
    w.git("rm", "-q", "-r", "-f", ".")
    (w.src / tip / "tests").mkdir(parents=True)
    (w.src / tip / "tests" / "x.json").write_text(json.dumps({"commit": tip, "name": "large", "status": "fail", "note": "y" * 17_000_000}) + "\n")
    w.commit("large")
    w.git("push", "-q", "origin", "large:refs/heads/agent/a-large/_results")
    w.git("checkout", "-q", "main")
    w.git("branch", "-q", "-D", "large")
    for path in ("/proj", f"/proj/-/commit/{tip}"):
        assert "tests passed" in w.page(path).text and "some are missing" in w.page(path).text
    w.git("push", "-q", "origin", ":refs/heads/agent/a-large/_results")
    (w.bare / "refs/heads/agent/evil").mkdir(parents=True)
    forge(w, w.bare, "agent/evil/_results", head="")
    assert "tests passed" in w.page("/proj").text and "some are missing" in w.page("/proj").text
    (w.bare / "refs/heads/agent/evil/_results").unlink()
    # Failures are not among those left out, and names that only start alike are different checks.
    done = w.commit("many checks")
    w.git("push", "-q", "origin", "main:refs/heads/checked")
    for name, status in [("n" * 70 + "-a", "fail"), *((f"c{i}", "pass") for i in range(25)), ("n" * 70 + "-b", "pass")]:
        w.gitd("result", "add", done, "--name", name, "--status", status, "--repo", "proj")
    shown = w.page(f"/proj/-/commit/{done}").text
    assert "bytes) failed" in shown and "and 7 more" in shown, shown[:900]
    w.git("push", "-q", "origin", ":refs/heads/checked")
    w.git("reset", "-q", "--hard", "HEAD~1")
    # A result cannot claim a time that nothing comes after.
    w.git("checkout", "-q", "--orphan", "forged")
    w.git("rm", "-q", "-r", "-f", ".")
    (w.src / tip / "tests").mkdir(parents=True)
    (w.src / tip / "tests" / "x.json").write_text(json.dumps({"commit": tip, "name": "tests", "worker": "x", "status": "fail", "note": "", "time": 9_000_000_000_000_000_000}) + "\n")
    w.commit("forged")
    w.git("push", "-q", "origin", "forged:refs/heads/agent/other/_results")
    w.git("checkout", "-q", "main")
    w.git("branch", "-q", "-D", "forged")
    assert "tests failed" not in w.page("/proj").text and b"on box" in w.ask("/proj")[2]
    assert "some are missing" not in w.page("/proj").text
    assert "tests passed" in w.page("/proj").text
    assert "_results" not in shown and "_saved" not in shown
    # What the agent has not committed yet is one click from its branch.
    path = f"/proj/-/branch/{ref(worker['branch'])}"
    assert "Unfinished work" not in w.page(path).text
    w.run("sh", "-c", "echo draft-line > draft.txt", cwd=checkout)
    w.gitd("worker", "save", cwd=checkout)
    page = w.page(path)
    assert "Unfinished work" in page.text and [x for x in page.links if "/commit/" in x and "+draft-line" in w.page(x).text], page.links
    status, headers, _ = w.ask("/proj")
    assert w.ask("/proj", If_None_Match=headers["etag"])[0] == 304
    w.git("push", "-q", "origin", "main:refs/heads/another")
    assert w.ask("/proj", If_None_Match=headers["etag"])[0] == 200


def swarm(w):
    if not (w.tmp / "bin" / "gitd-swarm").exists():
        return "skipped, no gitd-swarm"
    (w.tmp / "tasks.txt").write_text("good one\nbad one\n")
    agent = w.tmp / "agent"
    agent.write_text('#!/bin/sh\ncase "$1" in bad*) exit 3;; esac\necho x > "$GITD_WORKER"; git add -A; git commit -qm work\n')
    agent.chmod(0o755)
    w.gitd("swarm", "run", "proj", "tasks.txt", "--agents", "2", "--retries", "0", "--min-free", "1M", "--wait", "0", "--", agent, "{task}", code=1)
    for path in ("/", "/proj"):
        text = w.page(path).text
        assert "Swarm proj-tasks" in text and "good one" in text and "bad one" in text and "1 done" in text and "1 failed" in text, text[-1500:]


def readonly(w):
    """Following every link changes nothing and leads nowhere broken."""
    # gitd itself notes in the repositories what it synced, so it rests meanwhile.
    w.serve.terminate()
    w.serve.wait(10)
    before, seen, queue = snapshot(w.root / "repos"), set(), ["/"]
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        assert len(seen) < 5000
        seen.add(path)
        status, headers, body = w.ask(path)
        # What a README links to may not exist; what we link to must.
        assert status == 200, (path, status, body[-300:])
        if headers["content-type"].startswith("text/html"):
            queue += [urllib.parse.urldefrag(urllib.parse.urljoin(path, x))[0] for x in Page(body.decode()).links if x and not x.startswith(("http", "mailto"))]
    assert len(seen) > 60, len(seen)
    after = snapshot(w.root / "repos")
    assert after == before, sorted(x for x in before.keys() | after.keys() if before.get(x) != after.get(x))
    assert not (w.tmp / "pwned").exists()
    w.serve = w.start("serve", w.binary, "serve")
    until("gitd", lambda: w.open(w.port))
    return f"{len(seen)} pages"


def forge(w, repo, branch, when="1700000000 +0000", message="odd\n", name="X", head=None):
    """A commit as only a hostile client would write it, on a branch of its own."""
    tree = w.git("rev-parse", "main^{tree}")
    text = f"tree {tree}\n" + (f"author X <x> {when}\ncommitter {name} <x> {when}\n\n{message}" if head is None else head)
    commit = w.git("--git-dir", repo, "hash-object", "-t", "commit", "-w", "--stdin", "--literally", inp=text.encode())
    (repo / "refs" / "heads" / branch).write_text(commit + "\n")
    return commit


def hostile(w):
    """One push cannot hide the rest of a repository, or show something under the id of something else."""
    w.gitd("init", "odd")
    bare, url = w.root / "repos" / "odd.git", f"http://127.0.0.1:{w.port}/odd"
    for tab in ("files", "log"):
        assert "Nothing here yet" in w.page(f"/odd/-/{tab}/HEAD/").text
    w.git("push", "-q", url, "main", f"{w.first}:refs/heads/{w.second}", f"{w.first}:refs/tags/{w.second}", f"{w.first}:refs/heads/-x", f"{w.third}:refs/heads/ahead")
    assert "second " in w.page(f"/odd/-/commit/{w.second}").text, "a branch or tag called like a commit"
    w.git("--git-dir", bare, "update-ref", f"refs/replace/{w.second}", w.first)
    assert "second " in w.page(f"/odd/-/commit/{w.second}").text, "a replaced commit"
    for when in ("-5 +9999", "99999999999999999999 +0000", "9223372036854775807 +0000", "x"):
        bad = forge(w, bare, "bad", when)
        for path in ("/odd", "/odd/-/branch/bad", "/odd/-/log/bad/", f"/odd/-/commit/{bad}"):
            assert "odd" in w.page(path).text, (when, path)
        assert "cannot be read" not in w.page("/").text
    # Each of these once hid all other branches, or took the page down.
    odd = {"noparent": {"head": "parent zzzz\n\nx\n"}, "nothing": {"head": ""}, "noheader": {"head": "\n"}, "big": {"message": "x" * 17_000_000, "when": "3786912000 +0000"},
           "quotes": {"message": '"' * 15_000_000}, "small": {"message": '"' * 19_000}, "name": {"name": "n" * 17_000_000}, "many": {"message": "\n".join("w" for _ in range(9000))}}
    for branch, how in odd.items():
        forge(w, bare, branch, **how)
        repo = w.page("/odd")
        assert "/odd/-/branch/ahead" in repo.links and f"/odd/-/branch/{branch}" in repo.links and "second " in repo.text and "1 ahead" in repo.text, branch
        assert "Nothing has been pushed" not in repo.text and len(repo.text) < 200_000, branch
        row = next(x for x in Rows(w.ask("/")[2].decode()).rows if x.startswith("odd"))
        assert "second " in row and "branches" in row, (branch, row)
        assert w.ask(f"/odd/-/branch/{branch}")[0] in (200, 404, 500), branch
    assert repo.text.count("too large to show") == 3, repo.text
    w.git("--git-dir", bare, "tag", "-a", "fine", "-m", "fine tag", "main")
    large = f"object {w.second}\ntype commit\ntag large\ntagger {'n' * 17_000_000} <x> 1700000000 +0000\n\nlarge\n"
    (bare / "refs" / "tags" / "large").write_text(w.git("--git-dir", bare, "hash-object", "-t", "tag", "-w", "--stdin", "--literally", inp=large.encode()) + "\n")
    assert "fine tag" in w.page("/odd").text and "/odd/-/log/large/" in w.page("/odd").links
    # A branch called like a commit is shown as the branch.
    w.git("push", "-q", url, f"{w.third}:refs/heads/{w.first}")
    named = w.page(f"/odd/-/branch/{w.first}")
    assert "on a branch" in named.text and "1 ahead" in named.text and f"/odd/-/files/{w.third}/" in named.links, named.links
    for name in ("agent/x/y/_results", "agent/a/b/c/_saved"):
        w.git("push", "-q", url, f"{w.third}:refs/heads/{name}")
        assert name in w.page("/odd").text, "hidden by its name"
    assert "left out" in w.page(f"/odd/-/commit/{forge(w, bare, 'body', message='s' + chr(10) * 2 + 'b' * 300_000)}").text
    assert "xxx" in w.page("/odd/-/log/big/").text
    # Neither do very many.
    refs = "".join(f"create refs/{kind}/{i:05} {w.first}\n" for i in range(7000) for kind in ("heads/lots", "tags/lots"))
    w.git("--git-dir", bare, "update-ref", "--stdin", inp=refs.encode())
    lots = w.page("/odd")
    assert "/odd/-/branch/ahead" in lots.links and "first" in lots.text and "more" in lots.text and "the latest 200" in lots.text
    w.git("--git-dir", bare, "update-ref", "--stdin", inp=refs.replace("create", "delete").encode())
    # The default branch is gone: nobody knows what is finished.
    w.git("--git-dir", bare, "symbolic-ref", "HEAD", "refs/heads/later")
    repo = w.page("/odd")
    assert "Finished" not in repo.text and "/odd/-/branch/ahead" in repo.links and "not pushed" not in repo.text
    w.git("--git-dir", bare, "symbolic-ref", "HEAD", "refs/heads/main")
    assert "gitd land" not in w.page("/odd/-/branch/-x").text
    shutil.rmtree(bare)


def readme(w):
    """What looks harmless must be, and a small file must not become a large page."""
    w.git("checkout", "-q", "-b", "readme", "main")
    w.git("rm", "-q", "-r", "docs")
    use = "[a] " * 20_000
    grows = {"README.md": "[a]: /x \"" + "y" * 90_000 + "\"\n\n" + use, "feed.md": "[a]: /x \"y\n\f\n" + "y" * 90_000 + "\"\n\n" + use,
             "unseen.md": "[U+202E]: /x \"" + "y" * 90_000 + "\"\n\n" + "\u202e" * 30_000, "table.md": "|a" * 20_000 + "\n" + "|-" * 20_000 + "\n" + "b\n" * 50_000,
             "quote.md": ">" * 190_000, "list.md": "- " * 90_000, "stars.md": "*a_" * 60_000, "ticks.md": "`" .join("`" * (i % 400) for i in range(900))}
    for name, text in grows.items():
        (w.src / name).write_text(text[:199_000])
    (w.src / "CHANGES.md").write_text("# Changes\n\n" + "".join(f"## [{i}]\n\n- [x] done, see [{i}]\n\n" for i in range(400)) + "".join(f"[{i}]: https://example.com/compare/{i}...{i + 1}\n" for i in range(400)))
    (w.src / "marks.md").write_text("# T\n\na\u202eb\n\n```\nc\u2066d\n```\n")
    (w.src / "marks.py").write_bytes("# harmless\rprint('ran')\nzero\u200bwidth \u2028 👩\u200d💻\n".encode())
    (w.src / "run").write_text("#!/bin/sh\n")
    (w.src / "run").chmod(0o755)
    tip = w.commit("marks")
    w.git("push", "-q", "origin", "readme")
    w.git("checkout", "-q", "main")
    assert "README.md is too large to show here" in w.page("/proj/-/files/readme/").text
    before = memory(w.server.pid)
    for name in grows:
        began = time.time()
        size = len(w.ask(f"/proj/-/files/readme/{name}")[2])
        assert size < 4_500_000 and time.time() - began < 8, (name, size, time.time() - began)
    assert memory(w.server.pid) - before < 200_000_000, "it grew in the server itself"
    assert "https://example.com/compare/7...8" in w.page("/proj/-/files/readme/CHANGES.md").links
    marks = w.page("/proj/-/files/readme/marks.md").text
    assert "a[U+202E]b" in marks and "c[U+2066]d" in marks and "\u202e" not in marks
    code = w.page("/proj/-/files/readme/marks.py").text
    assert "harmless␍print" in code and "zero[U+200B]width [U+2028] 👩\u200d💻" in code, code[-300:]
    change = w.page(f"/proj/-/commit/{tip}").text
    assert "harmless␍print" in change and "new, executable" in change


def memory(pid):
    """The most it ever had. `gitd web` waits for the program that does the work."""
    pid = next(iter(open(f"/proc/{pid}/task/{pid}/children").read().split()), pid)
    return next(int(x.split()[1]) * 1000 for x in open(f"/proc/{pid}/status") if x.startswith("VmHWM"))


def talk(sent):
    """What it answers to these bytes, up to the end of the first part."""
    with socket.create_connection(("127.0.0.1", WEB[0]), timeout=3) as s:
        try:
            s.sendall(sent)
            return s.recv(100_000)
        except (ConnectionError, TimeoutError):
            return b""


WEB = []


class Rows(html.parser.HTMLParser):
    """The text of each table row."""
    def __init__(self, text):
        super().__init__()
        self.rows = [""]
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append("")

    def handle_data(self, data):
        self.rows[-1] += data


def garbage(w):
    """No address makes it fall over: a trap would end the whole server."""
    r = random.Random(5)
    parts = ["proj", "group", "empty", "-", "files", "log", "raw", "branch", "commit", "main", "HEAD", "~", "%", "%zz", "%00", "%ff", "%C3", "é".encode().decode("latin1"), "..", ".", "", "docs", "code.py",
             "@{u}", "main^", "main:code.py", "--help", "-p", "%2D%2Dall", w.first, w.first[:4], "0" * 40, "f" * 64, "a" * 3000, "?skip=99999999999", "?skip=18446744073709551615", "?skip=-1", "?", "&", "%0A", "%22%3E", ":(exclude)x", "*", "\\"]
    counts = {}
    for _ in range(1500):
        path = "/" + "/".join(r.choice(parts) for _ in range(r.randint(1, 6)))
        if r.random() < 0.7:
            path = f"/proj/-/{r.choice(['files', 'log', 'raw', 'branch', 'commit'])}/" + "/".join(r.choice(parts) for _ in range(r.randint(1, 3)))
        try:
            status, headers, body = w.ask(path)
        except (UnicodeEncodeError, http.client.InvalidURL):
            continue
        assert status in (200, 304, 400, 403, 404, 414, 431), (path, status, body[-300:])
        if headers.get("content-type", "").startswith("text/html"):
            Page(body.decode())
        counts[status] = counts.get(status, 0) + 1
    for junk in (b"\0\0\0", b"GET / HTTP/9.9\r\n\r\n", b"GET http://evil/ HTTP/1.1\r\nHost: evil\r\n\r\n", b"GET / HTTP/1.1\r\n\r\n", b"GET / HTTP/1.1\r\nHost: localhost\r\nHost: evil\r\n\r\n", b"x" * 100_000):
        assert b"HTTP/1.1 200" not in talk(junk), junk[:40]
    assert b"HTTP/1.1 200" in talk(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"), "the same way, but in order"
    assert w.server.poll() is None
    return str(counts)


def many(w):
    """More readers than there are workers: each gets a page, or is told to come back."""
    got = []

    def read():
        for _ in range(5):
            got.append(w.ask("/proj")[0])
    threads = [threading.Thread(target=read) for _ in range(40)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(got) == 200 and set(got) <= {200, 503} and got.count(200) > 100, {x: got.count(x) for x in set(got)}
    return str({x: got.count(x) for x in set(got)})


def huge(w):
    w.git("checkout", "-q", "-b", "huge", "main")
    (w.src / "huge.txt").write_text("".join(f"line {i} <b>\n" for i in range(400_000)))
    (w.src / "wide.txt").write_text("x" * 1_900_000)
    (w.src / "a-lines.txt").write_text("a\n" * 900_000)
    (w.src / "b-lines.txt").write_text("\n" * 1_200_000)
    for i in range(300):
        (w.src / f"many{i}").write_text("line\n" * 200)
    w.commit("huge")
    w.git("push", "-q", "origin", "huge")
    w.git("checkout", "-q", "main")
    began = time.time()
    branch = w.page("/proj/-/branch/huge")
    assert "it stops here" in branch.text and len(branch.text) < 3_000_000, len(branch.text)
    assert b"data-live" not in w.ask("/proj/-/branch/huge")[2] and b"data-live" in w.ask("/proj")[2]
    assert "Too large" in w.page("/proj/-/files/huge/huge.txt").text
    assert "(1900000 bytes)" in w.page("/proj/-/files/huge/wide.txt").text
    assert len(w.ask("/proj/-/raw/huge/huge.txt")[2]) > 5_000_000
    return f"{time.time() - began:.1f} s"


def broken(w):
    """One damaged repository, or gitd gone, does not take the rest down."""
    w.gitd("init", "hurt")
    (w.root / "repos" / "hurt.git" / "HEAD").write_text("garbage\n")
    try:
        front = w.page("/")
        assert "hurt" in front.text and "/proj" in front.links
        assert w.ask("/hurt")[0] in (404, 500)
    finally:
        shutil.rmtree(w.root / "repos" / "hurt.git")
    w.serve.terminate()
    w.serve.wait(10)
    assert "gitd is not running" in w.page("/").text and "second" in w.page("/proj").text
    w.serve = w.start("serve", w.binary, "serve")
    until("gitd", lambda: w.open(w.port))


class Browser:
    """Chromium, spoken to over a pipe: JSON messages that end in a zero byte."""
    def __init__(self, w, program):
        to_read, self.to = os.pipe()
        self.back, to_write = os.pipe()
        def pipes():
            os.dup2(to_read, 63), os.dup2(to_write, 64)
            os.dup2(63, 3), os.dup2(64, 4)
        self.p = subprocess.Popen([program, "--headless=new", "--no-sandbox", "--disable-gpu", f"--user-data-dir={w.tmp / 'profile'}", "--remote-debugging-pipe", "about:blank"],
                                  preexec_fn=pipes, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        w.children.append(self.p)
        os.close(to_read), os.close(to_write)
        self.n, self.buffer, self.session, self.said = 0, b"", None, []
        target = self.call("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        for domain in ("Page", "Runtime", "Log"):
            self.call(f"{domain}.enable")

    def call(self, method, **params):
        self.n += 1
        os.write(self.to, json.dumps({"id": self.n, "method": method, "params": params, **({"sessionId": self.session} if self.session else {})}).encode() + b"\0")
        while True:
            while b"\0" not in self.buffer:
                got = os.read(self.back, 65536)
                assert got, "the browser ended"
                self.buffer += got
            one, self.buffer = self.buffer.split(b"\0", 1)
            one = json.loads(one)
            if one.get("id") == self.n:
                assert "error" not in one, one
                return one["result"]
            if one.get("method") in ("Runtime.exceptionThrown", "Log.entryAdded", "Page.javascriptDialogOpening"):
                self.said.append(one)

    def js(self, code):
        return self.call("Runtime.evaluate", expression=code, returnByValue=True)["result"].get("value")

    def go(self, url):
        self.call("Page.navigate", url=url)
        until("the page", lambda: self.js("location.href + document.readyState") == url + "complete")


def browser(w):
    """An open page shows a push by itself, keeps what is unfolded, and nothing in a repository runs."""
    chromium = shutil.which("chromium") or shutil.which("google-chrome")
    if not chromium:
        return "skipped, no chromium"
    b, at = Browser(w, chromium), f"http://localhost:{w.at}"
    b.go(f"{at}/proj")
    assert not b.js("document.getElementById('finished').open")
    b.js("document.querySelector('#finished summary').click()")
    began = time.time()
    w.commit("pushed while you watch")
    w.git("push", "-q", "origin", "main")
    until("the push", lambda: "pushed while you watch" in b.js("document.body.innerText"))
    took = time.time() - began
    assert b.js("document.getElementById('finished').open") and "just now" in b.js("document.body.innerText")
    for path in (f"/proj/-/files/{w.first}/", f"/proj/-/commit/{w.second}", f"/proj/-/branch/{ref(w.evil)}", f"/proj/-/files/{w.first}/code.py", "/proj/-/files/main/pic.svg"):
        b.go(at + path)
        assert b.js("document.querySelectorAll('script').length") == 1, path
    assert b.js("(i => i.complete && i.naturalWidth > 0)(document.querySelector('main img'))") is not None
    assert not b.said, b.said
    # Opened by itself, the picture's own script is refused; the browser says so.
    b.go(f"{at}/proj/-/raw/main/pic.svg")
    assert not [x for x in b.said if x["method"] == "Page.javascriptDialogOpening"], b.said
    return f"shown after {took:.1f} s"


def stops(w):
    """Ends at once when told to, and says why it cannot start."""
    began = time.time()
    w.server.terminate()
    assert w.server.wait(10) == 0 and time.time() - began < 5
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", w.at))
        s.listen()
        r = subprocess.run([w.web, "--port", str(w.at)], env=w.env, capture_output=True, text=True, timeout=20)
        assert r.returncode == 1 and "cannot listen" in r.stderr, r
    for args in (["--port"], ["--port", "0"], ["--port", "99999"], ["--what", "x"], ["--user", "a@b"]):
        assert subprocess.run([w.web, *args], env=w.env, capture_output=True, timeout=20).returncode == 2, args
    r = subprocess.run([w.web, "--root", str(w.tmp / "nowhere")], env=w.env, capture_output=True, text=True, timeout=20)
    assert r.returncode == 1 and "gitd serve" in r.stderr


CASES = [pages, commits, files, raw, who, work, swarm, hostile, readme, readonly, garbage, many, huge, broken, browser, stops]


def main():
    web, gitd, *only = sys.argv[1:]
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="gitd-web-"))
    w = World(pathlib.Path(web).resolve(), pathlib.Path(gitd).resolve(), tmp)
    WEB.append(w.at)
    try:
        for case in CASES:
            if only and case.__name__ not in only:
                continue
            began = time.time()
            said = case(w)
            if case is not stops:
                w.alive()
            print(f"ok {case.__name__} {time.time() - began:.1f} s{' (' + said + ')' if said else ''}", flush=True)
        print("all passed")
    finally:
        w.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
