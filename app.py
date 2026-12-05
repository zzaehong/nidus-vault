#!/usr/bin/env python3
"""nidus-vault 앱: 폴더를 vault로 열어 문서를 검토·피드백하는 로컬 서버. 표준 라이브러리만."""
import json, mimetypes, os, sys, threading, time, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

CONFIG = os.path.expanduser("~/.nidus-vault.json")   # 최근 폴더만 로컬에 저장
FB = ".nidus-feedback.jsonl"
SKIP = {".git", "node_modules", "__pycache__", ".DS_Store"}
MAX_FILES, MAX_TEXT, MAX_NOTE, MAX_HITS = 5000, 1_000_000, 2000, 100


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


def entries(root):
    """피드백 파일의 유효한 줄 전부(시간순). 깨진 줄은 건너뜀. 옛 줄의 status 등 여분 필드는 그대로 두고 UI가 무시."""
    out, p = [], os.path.join(root, FB)
    if os.path.isfile(p):
        for line in open(p, encoding="utf-8", errors="replace"):
            try:
                e = json.loads(line)
                e["path"], e["note"]
                out.append(e)
            except (ValueError, KeyError, TypeError):
                pass
    return out


def feedback(root):
    """path -> 마지막 항목."""
    return {e["path"]: e for e in entries(root)}


def readable(root, rel):
    p = inside(root, rel)
    return p if p and os.path.isfile(p) else None


def recent(root, n=50):
    r = [{"path": f, "mtime": os.path.getmtime(p)} for f in tree(root) if f != FB and (p := readable(root, f))]
    return sorted(r, key=lambda x: -x["mtime"])[:n]


def search(root, q):
    """파일명 + 텍스트 내용. 1MB 초과·바이너리 제외, vault 밖으로 나가는 링크 제외."""
    ql, out = q.lower(), []
    for rel in tree(root):
        p = readable(root, rel)
        if len(out) >= MAX_HITS or not p or rel == FB:
            continue
        snip = ""
        try:
            if os.path.getsize(p) <= MAX_TEXT:
                with open(p, "rb") as fh:
                    data = fh.read()
                if b"\0" not in data[:8192]:
                    t = data.decode("utf-8", "replace")
                    i = t.lower().find(ql)
                    if i >= 0:
                        snip = " ".join(t[max(0, i - 40):i + len(q) + 80].split())
        except OSError:
            continue
        if snip or ql in rel.lower():
            out.append({"path": rel, "name": ql in rel.lower(), "snippet": snip})
    return out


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
            es = entries(root)
            return self.send(200, {"files": tree(root), "feedback": {e["path"]: e for e in es}, "notes": es[-1000:]})
        if u.path == "/api/recent":
            return self.send(200, {"files": recent(root)})
        if u.path == "/api/search":
            return self.send(200, {"hits": search(root, q["q"][:200]) if q.get("q") else []})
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
            rel, note, rt = str(b.get("path", "")), str(b.get("note", ""))[:MAX_NOTE], b.get("reply_to")
            if not readable(root, rel) or not note.strip():
                return self.send(400, {"error": "잘못된 경로 또는 빈 메모"})
            if rt is not None and rt not in {e.get("id") for e in entries(root)}:
                return self.send(400, {"error": "reply_to 없음"})
            e = {"id": uuid.uuid4().hex[:12], "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "path": rel, "note": note}
            if rt:
                e["reply_to"] = rt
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
:root{--bg:#fafafa;--fg:#222;--mut:#666;--card:#fff;--bd:#ddd;--ac:#1a56db;--hv:#0000000d;--sel:#1a56db1f}
@media(prefers-color-scheme:dark){:root{--bg:#121212;--fg:#e4e4e4;--mut:#999;--card:#1c1c1c;--bd:#333;--ac:#8ab4f8;--hv:#ffffff12;--sel:#8ab4f833}}
*{box-sizing:border-box}
body{margin:0;height:100vh;display:flex;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,"Apple SD Gothic Neo",sans-serif}
#side{width:320px;min-width:220px;border-right:1px solid var(--bd);display:flex;flex-direction:column;background:var(--card)}
#pane{flex:1;overflow:auto;padding:.4em .5em}
.hd{padding:.6em .7em;display:flex;gap:.5em;align-items:center;justify-content:space-between}
.tabs{display:flex;border-bottom:1px solid var(--bd)}
.tabs button{flex:1;border:0;border-bottom:2px solid transparent;border-radius:0;background:none;padding:.4em 0}
.tabs button.on{border-bottom-color:var(--ac);color:var(--ac);font-weight:600}
#main{flex:1;display:flex;flex-direction:column;min-width:0}
#view{flex:1;overflow:auto;min-height:0}
#view iframe{border:0;width:100%;height:100%;background:#fff}
#view img{max-width:100%;display:block;margin:1em auto}
.pad{padding:1em 1.5em;max-width:860px}
.bar{padding:.4em 1em;border-bottom:1px solid var(--bd)}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--card);border:1px solid var(--bd);padding:.6em;border-radius:6px}
.md{line-height:1.7;overflow-wrap:anywhere}.md code{background:var(--hv);padding:0 .3em;border-radius:3px;font-family:ui-monospace,Menlo,monospace}
.md pre code{background:none;padding:0}.md blockquote{margin:.6em 0;padding:.1em 1em;border-left:3px solid var(--bd);color:var(--mut)}
.md table{border-collapse:collapse;display:block;overflow:auto}.md th,.md td{border:1px solid var(--bd);padding:.3em .7em}.md th{background:var(--card)}
.md ul,.md ol{padding-left:1.5em}.md a{color:var(--ac)}.fm{margin-bottom:1em}.fm summary{cursor:pointer;color:var(--mut)}
#fb{border-top:1px solid var(--bd);padding:.5em .8em;background:var(--card);display:flex;gap:.5em;align-items:center;flex-wrap:wrap}
#fb input[type=text]{flex:1;min-width:200px}
input,textarea,button{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--bd);border-radius:5px;padding:.3em .6em}
textarea,#pane input{width:100%;margin:.3em 0}
button{cursor:pointer}button:hover{background:var(--hv)}
details{margin-left:.9em;border-left:1px solid var(--bd);padding-left:.2em}#pane>details{margin-left:.2em}
summary{cursor:pointer;list-style:none;padding:2px 6px;border-radius:5px;overflow-wrap:anywhere}summary::-webkit-details-marker{display:none}
summary::before{content:"📁 "}details[open]>summary::before{content:"📂 "}
summary:hover,.f:hover,.it:hover{background:var(--hv)}
.f{display:block;padding:2px 6px;margin-left:.9em;cursor:pointer;overflow-wrap:anywhere;border-radius:5px;color:inherit;text-decoration:none}
.f.on,.it.on{background:var(--sel);color:var(--ac);font-weight:600}
.it{display:block;padding:.35em .6em;border-radius:6px;cursor:pointer;color:inherit;text-decoration:none}
.nm{font-weight:600}.sn{font-style:italic}
.note{border:1px solid var(--bd);border-radius:6px;padding:.4em .6em;margin:.4em 0;background:var(--bg)}.note a{color:var(--ac);cursor:pointer}
.note div.t{white-space:pre-wrap;overflow-wrap:anywhere}
.mut{color:var(--mut);font-size:12px;overflow-wrap:anywhere}
</style></head><body>
<div id="side"></div><div id="main"><div id="view"></div><div id="fb" hidden></div></div>
<script>
__MD__
const $=id=>document.getElementById(id);
const el=(t,txt,cls)=>{const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e};
const api=(u,b)=>fetch(u,b?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)}:{}).then(r=>r.json());
const raw=p=>"/raw/"+p.split("/").map(encodeURIComponent).join("/");
let FILES=[],FB={},NOTES=[],cur=null,VN="",VP="",OPEN=new Set(),TAB="tree",RAW=false,REPLY=null,QS="",TOK=0;
// vault별 UI 상태(localStorage)
const ls=(k,v)=>{try{if(v===undefined)return JSON.parse(localStorage.getItem(k+VP)||"null");localStorage.setItem(k+VP,JSON.stringify(v))}catch(e){return null}};
const saveUI=()=>ls("nv-ui:",{tab:TAB,cur:cur}),saveOpen=()=>ls("nv-open:",[...OPEN]);
const ICON={html:"🌐",htm:"🌐",md:"📝",markdown:"📝",png:"🖼",jpg:"🖼",jpeg:"🖼",gif:"🖼",webp:"🖼",svg:"🖼",json:"🧾",jsonl:"🧾",csv:"📊"};
const relTime=t=>{const s=Date.now()/1000-t;return s<60?"방금":s<3600?Math.floor(s/60)+"분 전":s<86400?Math.floor(s/3600)+"시간 전":Math.floor(s/86400)+"일 전"};
function fixLinks(c){c.querySelectorAll("a[data-md]").forEach(a=>{const h=a.getAttribute("href");a.removeAttribute("data-md");
 if(/^(https?:|mailto:)/i.test(h)){a.target="_blank";a.rel="noopener noreferrer";return}
 if(h[0]==="#")return;
 const base=cur.split("/").slice(0,-1);
 try{h.split("#")[0].split("?")[0].split("/").forEach(s=>{if(s==="..")base.pop();else if(s&&s!==".")base.push(decodeURIComponent(s))})}catch(e){}
 const p=base.join("/");a.href="#";a.onclick=e=>{e.preventDefault();if(FILES.includes(p))show(p)}})}
async function chooser(path){const v=$("view");v.textContent="";$("fb").hidden=true;
 const st=await api("/api/state"),b=await api("/api/browse?path="+encodeURIComponent(path||st.vault||st.home));
 const box=el("div",null,"pad");box.appendChild(el("h2","vault 폴더 선택"));
 if(st.recent.length){box.appendChild(el("div","최근","mut"));st.recent.forEach(p=>{const a=el("a",p);a.href="#";a.style.display="block";a.onclick=e=>{e.preventDefault();openVault(p)};box.appendChild(a)})}
 const inp=el("input");inp.type="text";inp.value=b.path||"";inp.style.cssText="width:100%;margin:.6em 0";
 const go=el("button","이 경로로 이동");go.onclick=()=>chooser(inp.value);
 const use=el("button","이 폴더를 vault로 열기");use.onclick=()=>openVault(b.path);
 box.append(inp,go," ",use);
 if(b.error){box.appendChild(el("p",b.error))}else{
  const up=el("div","↑ 상위 폴더");up.style.cssText="cursor:pointer;margin-top:.6em";up.onclick=()=>chooser(b.parent);box.appendChild(up);
  b.dirs.forEach(d=>{const x=el("div","📁 "+d);x.style.cssText="cursor:pointer;padding:2px 0";x.onclick=()=>chooser(b.path+(b.path.endsWith("/")?"":"/")+d);box.appendChild(x)})}
 v.appendChild(box)}
async function openVault(p){const r=await api("/api/open",{path:p});if(r.error)return alert(r.error);load()}
async function load(){const st=await api("/api/state");if(!st.vault)return chooser();
 if(VP!==st.vault){VP=st.vault;VN=VP.split("/").pop();OPEN=new Set(ls("nv-open:")||[]);const u=ls("nv-ui:")||{};TAB=u.tab||"tree";cur=u.cur||null}
 const t=await api("/api/tree");FILES=t.files;FB=t.feedback;NOTES=t.notes;
 if(cur&&!FILES.includes(cur))cur=null;
 chrome();
 if(cur)show(cur);else{$("view").textContent="";$("fb").hidden=true;const f=FILES.find(x=>/\.html?$/.test(x));if(f)show(f)}}
function chrome(){const S=$("side");S.textContent="";
 const hd=el("div",null,"hd");hd.appendChild(el("b",VN));const sw=el("button","폴더 변경");sw.onclick=()=>chooser();hd.appendChild(sw);
 const tabs=el("div",null,"tabs");
 [["tree","폴더"],["recent","최근"],["search","검색"],["fbk","소통"]].forEach(([k,n])=>{const b=el("button",n,k===TAB?"on":"");b.onclick=()=>{TAB=k;saveUI();chrome()};tabs.appendChild(b)});
 const P=el("div");P.id="pane";S.append(hd,tabs,P);pane()}
function pane(){const P=$("pane");P.textContent="";({tree:paneTree,recent:paneRecent,search:paneSearch,fbk:paneFbk})[TAB](P)}
function paneTree(P){
 if(cur){const ps=cur.split("/");ps.pop();ps.forEach((_,i)=>OPEN.add(ps.slice(0,i+1).join("/")));saveOpen()}
 const nn=FILES.filter(f=>(FB[f]||{}).note).length;P.appendChild(el("div",FILES.length+"개 파일 · 메모 "+nn,"mut"));
 const root={};FILES.forEach(f=>{let n=root;const ps=f.split("/");ps.slice(0,-1).forEach(p=>n=n[p]??={});n[ps.at(-1)]=f});
 (function walk(n,parent,pre){Object.keys(n).sort((a,b)=>(typeof n[a]==="string")-(typeof n[b]==="string")||a.localeCompare(b)).forEach(k=>{
   if(typeof n[k]==="string"){const f=n[k],a=el("a",(ICON[k.split(".").pop().toLowerCase()]||"📄")+" "+k+((FB[f]||{}).note?" ✎":""),"f"+(f===cur?" on":""));a.onclick=()=>show(f);parent.appendChild(a)}
   else{const id=pre+k,d=el("details");d.appendChild(el("summary",k));d.open=OPEN.has(id);
    d.ontoggle=()=>{d.open?OPEN.add(id):OPEN.delete(id);saveOpen()};walk(n[k],d,id+"/");parent.appendChild(d)}})})(root,P,"")}
function item(p,sub,snip){const a=el("a",null,"it"+(p===cur?" on":""));a.appendChild(el("div",p.split("/").pop(),"nm"));
 a.appendChild(el("div",p+(sub?" · "+sub:""),"mut"));if(snip)a.appendChild(el("div",snip,"mut sn"));a.onclick=()=>show(p);return a}
async function paneRecent(P){const r=await api("/api/recent");r.files.forEach(x=>P.appendChild(item(x.path,relTime(x.mtime))))}
function paneSearch(P){const i=el("input");i.type="search";i.placeholder="파일명·내용 검색";i.value=QS;const R=el("div");let t;
 const run=async()=>{QS=i.value.trim();R.textContent="";if(!QS)return;const r=await api("/api/search?q="+encodeURIComponent(QS));if(i.value.trim()!==QS)return;
  R.textContent="";r.hits.forEach(h=>R.appendChild(item(h.path,h.name?"파일명":"",h.snippet)));if(!r.hits.length)R.appendChild(el("div","결과 없음","mut"))};
 i.oninput=()=>{clearTimeout(t);t=setTimeout(run,250)};P.append(i,R);if(QS)run();i.focus()}
async function post(path,note,reply){if(!path||!note.trim())return false;
 const r=await api("/api/feedback",{path:path,note:note,reply_to:reply||undefined});if(r.error){alert(r.error);return false}
 REPLY=null;const t=await api("/api/tree");FB=t.feedback;NOTES=t.notes;if(TAB==="fbk"||TAB==="tree")pane();return r}
function paneFbk(P){const box=el("div",null,"note");box.appendChild(el("div",cur?"대상: "+cur:"문서를 먼저 여세요","mut"));
 if(REPLY){const c=el("a","↳ 답글 대상 "+REPLY+" (취소)");c.onclick=()=>{REPLY=null;pane()};box.appendChild(c)}
 const ta=el("textarea");ta.rows=3;ta.placeholder="AI에게 남길 메모";const b=el("button","메모 저장");
 b.onclick=()=>post(cur,ta.value,REPLY);box.append(ta,b);P.appendChild(box);
 const byId={};NOTES.forEach(n=>byId[n.id]=n);
 const card=(n,d)=>{const c=el("div",null,"note");c.style.marginLeft=Math.min(d,4)*12+"px";
  const a=el("a",n.path);a.onclick=()=>show(n.path);c.appendChild(a);
  c.appendChild(el("div",[n.ts,n.id].filter(Boolean).join(" · "),"mut"));c.appendChild(el("div",n.note,"t"));
  if(n.id){const r=el("a","답글");r.onclick=()=>{REPLY=n.id;pane()};c.appendChild(r)}
  P.appendChild(c);if(n.id&&d<8)NOTES.filter(k=>k.reply_to===n.id).forEach(k=>card(k,d+1))};
 NOTES.filter(n=>!n.reply_to||!byId[n.reply_to]).reverse().forEach(n=>card(n,0))}
async function show(f){const my=++TOK;cur=f;saveUI();if(TAB==="tree")pane();const v=$("view");v.textContent="";const ext=f.split(".").pop().toLowerCase();
 if(ext==="html"||ext==="htm"){const i=el("iframe");i.setAttribute("sandbox","allow-scripts");i.src=raw(f);v.appendChild(i)}
 else if(ICON[ext]==="🖼"){const i=el("img");i.src=raw(f);v.appendChild(i)}
 else if(["md","markdown","txt","json","jsonl","csv","log","py","js","yaml","yml","toml","sh"].includes(ext)){
  const r=await api("/api/file?path="+encodeURIComponent(f));if(my!==TOK)return;
  const isMd=ext==="md"||ext==="markdown";
  if(isMd){const bar=el("div",null,"bar"),tg=el("button",RAW?"렌더로 보기":"원문 보기");tg.onclick=()=>{RAW=!RAW;show(f)};bar.appendChild(tg);v.appendChild(bar)}
  const c=el("div",null,"pad"+(isMd&&!RAW?" md":""));
  if(isMd&&!RAW){c.innerHTML=mdToHtml(r.text);fixLinks(c)}else c.appendChild(el("pre",r.text));
  v.appendChild(c);if(r.truncated)v.appendChild(el("p","(1MB까지만 표시)","mut"))}
 else{const r=await api("/api/file?path="+encodeURIComponent(f));if(my!==TOK)return;const b=el("div",null,"pad");
  b.appendChild(el("p",f));b.appendChild(el("p","크기 "+r.size+" B · 수정 "+new Date(r.mtime*1000).toLocaleString(),"mut"));
  const a=el("a","원본 열기");a.href=raw(f);a.target="_blank";b.appendChild(a);v.appendChild(b)}
 form(f)}
function form(f){const b=$("fb");b.hidden=false;b.textContent="";const e=FB[f]||{};
 const note=el("input");note.type="text";note.placeholder="피드백 메모";
 const save=el("button","저장");const msg=el("span",e.note?"마지막 메모: "+e.note:"","mut");
 save.onclick=async()=>{const r=await post(f,note.value);if(r){note.value="";msg.textContent="저장됨 "+r.ts}};
 b.append(note,save,msg)}
load();
</script></body></html>
"""

MD_JS = r"""function esc(s){return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")}
function unesc(s){return s.replace(/&quot;/g,'"').replace(/&gt;/g,">").replace(/&lt;/g,"<").replace(/&amp;/g,"&")}
// 링크는 http(s)/mailto/상대경로만. 스킴(콜론이 첫 / ? # 앞에 있음)이 그 외면 버림
function safeUrl(u){u=u.trim();return /^(https?:|mailto:)/i.test(u)||!/^[^\/?#]*:/.test(u)?u:""}
function inl(s){const codes=[];
 s=s.replace(/`([^`]+)`/g,(_,c)=>{codes.push(c);return "\u0000"+(codes.length-1)+"\u0000"});
 s=esc(s);
 s=s.replace(/\[([^\]]*)\]\(([^)\s]*)\)/g,(_,t,u)=>{const k=safeUrl(unesc(u));return k?'<a href="'+esc(k)+'" data-md="1">'+t+"</a>":t});
 s=s.replace(/\*\*([^*]+)\*\*/g,"<b>$1</b>").replace(/(^|[^*])\*([^*\s][^*]*)\*/g,"$1<i>$2</i>").replace(/~~([^~]+)~~/g,"<s>$1</s>");
 return s.replace(/\u0000(\d+)\u0000/g,(_,i)=>"<code>"+esc(codes[i]||"")+"</code>")}
const LI=/^(\s*)([-*+]|\d+\.)\s+(.*)/,HR=/^\s*([-*_])(\s*\1){2,}\s*$/,SEP=/^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const cells=l=>l.trim().replace(/^\|/,"").replace(/\|$/,"").split("|").map(c=>c.trim());
function listHtml(items){let i=0;
 function lvl(ind){const tag=/\d/.test(items[i].mark)?"ol":"ul";let h="<"+tag+">";
  while(i<items.length&&items[i].ind>=ind){
   if(items[i].ind>ind){h+=lvl(items[i].ind);continue}
   let t=items[i++].text,cb="";const c=t.match(/^\[([ xX])\]\s+(.*)/);
   if(c){cb='<input type="checkbox" disabled'+(c[1]!==" "?" checked":"")+"> ";t=c[2]}
   h+="<li>"+cb+inl(t);if(i<items.length&&items[i].ind>ind)h+=lvl(items[i].ind);h+="</li>"}
  return h+"</"+tag+">"}
 return lvl(items[0].ind)}
function blocks(L){let h="",i=0;
 const start=l=>/^\s*```/.test(l)||/^#{1,6}\s/.test(l)||/^\s*>/.test(l)||LI.test(l)||HR.test(l);
 while(i<L.length){const l=L[i];
  if(!l.trim()){i++;continue}
  if(/^\s*```/.test(l)){const b=[];i++;while(i<L.length&&!/^\s*```/.test(L[i]))b.push(L[i++]);i++;h+="<pre><code>"+esc(b.join("\n"))+"</code></pre>";continue}
  let m=l.match(/^(#{1,6})\s+(.*)/);if(m){h+="<h"+m[1].length+">"+inl(m[2])+"</h"+m[1].length+">";i++;continue}
  if(HR.test(l)){h+="<hr>";i++;continue}
  if(/^\s*>/.test(l)){const b=[];while(i<L.length&&/^\s*>/.test(L[i]))b.push(L[i++].replace(/^\s*>\s?/,""));h+="<blockquote>"+blocks(b)+"</blockquote>";continue}
  if(l.includes("|")&&i+1<L.length&&SEP.test(L[i+1])&&L[i+1].includes("-")){
   const hd=cells(l);i+=2;let t="<table><thead><tr>"+hd.map(c=>"<th>"+inl(c)+"</th>").join("")+"</tr></thead><tbody>";
   while(i<L.length&&L[i].trim()&&L[i].includes("|"))t+="<tr>"+cells(L[i++]).map(c=>"<td>"+inl(c)+"</td>").join("")+"</tr>";
   h+=t+"</tbody></table>";continue}
  if(LI.test(l)){const it=[];
   while(i<L.length){const x=L[i].match(LI);
    if(x)it.push({ind:x[1].replace(/\t/g,"    ").length,mark:x[2],text:x[3]});
    else if(L[i].trim()&&/^\s/.test(L[i]))it[it.length-1].text+=" "+L[i].trim();
    else if(!L[i].trim()&&i+1<L.length&&LI.test(L[i+1])){}else break;
    i++}
   h+=listHtml(it);continue}
  const p=[];while(i<L.length&&L[i].trim()&&!(p.length&&start(L[i])))p.push(L[i++].trim());
  h+="<p>"+inl(p.join(" "))+"</p>"}
 return h}
function mdToHtml(src){src=src.replace(/\r/g,"").replace(/\u0000/g,"");let fm="";
 const m=src.match(/^---\n([\s\S]*?)\n---[ \t]*(\n|$)/);
 if(m){fm='<details class="fm"><summary>frontmatter</summary><pre>'+esc(m[1])+"</pre></details>";src=src.slice(m[0].length)}
 return fm+blocks(src.split("\n"))}
"""
PAGE = PAGE.replace("__MD__", MD_JS)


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
