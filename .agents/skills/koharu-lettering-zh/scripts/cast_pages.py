"""制页岗日文附页排版、插页清单和交付件核对。仅使用本机浏览器和定稿头像。"""
import base64
from html import escape
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from cast_trial import parse_layout
from cast_flow import check_path, snapshot, require, digest, picture, write, Fault, SKILL
from output_stage import output_stage


def text(value):
    require(isinstance(value, str) and value.strip(), "TEXT")
    return escape(value.strip())


def chunks(items, n):
    return [items[i:i+n] for i in range(0, len(items), n)]


CAPACITY={"people":6,"notes":6,"edges":5}

def plan(work, data, lang, limits=None):
    limits={} if limits is None else limits
    require(isinstance(limits,dict) and all(k in CAPACITY and type(n) is int and 1<=n<=CAPACITY[k] for k,n in limits.items()),"INSERT_PLAN")
    source = check_path(work / "layout.json").read_text(encoding="utf-8-sig")
    layout = parse_layout(source, data, lang)
    people, edges = layout["people"], layout["edges"]
    sheets = [("notice", [data["notice"]])] if lang == "ja" and data.get("notice") else []
    compact=5<=len(people)<=6 and all(len(p["body"])<=65 and len(p["title"])<=22
                                     and all(len(c)<=15 for c in p["captions"]) for p in people)
    sheets.extend(("people", group) for group in chunks(people, limits.get("people",6 if compact else 4)))
    sheets.extend(("notes", group) for group in chunks(layout["notes"], limits.get("notes",6)))
    sheets.extend(("edges", group) for group in chunks(edges, limits.get("edges",5)))
    return layout, sheets


def order(sheets, anchors=None):
    # Relationship notes precede the diagrams so that the final page is a diagram.
    groups = {"notice": [], "people": [], "edges": [], "notes": []}
    for i, (kind, _) in enumerate(sheets, 1):
        groups[kind].append(f"{i:03}.jpg")
    require(groups["people"] and (groups["notes"] or groups["edges"]), "INSERT_PLAN")
    out = dict(people=groups["people"], relations=groups["notes"] + groups["edges"],
               anchors=dict(anchors or {"people":1,"relations":"end"}))
    if groups["notice"]:
        require(len(groups["notice"]) == 1, "INSERT_PLAN")
        out["notice"] = groups["notice"]
        out["anchors"].setdefault("notice", out["anchors"]["people"])
    return out


def build(work, data, lang, limits=None):
    page, sheets = plan(work, data, lang, limits)
    labels = ({"people": "登場人物", "edges": "人物相関図", "notes": "人物関係の補足"}
              if lang == "ja" else {"people": "登场人物", "edges": "人物关系图", "notes": "人物关系补充"})
    names = {p["id"]: text(p["name"]) for p in page["people"]}

    def avatar(key, n=0):
        file = data["people"][key]["photos"][n]["file"]
        src = (work / "input" / file).read_bytes()
        ext = file.split(".")[-1].replace("jpg", "jpeg")
        return '<img src="data:image/' + ext + ';base64,' + base64.b64encode(src).decode() + '">'

    def person(p, i):
        k = p["id"]
        photos = "".join(f'<figure>{avatar(k, n)}<figcaption>{text(cap)}</figcaption></figure>'
                         for n, cap in enumerate(p["captions"]))
        heading = f'<div class="by"><i>{i:02}</i><h2>{names[k]}</h2><small>{escape(p["meta"])}</small></div>'
        bio = f'<b>{escape(p["title"].strip())}</b><p>{text(p["body"])}</p>'
        if not photos:
            return f'<article class="person text-only">{heading}<div>{bio}</div></article>'
        return f'<article class="person"><div class="photos">{photos}</div><div>{heading}{bio}</div></article>'

    def edge(e):
        def side(k):
            portrait = avatar(k) if data["people"][k]["photos"] else ""
            return f'<div class="side">{portrait}<h3>{names[k]}</h3></div>'
        return (f'<article class="edge">{side(e["a"])}<div class="via">{text(e["label"])}'
                f'<div class="arrow {"both" if e["mutual"] else ""}"></div></div>{side(e["b"])}</article>')

    css = (SKILL / "assets/cast.css").read_text(encoding="utf8")
    html = [f'<!doctype html><html lang="{lang}"><meta charset="utf-8">',
            """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">""",
            "<style>", css, "</style><body>"]
    count = 0
    folio = 0
    for kind, items in sheets:
        if kind == "notice":
            html.append(f'<section class="cast-notice" lang="ja"><p>{text(items[0])}</p></section>')
            continue
        folio += 1
        title = labels[kind] if kind != "notes" or page["edges"] else labels["edges"]
        html.append(f'<section><header><h1>{title}</h1><aside>{escape(page["lead"])}</aside></header>'
                    f'<main class="{kind} n{len(items)}">')
        for row in items:
            if kind == "people":
                count += 1
                html.append(person(row, count))
            elif kind == "edges":
                html.append(edge(row))
            else:
                html.append(f'<article class="memo">{text(row)}</article>')
        html.append(f'</main><footer><strong>{escape(page["warning"])}</strong><i>{folio:02}</i></footer></section>')
    html.append("""<script>
    function verify(){
      if (!document.querySelector("section")) return;
      const areas='header,aside,article,.by,figcaption,p,b,h3,.via,footer,strong,img';
      const sections=[...document.querySelectorAll('section')];
      const failures=[];
      for(const m of document.querySelectorAll('section main')){
        const rows=[...m.children];
        m.removeAttribute('style');
        const normal=m.clientHeight;
        m.classList.add('measure');
        const heights=rows.map(el=>Math.ceil(el.getBoundingClientRect().height)+14);
        m.classList.remove('measure');
        const need=heights.reduce((v,n)=>v+n,0);
        const total=Math.min(1410,Math.max(normal,need));
        if(need>1410) failures.push(rows[heights.indexOf(Math.max(...heights))]);
        m.style.height=total+'px';
        m.style.margin=((1410-total)/2)+'px 0';
        m.style.gridTemplateRows=heights.map(h=>(h+Math.max(0,total-need)/rows.length)+'px').join(' ');
      }
      const bad=failures.concat([...document.querySelectorAll(areas)].filter(n=>n.matches('img') ? !n.naturalWidth :
        (n.matches('article,header,footer,aside') && n.scrollHeight>n.clientHeight+4) || n.scrollWidth>n.clientWidth+2));
      if (document.getElementById('trial')) {
        for(const n of bad) n.style.outline='5px solid #d63031';
        return;
      }
      if(bad.length){
        const n=bad[0],s=n.closest('section'),row=n.closest('article');
        const field=n.matches('.by')?'by':n.matches('.via')?'via':n.tagName.toLowerCase();
        document.body.innerText='CAST_LAYOUT_OVERFLOW '+(sections.indexOf(s)+1)+' '+(row?[...s.querySelectorAll('article')].indexOf(row)+1:0)+' '+field;
      }
    }
    window.addEventListener('load',()=>{ verify(); document.fonts.ready.then(verify); });
    window.addEventListener('beforeprint',verify);
    </script></body></html>""")
    return "".join(html), len(sheets)


def render(work, preview=None):
    data,_,_=snapshot(work/"input")
    limits={}
    while True:
        try:
            render_once(work,preview,limits)
            return limits
        except Fault as exc:
            if len(exc.args)!=4 or exc.args[0]!="OVERFLOW" or exc.args[1]=="count" or exc.args[2]=="0": raise
            idx=int(exc.args[1])-1
            sheets=plan(work,data,"ja",limits)[1]
            if not 0<=idx<len(sheets): raise
            kind,items=sheets[idx]
            if len(items)<2:
                # Report the *actual* row after automatic pagination, before the
                # caller restores the previous layout. No manuscript access.
                if items and exc.args[2]=='1':
                    exc.row_kind,exc.row_item=kind,items[0]
                raise
            limits[kind]=(len(items)+1)//2

def render_once(work, preview, limits):
    import pymupdf
    require(work.name == "B", "DESIGN_ONLY")
    lang = "ja"
    data, _, key = snapshot(work / "input")
    code = digest(work, ["layout.json"])
    html, count = build(work, data, lang, limits)
    if preview is not None: preview(html)
    check = work / "pages"
    browser = next((x for x in (shutil.which("google-chrome"), shutil.which("chromium"),
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe") if x and Path(x).is_file()), None)
    require(browser, "BROWSER")
    # Only the published proof and images should inherit the book's ACL.
    with output_stage(work) as stage, tempfile.TemporaryDirectory(dir=work, ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        proof = stage / "proof.html"
        proof.write_text(html, encoding="utf8")
        pdf = root / "print.pdf"
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--disable-extensions",
                        "--disable-background-networking", "--no-first-run", "--no-pdf-header-footer",
                        "--host-resolver-rules=MAP * ~NOTFOUND", "--user-data-dir="+str(root / "profile"),
                        "--print-to-pdf="+str(pdf), proof.as_uri()], check=True, timeout=100,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        product = stage / "pages"
        product.mkdir()
        files = []
        with pymupdf.open(pdf) as doc:
            import re
            for pg in doc:
                issue=re.search(r"CAST_LAYOUT_OVERFLOW\s+(\d+)\s+(\d+)\s+(\w+)",pg.get_text())
                if issue: raise Fault("OVERFLOW",*issue.groups())
                require("CAST_LAYOUT_OVERFLOW" not in pg.get_text(),"OVERFLOW")
            if len(doc)!=count: raise Fault("OVERFLOW","count",count,len(doc))
            w, h = data["size"]
            for i, pg in enumerate(doc, 1):
                scale = pymupdf.Matrix((w-.05)/pg.rect.width, (h-.05)/pg.rect.height)
                pix = pg.get_pixmap(matrix=scale)
                require((pix.width, pix.height) == (w, h), "SIZE")
                files.append(f"{i:03}.jpg")
                pix.save(str(product / files[-1]), jpg_quality=98)
        require(snapshot(work / "input")[2] == key and digest(work, ["layout.json"]) == code, "CHANGED")
        write(product / "manifest.json", dict(input=key, copy=code, output=digest(product, files),
                                               limits=limits, placement=order(plan(work, data, lang, limits)[1], data["anchors"])))
        if check.exists():
            check_path(check, True)
            check.rename(work / ("previous-" + uuid4().hex[:10]))
        product.rename(check)
        os.replace(proof, work / "proof.html")
    verify(work, data, lang)


def verify(work, data, lang):
    pages = check_path(work / "pages", True)
    manifest = json.loads(check_path(pages / "manifest.json").read_text(encoding="utf8"))
    _, sheets = plan(work, data, lang,manifest.get("limits"))
    require(manifest.get("placement", order(sheets, data["anchors"])) == order(sheets, data["anchors"]), "INSERT_PLAN")
    require(manifest["input"] == snapshot(work / "input")[2], "INPUT_CHANGED")
    require(manifest["copy"] == digest(work, ["layout.json"]), "RENDER_AGAIN")
    files = [f"{i:03}.jpg" for i in range(1, len(sheets)+1)]
    require({p.name for p in pages.iterdir()} == set(files) | {"manifest.json"}, "EXTRA_FILES")
    for name in files:
        require(list(picture(pages / name, True)) == data["size"], "PAGE_SIZE")
    require(manifest["output"] == digest(pages, files), "RENDER_AGAIN")
    return files


if __name__ == "__main__":
    from cast_trial import explain, save_trial, repair_context
    work = Path(sys.argv[1]).resolve()
    from collections import deque
    preview = deque(maxlen=1)
    try:
        render(work, preview=preview.append)
        print("PROOF_READY")
    except Exception as exc:
        code, message, retry = explain(exc)
        if retry:
            hint=repair_context(exc,"")["hint"]
            print("NEEDS_EDIT",code,message,hint,"请在本岗修正后重新试排。",file=sys.stderr)
        else:
            print("BLOCKED",code,message,file=sys.stderr)
        if work.name == "B":
            try:
                raw = check_path(work / "layout.json").read_text(encoding="utf-8-sig")
                name = save_trial(work, raw, preview[-1] if preview else "", code, message)
                print(work / "工作台校样" / name, file=sys.stderr)
            except (OSError, Fault, UnicodeError):
                pass
        sys.exit(1)
