import json, os, tempfile, threading, urllib.error, urllib.request
import app

def req(base, path, body=None, host=None, origin=None):
    h = {"Content-Type": "application/json"}
    if host: h["Host"] = host
    if origin: h["Origin"] = origin
    r = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, h)
    try:
        with urllib.request.urlopen(r) as f: return f.status, f.read()
    except urllib.error.HTTPError as e: return e.code, e.read()

with tempfile.TemporaryDirectory() as t:
    v, out, cfg = t + "/v", t + "/secret.txt", t + "/cfg.json"
    os.makedirs(v + "/sub"); open(out, "w").write("SECRET")
    open(v + "/a.html", "w").write("<p>hi</p>"); open(v + "/sub/n.md", "w").write("# T")
    os.symlink(out, v + "/link.txt")
    s = app.Server(0, cfg); base = "http://127.0.0.1:%d" % s.server_address[1]
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        assert req(base, "/api/tree")[0] == 409                       # vault 미선택
        assert req(base, "/api/open", {"path": t + "/nope"})[0] == 400
        assert req(base, "/api/open", {"path": v})[0] == 200
        assert json.loads(req(base, "/api/state")[1])["recent"] == [os.path.realpath(v)]
        files = json.loads(req(base, "/api/tree")[1])["files"]
        assert files == ["a.html", "link.txt", "sub/n.md"], files
        assert req(base, "/raw/a.html")[1] == b"<p>hi</p>"
        assert json.loads(req(base, "/api/file?path=sub/n.md")[1])["text"] == "# T"
        b = json.loads(req(base, "/api/browse?path=" + v)[1]); assert b["dirs"] == ["sub"]
        # 경로 이탈 차단: .., 인코딩된 .., 절대경로, 심볼릭 링크
        for p in ("/raw/../secret.txt", "/raw/%2e%2e/secret.txt", "/raw/..%2fsecret.txt", "/raw/link.txt",
                  "/api/file?path=../secret.txt", "/api/file?path=" + out, "/api/file?path=link.txt"):
            c, body = req(base, p); assert c == 404 and b"SECRET" not in body, (p, c)
        assert req(base, "/api/feedback", {"path": "../secret.txt", "status": "확인", "note": ""})[0] == 400
        assert req(base, "/api/feedback", {"path": "a.html", "status": "x", "note": ""})[0] == 400
        # 피드백: append-only, 원본 불변
        for st, n in (("대기", "1"), ("확인", "2")):
            assert req(base, "/api/feedback", {"path": "a.html", "status": st, "note": n})[0] == 200
        assert open(v + "/a.html").read() == "<p>hi</p>"
        assert len(open(v + "/.nidus-feedback.jsonl").read().splitlines()) == 2
        fb = json.loads(req(base, "/api/tree")[1])["feedback"]; assert fb["a.html"]["note"] == "2"
        # Host/Origin 검증
        assert req(base, "/api/state", host="evil.com")[0] == 403
        assert req(base, "/api/open", {"path": v}, origin="http://evil.com")[0] == 403
        assert s.server_address[0] == "127.0.0.1"
    finally:
        s.shutdown()
print("OK")
