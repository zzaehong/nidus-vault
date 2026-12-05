import json, os, shutil, subprocess, tempfile, threading, urllib.error, urllib.request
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
        assert files == ["a.html", "link.txt", "sub/n.md"], files   # 트리는 이후 파일 추가 전에 확인
        assert req(base, "/raw/a.html")[1] == b"<p>hi</p>"
        assert json.loads(req(base, "/api/file?path=sub/n.md")[1])["text"] == "# T"
        b = json.loads(req(base, "/api/browse?path=" + v)[1]); assert b["dirs"] == ["sub"]
        # 경로 이탈 차단: .., 인코딩된 .., 절대경로, 심볼릭 링크
        for p in ("/raw/../secret.txt", "/raw/%2e%2e/secret.txt", "/raw/..%2fsecret.txt", "/raw/link.txt",
                  "/api/file?path=../secret.txt", "/api/file?path=" + out, "/api/file?path=link.txt"):
            c, body = req(base, p); assert c == 404 and b"SECRET" not in body, (p, c)
        assert req(base, "/api/feedback", {"path": "../secret.txt", "note": ""})[0] == 400
                # 피드백: append-only, 원본 불변
        for n in ("1", "2"):
            assert req(base, "/api/feedback", {"path": "a.html", "note": n})[0] == 200
        assert "status" not in json.loads(req(base, "/api/tree")[1])["feedback"]["a.html"]
        assert open(v + "/a.html").read() == "<p>hi</p>"
        assert len(open(v + "/.nidus-feedback.jsonl").read().splitlines()) == 2
        fb = json.loads(req(base, "/api/tree")[1])["feedback"]; assert fb["a.html"]["note"] == "2"
        # id·reply_to
        notes = json.loads(req(base, "/api/tree")[1])["notes"]
        ids = [n["id"] for n in notes]; assert len(ids) == 2 and len(set(ids)) == 2 and "reply_to" not in notes[0]
        c, body = req(base, "/api/feedback", {"path": "a.html", "note": "답", "reply_to": ids[0]})
        assert c == 200 and json.loads(body)["reply_to"] == ids[0]
        assert req(base, "/api/feedback", {"path": "a.html", "note": "x", "reply_to": "nope"})[0] == 400
        assert req(base, "/api/feedback", {"path": "a.html", "note": "  "})[0] == 400
        # 최근 문서: mtime 내림차순, 피드백 파일 제외
        os.utime(v + "/a.html", (1000, 1000)); os.utime(v + "/sub/n.md", (3000, 3000)); os.utime(v + "/link.txt", (2000, 2000))
        assert [x["path"] for x in json.loads(req(base, "/api/recent")[1])["files"]] == ["sub/n.md", "a.html"]  # link.txt는 vault 밖이라 제외
        # 검색: 내용·파일명·스니펫, 바이너리 제외, vault 밖(symlink) 제외
        open(v + "/bin.dat", "wb").write(b"\0\0needle"); open(v + "/big.txt", "w").write("needle" + "x" * 1_100_000)
        open(v + "/doc.txt", "w").write("앞 needle 뒤")
        h = json.loads(req(base, "/api/search?q=NEEDLE")[1])["hits"]
        assert [x["path"] for x in h] == ["doc.txt"] and "needle" in h[0]["snippet"], h
        assert [x["path"] for x in json.loads(req(base, "/api/search?q=n.md")[1])["hits"]] == ["sub/n.md"]
        assert json.loads(req(base, "/api/search?q=SECRET")[1])["hits"] == []
        assert json.loads(req(base, "/api/search?q=")[1])["hits"] == []
        # Host/Origin 검증
        assert req(base, "/api/state", host="evil.com")[0] == 403
        assert req(base, "/api/open", {"path": v}, origin="http://evil.com")[0] == 403
        assert s.server_address[0] == "127.0.0.1"
    finally:
        s.shutdown()
# 마크다운 렌더러(node로 실제 실행): 렌더 + XSS 이스케이프
if shutil.which("node"):
    js = app.MD_JS + r"""
const ok=(c,m)=>{if(!c){console.error("FAIL",m);process.exit(1)}};
const R=mdToHtml;
let h=R("---\ntitle: x\n---\n# 제목\n\n- a\n  - b\n- [x] done\n- [ ] todo\n\n> 인용 `c<d>`\n\n|h1|h2|\n|--|--|\n|1|**2**|\n\n[ok](https://e.com) [rel](a/b.md)");
ok(h.includes('<details class="fm">')&&h.includes("<h1>제목</h1>"),"fm/h1");
ok(/<ul><li>a<ul><li>b<\/li><\/ul><\/li>/.test(h),"nested");
ok(h.includes('checkbox" disabled checked')&&h.includes('checkbox" disabled>'),"checkbox");
ok(h.includes("<blockquote>")&&h.includes("<code>c&lt;d&gt;</code>"),"quote/code");
ok(h.includes("<th>h1</th>")&&h.includes("<td><b>2</b></td>"),"table");
ok(h.includes('href="https://e.com"')&&h.includes('href="a/b.md"'),"links");
for(const x of ["<script>alert(1)</script>","<img src=x onerror=alert(1)>","[x](javascript:alert(1))","[x](JaVa\nscript:alert(1))","[x](data:text/html,hi)","`<script>`","```\n<script>\n```","| <b> |\n|--|\n| <i> |","> <u>","- <svg onload=1>","---\n<script>\n---\nx","[a](\"onmouseover=\"alert(1))","[x](&#106;avascript&colon;alert(1))"]){
 const o=R(x),rest=o.replace(/<\/?(b|i|s|code|pre|p|table|thead|tbody|tr|th|td|blockquote|ul|ol|li|details|summary|hr|a|h\d)( href="[^"<>]*")?( data-md="1")?( class="fm")?>/g,"");
 ok(!rest.includes("<")&&!/href="\s*(javascript|data|vbscript)/i.test(o)&&!/href="[^"]*:/.test(o.replace(/href="(https?|mailto):[^"]*"/g,"")),x+" => "+o)}
console.log("md ok")"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0 and "md ok" in r.stdout, r.stderr + r.stdout
print("OK")
