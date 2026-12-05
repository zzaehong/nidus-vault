#!/usr/bin/env python3
"""html 문서 폴더 -> 정적 사이트(인덱스·검색·백링크). 표준 라이브러리만."""
import html, json, os, re, sys, datetime
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

PANEL_CSS = ("<style>.vault-panel{font:14px/1.6 system-ui,-apple-system,sans-serif;max-width:900px;margin:2em auto;"
             "padding:1em;border-top:1px solid #8884;color:#222;background:#fff}"
             "@media(prefers-color-scheme:dark){.vault-panel{color:#ddd;background:#1b1b1b}.vault-panel a{color:#8ab4f8}}"
             ".vault-panel a{overflow-wrap:anywhere}</style>")


class Doc(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.links, self.text, self.title = {}, [], [], ""
        self._skip = self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("name") in ("title", "summary", "review", "tags"):
            self.meta[a["name"]] = a.get("content") or ""
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag in ("script", "style"):
            self._skip = True
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = False
        elif tag == "title":
            self._in_title = False

    def handle_data(self, d):
        if self._in_title:
            self.title += d
        elif not self._skip:
            self.text.append(d)


def scan(src):
    docs = {}
    for root, _, files in os.walk(src):
        for f in files:
            if f.lower().endswith(".html"):
                p = os.path.join(root, f)
                rel = os.path.relpath(p, src).replace(os.sep, "/")
                with open(p, encoding="utf-8", errors="replace") as fh:
                    raw = fh.read()
                d = Doc()
                d.feed(raw)
                m = d.meta
                docs[rel] = dict(
                    path=rel, raw=raw, links=d.links,
                    title=(m.get("title") or d.title or "").strip() or rel,
                    summary=m.get("summary", "").strip(), review=m.get("review", "").strip(),
                    tags=[t.strip() for t in m.get("tags", "").split(",") if t.strip()],
                    date=datetime.date.fromtimestamp(os.path.getmtime(p)).isoformat(),
                    text=re.sub(r"\s+", " ", " ".join(d.text)).strip()[:20000])
    return docs


def resolve(rel, href):
    """상대 .html 링크 -> 루트 기준 경로. 외부/앵커/비html이면 None."""
    u = urlsplit(href)
    if u.scheme or u.netloc or not u.path or not u.path.lower().endswith(".html"):
        return None
    t = os.path.normpath(os.path.join(os.path.dirname(rel), unquote(u.path))).replace(os.sep, "/")
    return t


def build(src, out):
    docs = scan(src)
    back = {k: [] for k in docs}
    broken = []
    for k, d in docs.items():
        for h in d["links"]:
            t = resolve(k, h)
            if t is None:
                continue
            if t in docs:
                if k != t and k not in back[t]:
                    back[t].append(k)
            else:
                broken.append({"from": k, "href": h})
    for k, d in docs.items():
        up = os.path.relpath("index.html", os.path.dirname(k) or ".").replace(os.sep, "/")
        items = "".join('<li><a href="%s">%s</a></li>' % (
            html.escape(os.path.relpath(b, os.path.dirname(k) or ".").replace(os.sep, "/")),
            html.escape(docs[b]["title"])) for b in sorted(back[k])) or "<li>없음</li>"
        panel = ('%s<div class="vault-panel"><a href="%s">&larr; 인덱스</a><h2>백링크</h2><ul>%s</ul></div>'
                 % (PANEL_CSS, html.escape(up), items))
        raw = d["raw"]
        i = raw.lower().rfind("</body>")
        raw = raw[:i] + panel + raw[i:] if i >= 0 else raw + panel
        dst = os.path.join(out, k)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write(raw)
    data = {"docs": [{k: d[k] for k in ("path", "title", "summary", "review", "tags", "date", "text")}
                     | {"back": sorted(back[d["path"]])} for d in sorted(docs.values(), key=lambda x: x["date"], reverse=True)],
            "broken": broken}
    js = json.dumps(data, ensure_ascii=True).replace("<", "\\u003c")
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(INDEX.replace("__DATA__", js))
    return docs, back, broken


INDEX = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Vault</title>
<style>
:root{--bg:#fafafa;--fg:#222;--mut:#666;--card:#fff;--bd:#ddd;--ac:#1a56db}
@media(prefers-color-scheme:dark){:root{--bg:#121212;--fg:#e4e4e4;--mut:#999;--card:#1c1c1c;--bd:#333;--ac:#8ab4f8}}
*{box-sizing:border-box}
body{margin:0;padding:1em;background:var(--bg);color:var(--fg);font:15px/1.6 system-ui,-apple-system,"Apple SD Gothic Neo",sans-serif;overflow-x:hidden}
main{max-width:900px;margin:0 auto}
a{color:var(--ac);overflow-wrap:anywhere}
input{width:100%;padding:.6em;font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--bd);border-radius:6px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:.7em 1em;margin:.6em 0;overflow-wrap:anywhere}
.mut{color:var(--mut);font-size:13px}
.tag{display:inline-block;border:1px solid var(--bd);border-radius:12px;padding:0 .6em;margin:.2em .3em .2em 0;font-size:13px;background:var(--card);color:var(--fg);cursor:pointer;font-family:inherit}
.tag.on{background:var(--ac);color:var(--bg)}
</style></head><body><main>
<h1>Vault</h1>
<input id="q" type="search" placeholder="검색 (제목·요약·본문)" aria-label="검색">
<div id="tags"></div><div id="count" class="mut"></div><div id="list"></div>
<h2>깨진 링크</h2><div id="broken"></div>
</main>
<script>
const D=JSON.parse(document.getElementById("data").textContent);
let tag=null;
const $=id=>document.getElementById(id);
function el(t,txt,cls){const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e}
function href(p){return "./"+p.split("/").map(encodeURIComponent).join("/")}
function tagBtns(){const box=$("tags");box.textContent="";
 [...new Set(D.docs.flatMap(d=>d.tags))].sort().forEach(t=>{const b=el("button",t,"tag"+(t===tag?" on":""));
  b.onclick=()=>{tag=tag===t?null:t;tagBtns();render()};box.appendChild(b)})}
function render(){const q=$("q").value.toLowerCase().trim(),L=$("list");L.textContent="";let n=0;
 D.docs.forEach(d=>{
  if(tag&&!d.tags.includes(tag))return;
  if(q&&!(d.title+" "+d.summary+" "+d.text).toLowerCase().includes(q))return;
  n++;const c=el("div",null,"card"),a=el("a",d.title);a.setAttribute("href",href(d.path));
  c.appendChild(a);
  c.appendChild(el("div",[d.date,d.review&&"review: "+d.review,"백링크 "+d.back.length].filter(Boolean).join(" · "),"mut"));
  if(d.summary)c.appendChild(el("div",d.summary));
  d.tags.forEach(t=>c.appendChild(el("span","#"+t,"mut")));
  L.appendChild(c)});
 $("count").textContent=n+" / "+D.docs.length+"개"}
$("q").addEventListener("input",render);
const B=$("broken");
if(!D.broken.length)B.appendChild(el("div","없음","mut"));
D.broken.forEach(b=>{const c=el("div",null,"card");const a=el("a",b.from);a.setAttribute("href",href(b.from));
 c.appendChild(a);c.appendChild(el("span"," → "+b.href));B.appendChild(c)});
tagBtns();render();
</script>
<script id="data" type="application/json">__DATA__</script>
</body></html>
"""

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: vault.py <문서폴더> <출력폴더>")
    s, o = map(os.path.abspath, sys.argv[1:])
    if o == s or o.startswith(s + os.sep) or s.startswith(o + os.sep):
        sys.exit("출력 폴더는 입력 폴더와 겹치면 안 됨")
    docs, back, broken = build(s, o)
    print("문서 %d개, 깨진 링크 %d개 -> %s/index.html" % (len(docs), len(broken), o))
