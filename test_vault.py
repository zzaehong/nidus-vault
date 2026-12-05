import os, re, subprocess, sys, tempfile

def w(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(s)

with tempfile.TemporaryDirectory() as t:
    src, out = t + "/src", t + "/out"
    w(src + "/a.html", '<html><head><meta name="title" content="A 문서"><meta name="summary" content="요약A">'
      '<meta name="tags" content="x, y"><meta name="review" content="확인"></head>'
      '<body><a href="sub/b.html#h">b</a><a href="nope.html">깨짐</a><a href="https://e.com/z.html">외부</a></body></html>')
    w(src + "/sub/b.html", '<html><head><meta name="title" content="B"></head><body><a href="../a.html">a</a></body></html>')
    w(src + "/c.html", "<html><head><title>메타없음</title></head><body>&lt;script&gt;x</body></html>")
    r = subprocess.run([sys.executable, "vault.py", src, out], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    idx = open(out + "/index.html", encoding="utf-8").read()
    import json
    raw = re.search(r'id="data" type="application/json">(.*?)</script>', idx, re.S).group(1)
    data = json.loads(raw)
    ds = {d["path"]: d for d in data["docs"]}
    assert set(ds) == {"a.html", "sub/b.html", "c.html"}
    assert ds["a.html"]["title"] == "A 문서" and ds["a.html"]["summary"] == "요약A" and ds["a.html"]["tags"] == ["x", "y"]
    assert ds["c.html"]["title"] == "메타없음" and ds["c.html"]["back"] == []
    assert ds["sub/b.html"]["back"] == ["a.html"] and ds["a.html"]["back"] == ["sub/b.html"]
    assert data["broken"] == [{"from": "a.html", "href": "nope.html"}]
    assert "<" not in raw
    assert "https://" not in idx
    a = open(out + "/a.html", encoding="utf-8").read()
    b = open(out + "/sub/b.html", encoding="utf-8").read()
    assert 'href="sub/b.html"' in a.split("백링크")[1] or "sub/b.html" in a.split("백링크")[1]
    assert 'href="../a.html"' in b.split("백링크")[1]          # b <- a
    assert 'href="index.html"' in a and 'href="../index.html"' in b
    assert a.rstrip().endswith("</html>") and a.index("vault-panel") < a.rindex("</body>")
    assert open(src + "/a.html", encoding="utf-8").read().count("vault-panel") == 0
print("OK")
