"""Validate exported data against the original local proof, never evaluate feedback HTML."""
from pathlib import Path
import json, sys, re, hashlib, os
from uuid import uuid4
from urllib.parse import unquote


def require(condition):
    if not condition:
        raise ValueError("mismatch")


def validate(reader, feedback):
    from review import read_feedback
    with reader.open("rb") as f:
        lead = f.read(1024*1024)
    if b'id="kr-config"' in lead:
        return read_feedback(feedback,reader)
    require(feedback.stat().st_size <= 1024*1024)
    val=json.loads(feedback.read_text(encoding="utf-8-sig"))
    require(val.get("format")=="lettering-fonts-1" and val.get("state") in ("draft","assigned"))
    found=re.search(r'<script type="application/json" id="(proof-data|data)">(.*?)</script>',
                    reader.read_text(encoding="utf-8-sig"),re.S)
    require(found)
    orig=json.loads(found[2])
    require(orig["title"]==val["title"] and orig["key"]==val["specimen"])
    mapping={m["id"]:m for m in val["mappings"]}
    require(len(mapping)==len(val["mappings"])==len(orig["groups"]))
    for g in orig["groups"]:
        row=mapping[g["key"]]
        require(isinstance(row["enabled"],bool) and (row["enabled"] or g.get("optional")))
        require(isinstance(row["font"],str) and len(row["font"])<=100 and not re.search(r'[\x00-\x1f\x7f]',row["font"]))
    if found[1]=="data":
        samples=[s for g in orig["groups"] for s in g["samples"]]
        require(len(val["placements"])==len(samples))
        for s,p in zip(samples,val["placements"]):
            require(p["group"] in mapping and all(p[k]==s[k] for k in ("page","file","box","use")))
        for key,m in mapping.items():
            require(m["samples"]==[i for i,p in enumerate(val["placements"]) if p["group"]==key])
    return val


def page_id(home,reader):
    relative=reader.resolve(strict=True).relative_to(home)
    return hashlib.sha256(relative.as_posix().encode("utf8")+b"\0"+reader.read_bytes()).hexdigest()


def waiting_pages(home, since, message=""):
    # A message may refer to a proof from an earlier turn without creating a question file.
    # Resolve mentions only against already-discovered local proofs. Never treat prose as a path.
    note=unquote(message.strip()).casefold()
    if not note:
        question=home/"待确认.txt"
        note=question.read_text(encoding="utf-8-sig").casefold() if question.is_file() and question.resolve().parent==home else ""
    matches, recent=[], []
    for parent in (home/"工作台校样",home,home/"交付"):
        if not parent.is_dir() or parent.resolve()!=parent:
            continue
        for p in parent.glob("*.htm*"):
            if p.suffix.lower() not in (".html",".htm") or not p.is_file() or p.resolve()!=p:
                continue
            if re.search(r"(?<![a-z0-9_-])"+re.escape(p.name.casefold())+r"(?![a-z0-9_.-])",note):
                matches.append(p)
            if since and p.stat().st_mtime>=since-1:
                recent.append(p)
    if not matches and re.search(r"\.html?(?![a-z0-9_-])",note):return []
    selected=matches or recent
    if message and len(matches)>1:
        current=[p for p in matches if p in recent]
        if current:selected=current
    return [page_id(home,p) for p in selected]


def atomic(path,data):
    temp=path.with_name("."+uuid4().hex+".tmp")
    try:
        with temp.open("x",encoding="utf8") as f:
            json.dump(data,f,ensure_ascii=False,indent=2)
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def main():
    home=Path(sys.argv[1])
    require(home.parts[-3:]==("C","临时","汉化工作区") and home.is_dir() and home.resolve(strict=True)==home)
    edition=home.parents[2]
    part=edition.name if edition.name in ("对象一","对象二") else ""
    revision=edition.parent if part else edition
    status=revision.parent/"status.json"
    def check_job():
        state=json.loads(status.read_text(encoding="utf-8-sig"))
        require(state["phase"]=="LOCALIZE" and revision.name==f'v{state["version"]:03}')
        if part:require(part in state.get("remaining", []))
    check_job()
    marker=edition/".desk-await.json"
    if sys.argv[2]=="--wait":
        message=sys.stdin.read(16000) if sys.argv[4:]==["--message"] else ""
        selected=waiting_pages(home,float(sys.argv[3]),message)
        atomic(marker,selected)
        print(len(selected))
        return
    reader,feedback=map(Path,sys.argv[2:4])
    require(reader.resolve(strict=True).is_relative_to(home))
    data=validate(reader,feedback)
    if data.get("format")=="lettering-fonts-1" and data["state"]=="draft":
        print("draft")
        return
    key=page_id(home,reader)
    pending=json.loads(marker.read_text(encoding="utf8")) if marker.exists() else []
    if pending and key not in pending and "--manual" not in sys.argv:
        print("other")
        return
    # The review page puts a new timestamp in each JSON or HTML export.
    normalized={k:v for k,v in data.items() if k!="exportedAt"}
    sig=hashlib.sha256((key+json.dumps(normalized,sort_keys=True,ensure_ascii=False)).encode("utf8")).hexdigest()
    target=home/"用户反馈"
    target.mkdir(exist_ok=True)
    require(target.resolve()==target)
    receipt=edition/(".desk-last-"+key)
    check_job()
    if receipt.is_file() and json.loads(receipt.read_text(encoding="utf8"))==sig:
        print("duplicate")
        return
    atomic(target/(uuid4().hex+".json"),data)
    atomic(receipt,sig)
    if data.get("format")=="lettering-fonts-1" and data.get("state")=="assigned":
        from font_usage import remember
        remember(data["mappings"])
    if key in pending:print("waiting")
    elif "--early" in sys.argv:print("early "+key)
    else:print("saved")


if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"skills/koharu-lettering-zh/scripts"))
    try: main()
    except Exception: sys.exit(2)
