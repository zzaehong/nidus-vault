#!/usr/bin/env python3
"""nidus-vault 앱: 폴더를 vault로 열어 문서를 검토·피드백하는 로컬 서버. 표준 라이브러리만."""
import json, mimetypes, os, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

CONFIG = os.path.expanduser("~/.nidus-vault.json")   # 최근 폴더만 로컬에 저장
FB = ".nidus-feedback.jsonl"
SKIP = {".git", "node_modules", "__pycache__", ".DS_Store"}
MAX_FILES, MAX_TEXT, MAX_NOTE = 5000, 1_000_000, 2000


def inside(root, rel):
    """vault 안의 실제 경로(심볼릭 링크 포함)면 절대경로, 아니면 None."""
    p = os.path.realpath(os.path.join(root, rel))
    r = os.path.realpath(root)
    return p if p == r or p.startswith(r + os.sep) else None


def tree(root):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP)
        for f in sorted(files):
            if f not in SKIP and len(out) < MAX_FILES:
                out.append(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/"))
    return out


def feedback(root):
    """path -> 마지막 항목. 깨진 줄은 건너뜀."""
    cur, p = {}, os.path.join(root, FB)
    if os.path.isfile(p):
        for line in open(p, encoding="utf-8", errors="replace"):
            try:
                e = json.loads(line)
                cur[e["path"]] = e
            except (ValueError, KeyError, TypeError):
                pass
    return cur


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def guard(self):
        """DNS rebinding·교차 출처 요청 차단."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        if host not in ("127.0.0.1", "localhost") or (origin and origin != "http://" + self.headers["Host"]):
            self.send(403, {"error": "forbidden"})
            return False
        return True

    def do_GET(self):
        if not self.guard():
            return
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        s, root = self.server, self.server.vault
        if u.path == "/":
            return self.send(200, PAGE, "text/html; charset=utf-8")
        if u.path == "/api/state":
            return self.send(200, {"vault": root, "recent": s.load().get("recent", []), "home": os.path.expanduser("~")})
        if u.path == "/api/browse":
            p = os.path.realpath(os.path.expanduser(q.get("path") or "~"))
            try:
                dirs = sorted(x for x in os.listdir(p) if not x.startswith(".") and os.path.isdir(os.path.join(p, x)))
            except OSError:
                return self.send(400, {"error": "열 수 없는 폴더"})
            return self.send(200, {"path": p, "parent": os.path.dirname(p), "dirs": dirs})
        if not root:
            return self.send(409, {"error": "vault 미선택"})
        if u.path == "/api/tree":
            return self.send(200, {"files": tree(root), "feedback": feedback(root)})
        if u.path in ("/api/file", "/raw") or u.path.startswith("/raw/"):
            rel = q.get("path", "") if u.path == "/api/file" else unquote(u.path[5:])
            p = inside(root, rel)
            if not p or not os.path.isfile(p):
                return self.send(404, {"error": "없음"})
            if u.path == "/api/file":
                with open(p, "rb") as fh:
                    data = fh.read(MAX_TEXT + 1)
                return self.send(200, {"text": data[:MAX_TEXT].decode("utf-8", "replace"), "truncated": len(data) > MAX_TEXT,
                                       "size": os.path.getsize(p), "mtime": os.path.getmtime(p)})
            ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
            with open(p, "rb") as fh:
                body = fh.read()
            # html은 iframe sandbox(출처 없음)로만 보여주고, 직접 열어도 스크립트가 API에 닿지 못하게 CSP로 막음
            self.send_response(200)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if ctype == "text/html":
                self.send_header("Content-Security-Policy", "sandbox allow-scripts")
            self.end_headers()
            return self.wfile.write(body)
        self.send(404, {"error": "없음"})

    def do_POST(self):
        if not self.guard():
            return
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.send(415, {"error": "json only"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 100_000:
                raise ValueError
            b = json.loads(self.rfile.read(n))
        except ValueError:
            return self.send(400, {"error": "잘못된 요청"})
        s, root = self.server, self.server.vault
        if self.path == "/api/open":
            p = os.path.realpath(os.path.expanduser(str(b.get("path", ""))))
            if not os.path.isdir(p):
                return self.send(400, {"error": "폴더가 아님"})
            s.vault = p
            c = s.load()
            c["recent"] = [p] + [x for x in c.get("recent", []) if x != p][:9]
            s.save(c)
            return self.send(200, {"vault": p})
        if self.path == "/api/feedback" and root:
            rel, note = str(b.get("path", "")), str(b.get("note", ""))[:MAX_NOTE]
            p = inside(root, rel)
            if not p or not os.path.isfile(p):
                return self.send(400, {"error": "잘못된 경로"})
            e = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "path": rel, "note": note}
            with open(os.path.join(root, FB), "a", encoding="utf-8") as fh:   # append-only
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")
            return self.send(200, e)
        self.send(404, {"error": "없음"})


class Server(ThreadingHTTPServer):
    def __init__(self, port=0, config=CONFIG, vault=None):
        super().__init__(("127.0.0.1", port), H)
        self.config, self.vault = config, vault

    def load(self):
        try:
            return json.load(open(self.config, encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save(self, c):
        try:
            json.dump(c, open(self.config, "w", encoding="utf-8"), ensure_ascii=False)
        except OSError:
            pass


PAGE = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nidus Vault</title>
<style>
:root{--bg:#fafafa;--fg:#222;--mut:#666;--card:#fff;--bd:#ddd;--ac:#1a56db}
@media(prefers-color-scheme:dark){:root{--bg:#121212;--fg:#e4e4e4;--mut:#999;--card:#1c1c1c;--bd:#333;--ac:#8ab4f8}}
*{box-sizing:border-box}
body{margin:0;height:100vh;display:flex;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,"Apple SD Gothic Neo",sans-serif}
#side{width:300px;min-width:200px;border-right:1px solid var(--bd);overflow:auto;padding:.6em;background:var(--card)}
#main{flex:1;display:flex;flex-direction:column;min-width:0}
#view{flex:1;overflow:auto;min-height:0}
#view iframe,#view img{border:0;width:100%;height:100%;background:#fff}
#view img{object-fit:contain;height:auto;max-width:100%;width:auto}
.pad{padding:1em 1.5em;max-width:860px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--card);border:1px solid var(--bd);padding:.6em;border-radius:6px}
#fb{border-top:1px solid var(--bd);padding:.5em .8em;background:var(--card);display:flex;gap:.5em;align-items:center;flex-wrap:wrap}
#fb input[type=text]{flex:1;min-width:200px}
input,select,button{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--bd);border-radius:5px;padding:.3em .6em}
button{cursor:pointer}
details{margin-left:.7em}summary{cursor:pointer}
.f{display:block;padding:1px 4px;margin-left:.7em;cursor:pointer;overflow-wrap:anywhere;border-radius:4px}
.f:hover{background:var(--bg)}.f.on{background:var(--ac);color:var(--bg)}
.mut{color:var(--mut);font-size:12px}.ok{color:#198754}
li.d{cursor:pointer;list-style:none;padding:2px 0}
</style></head><body>
<div id="side"></div><div id="main"><div id="view"></div><div id="fb" hidden></div></div>
<script>
const $=id=>document.getElementById(id);
const el=(t,txt,cls)=>{const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e};
const api=(u,b)=>fetch(u,b?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)}:{}).then(r=>r.json());
const raw=p=>"/raw/"+p.split("/").map(encodeURIComponent).join("/");
let FILES=[],FB={},cur=null,VN="",VP="",OPEN=new Set();
const key=()=>"nv-open:"+VP;
function md(src){const root=el("div","","pad");let code=null,list=null;
 const flush=()=>{list=null};
 for(const line of src.split("\n")){
  if(line.startsWith("```")){if(code){root.appendChild(code);code=null}else{flush();code=el("pre","")}continue}
  if(code){code.textContent+=line+"\n";continue}
  const h=line.match(/^(#{1,6})\s+(.*)/),li=line.match(/^\s*[-*]\s+(.*)/);
  if(h){flush();root.appendChild(el("h"+h[1].length,h[2]))}
  else if(li){if(!list){list=el("ul");root.appendChild(list)}list.appendChild(el("li",li[1]))}
  else if(line.trim()){flush();root.appendChild(el("p",line))}else flush()}
 if(code)root.appendChild(code);return root}
async function chooser(path){const v=$("view");v.textContent="";$("fb").hidden=true;
 const st=await api("/api/state"),b=await api("/api/browse?path="+encodeURIComponent(path||st.vault||st.home));
 const box=el("div",null,"pad");box.appendChild(el("h2","vault 폴더 선택"));
 if(st.recent.length){box.appendChild(el("div","최근","mut"));st.recent.forEach(p=>{const a=el("a",p);a.href="#";a.style.display="block";a.onclick=e=>{e.preventDefault();openVault(p)};box.appendChild(a)})}
 const inp=el("input");inp.type="text";inp.value=b.path||"";inp.style.cssText="width:100%;margin:.6em 0";
 const go=el("button","이 경로로 이동");go.onclick=()=>chooser(inp.value);
 const use=el("button","이 폴더를 vault로 열기");use.onclick=()=>openVault(b.path);
 box.append(inp,go," ",use);
 if(b.error){box.appendChild(el("p",b.error))}else{
  const up=el("div","↑ 상위 폴더","d");up.style.cssText="cursor:pointer;margin-top:.6em";up.onclick=()=>chooser(b.parent);box.appendChild(up);
  b.dirs.forEach(d=>{const x=el("div","📁 "+d);x.style.cssText="cursor:pointer;padding:2px 0";x.onclick=()=>chooser(b.path+(b.path.endsWith("/")?"":"/")+d);box.appendChild(x)})}
 v.appendChild(box)}
async function openVault(p){const r=await api("/api/open",{path:p});if(r.error)return alert(r.error);cur=null;load()}
async function load(){const st=await api("/api/state");if(!st.vault)return chooser();VN=st.vault.split("/").pop();if(VP!==st.vault){VP=st.vault;try{OPEN=new Set(JSON.parse(localStorage.getItem(key())||"[]"))}catch(e){OPEN=new Set()}}
 const t=await api("/api/tree");FILES=t.files;FB=t.feedback;side();if(cur)show(cur,true);else{$("view").textContent="";$("fb").hidden=true;
  const f=FILES.find(x=>x.endsWith(".html"));if(f)show(f)}}
function side(){const S=$("side");S.textContent="";
 const top=el("div");top.appendChild(el("b",VN));const sw=el("button","폴더 변경");sw.style.marginLeft=".5em";sw.onclick=()=>chooser();top.appendChild(sw);S.appendChild(top);
 if(cur){const ps=cur.split("/");ps.pop();ps.forEach((_,i)=>OPEN.add(ps.slice(0,i+1).join("/")))}
 const nn=FILES.filter(f=>(FB[f]||{}).note).length;S.appendChild(el("div",FILES.length+"개 파일 · 메모 "+nn,"mut"));
 const root={};FILES.forEach(f=>{let n=root;const ps=f.split("/");ps.slice(0,-1).forEach(p=>n=n[p]??={});n[ps.at(-1)]=f});
 (function walk(n,parent,pre){Object.keys(n).sort((a,b)=>(typeof n[a]==="string")-(typeof n[b]==="string")||a.localeCompare(b)).forEach(k=>{
   if(typeof n[k]==="string"){const f=n[k],a=el("a",((FB[f]||{}).note?"✎ ":"")+k,"f"+(f===cur?" on":""));a.onclick=()=>show(f);parent.appendChild(a)}
   else{const id=pre+k,d=el("details"),s=el("summary",k);d.appendChild(s);d.open=OPEN.has(id);
   d.ontoggle=()=>{d.open?OPEN.add(id):OPEN.delete(id);try{localStorage.setItem(key(),JSON.stringify([...OPEN]))}catch(e){}};walk(n[k],d,id+"/");parent.appendChild(d)}})})(root,S,"")}
async function show(f,keep){cur=f;side();const v=$("view");v.textContent="";const ext=f.split(".").pop().toLowerCase();
 if(ext==="html"||ext==="htm"){const i=el("iframe");i.setAttribute("sandbox","allow-scripts");i.src=raw(f);v.appendChild(i)}
 else if(["png","jpg","jpeg","gif","webp","svg"].includes(ext)){const i=el("img");i.src=raw(f);v.appendChild(i)}
 else if(["md","markdown","txt","json","jsonl","csv","log","py","js","yaml","yml","toml","sh"].includes(ext)){
  const r=await api("/api/file?path="+encodeURIComponent(f));
  v.appendChild(ext==="md"||ext==="markdown"?md(r.text):Object.assign(el("pre",r.text),{className:"pad"}));
  if(r.truncated)v.appendChild(el("p","(1MB까지만 표시)","mut"))}
 else{const r=await api("/api/file?path="+encodeURIComponent(f)),b=el("div",null,"pad");
  b.appendChild(el("p",f));b.appendChild(el("p","크기 "+r.size+" B · 수정 "+new Date(r.mtime*1000).toLocaleString(),"mut"));
  const a=el("a","원본 열기");a.href=raw(f);a.target="_blank";b.appendChild(a);v.appendChild(b)}
 form(f)}
function form(f){const b=$("fb");b.hidden=false;b.textContent="";const e=FB[f]||{};
  const note=el("input");note.type="text";note.placeholder="피드백 메모";note.value=e.note||"";
 const save=el("button","저장");const msg=el("span",e.ts?"마지막 저장 "+e.ts:"","mut");
 save.onclick=async()=>{const r=await api("/api/feedback",{path:f,note:note.value});
  if(r.error)return alert(r.error);FB[f]=r;msg.textContent="저장됨 "+r.ts;side()};
 b.append(note,save,msg)}
load();
</script></body></html>
"""


def main(argv):
    folder = next((a for a in argv if not a.startswith("-")), None)
    s = None
    for port in (8765, 0):
        try:
            s = Server(port)
            break
        except OSError:
            pass
    if folder and os.path.isdir(folder):
        s.vault = os.path.realpath(folder)
    url = "http://127.0.0.1:%d/" % s.server_address[1]
    print("Nidus Vault:", url, "(Ctrl+C로 종료)")
    if "--no-open" not in argv:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main(sys.argv[1:])
