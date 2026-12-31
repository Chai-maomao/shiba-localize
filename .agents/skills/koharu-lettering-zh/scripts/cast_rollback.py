"""Local stage boundaries. Run only under the controller's job lock."""
from pathlib import Path
from uuid import uuid4
import os,re,sys
from cast_flow import check_path,clone,digest,editor,jobdir,load,lock,require,save,snapshot,Fault,retry_file_change

STAGES={
    'full':['SCOPE','READ','REVIEW','DESIGN','LOCALIZE','DONE'],
    'ja':['SCOPE','READ','REVIEW','DESIGN','DONE'],
    'md':['SCOPE','READ','DONE'],
    'localize':['SCOPE','LOCALIZE','DONE']
}

def remember_read(job,state):
    src=job/'A'
    _,files,sha=snapshot(src)
    token=uuid4().hex
    dest=job/('.read-'+token)
    clone(src,dest,files)
    require(snapshot(dest)[2]==sha,'CHANGED')
    state['read_snapshot']=token

def rename_unused(src,dst):
    def attempt():
        require(not os.path.lexists(dst),'CHANGED')
        src.rename(dst)
    retry_file_change(attempt)

def route(state):
    stages=STAGES[state['mode']]
    if not state.get('split_editors') or 'LOCALIZE' not in stages:return stages
    pos=stages.index('LOCALIZE')
    return stages[:pos]+['SPLIT','LOCALIZE','MERGE']+stages[pos+1:]

def reset(job,state,destination=None):
    """One locked change, one archive per affected stage, and a single final status write."""
    stages=route(state)
    current=stages.index(state['phase'])
    require(current>0,'ORDER')
    if destination is None:
        destination=stages[current-1]
    require(destination in stages[:current],'ORDER')
    moves=[]
    try:
        while state['phase']!=destination:
            reset_one(job,state,destination,moves)
        state.pop("milestones",None)
        save(job,state)
    except Exception:
        for src,dst in reversed(moves):
            if dst.exists() and not os.path.lexists(src):
                rename_unused(dst,src)
        raise

def reset_one(job,state,destination,moves):
    stages=route(state)
    current=state['phase']
    index=stages.index(current)
    require(index>0,'ORDER')
    target=stages[index-1]
    revision=state['version']
    edition=jobdir(job,state)
    archive=job/'回退存档'
    archive.mkdir(exist_ok=True)
    check_path(archive,True)
    token=uuid4().hex
    box=archive/(current+'-'+token)
    box.mkdir()
    save(box,state)
    def move(src,dst):
        rename_unused(src,dst)
        moves.append((src,dst))
    def stash(src):
        if os.path.lexists(src):
            check_path(src,src.is_dir())
            move(src,box/src.name)
    def keep_inputs(old,new):
        # Move a preserved input back from an archived stage. No image or map is opened.
        if os.path.lexists(old):
            check_path(old,old.is_dir())
            new.parent.mkdir(parents=True,exist_ok=True)
            move(old,new)
    def archive_stage():
        log=job/f".desk-{0 if current in ('SCOPE','READ') else revision:03}-{current}.jsonl"
        stash(log)
        stash(job/f".desk-answered-{current}")
        if current=='DONE':
            stash(job/'Token 用量.txt')
        elif current=='MERGE':
            stash(edition/'C')
            # Return material the binder archived, without reading the private page index.
            for part in ('对象一','对象二'):
                original=edition/part/'C'/'临时'/'汉化工作区'
                backup=edition/'收尾'/'归档'/part
                if not backup.is_dir() or not original.is_dir():continue
                for chain in (backup,original):
                    for link in [chain,*chain.parents]:
                        if link==edition:break
                        check_path(link,True)
                if (original/'原稿').is_dir():
                    check_path(original/'原稿',True)
                    for item in backup.iterdir():
                        if re.fullmatch(r'[0-9]{3}\.jpg',item.name) and not (original/'原稿'/item.name).exists():
                            keep_inputs(item,original/'原稿'/item.name)
                if (backup/'资料附页').is_dir() and not (original/'临时'/'资料附页').exists():
                    if (original/'临时').exists():check_path(original/'临时',True)
                    keep_inputs(backup/'资料附页',original/'临时'/'资料附页')
            state['active_part']=''
            state['remaining']=[]
        elif current=='LOCALIZE' and state.get('split_editors'):
            for key in ('对象一','对象二'):
                part=edition/key
                stash(part)
                if destination!='SPLIT' or not (box/key).is_dir():continue
                rel=Path('C')/'临时'/'汉化工作区'
                for name in ('原稿','附页.txt'):
                    keep_inputs(box/key/rel/name,box/'fresh'/key/rel/name)
                if (box/'fresh'/key).is_dir():move(box/'fresh'/key,part)
            state['remaining']=state.get('parts',[])
            state['active_part']=''
        elif current=='SPLIT':
            for key in ('S','对象一','对象二','日文合刊','收尾'):stash(edition/key)
            if state['mode']=='localize' or not state.get('model_led'):
                for key in ('原稿','附页','附页位置.txt'):
                    keep_inputs(box/'S'/key,box/'fresh'/key)
                if (box/'fresh').is_dir():move(box/'fresh',edition/'S')
            for key in ('parts','active_part','remaining'):state.pop(key,None)
        elif current=='LOCALIZE' and state['mode']=='full' and destination!='DESIGN':
            # The whole edition is about to be archived. Do not rebuild a copy only to discard it.
            check_path(edition,True)
            for p in edition.glob('.desk-last-*'):stash(p)
            stash(edition/'.desk-await.json')
            stash(edition/'C')
        elif current=='LOCALIZE':
            check_path(edition,True)
            workspace=editor(edition,state)
            old=check_path(edition/'C',True)
            new=box/'fresh'
            dest=new/'临时'/'汉化工作区'/'原稿'
            dest.parent.mkdir(parents=True)
            if state['mode']=='full':
                source=check_path(edition/'日文合刊',True)
            else:
                source=check_path(workspace/'原稿',True)
            files=sorted(p.name for p in source.iterdir())
            require(files and all(re.fullmatch(r'[0-9]{3}\.(jpg|png|webp|bmp|tif)',n) for n in files),'BOOK_FORMAT')
            h=digest(source,files)
            if state['mode']=='full':require(h==state['handoff']['album'],'INSERT_CHANGED')
            clone(source,dest,files)
            require(digest(dest,files)==h,'CHANGED')
            for p in edition.glob('.desk-last-*'):stash(p)
            stash(edition/'.desk-await.json')
            stash(old)
            move(new,edition/'C')
            for k in ('stripped','pruning','body_digest','study_files'):state.pop(k,None)
        elif current=='DESIGN':
            check_path(edition,True)
            # Approval after a rewind allocates a new version. The previous version
            # is outside all role workspaces, even when it contained partial output.
            stash(edition)
            for k in ('stripped','pruning','body_digest','study_files','workspace','insert_hashes','handoff','body_count','fingerprint','insert'):
                state.pop(k,None)
        elif current=='REVIEW' and destination!='SCOPE':
            ref=state.get('read_snapshot','')
            if state.get('model_led'):
                if re.fullmatch('[0-9a-f]{32}',ref):
                    original=check_path(job/('.read-'+ref),True)
                    a=check_path(job/'A',True)
                    from cast_relay import copy_assets
                    copy_assets(original,box/'fresh')
                    for name in ('人物.md','avatars'):
                        stash(a/name)
                        keep_inputs(box/'fresh'/name,a/name)
                return
            if ref:
                require(re.fullmatch('[0-9a-f]{32}',ref),'MISSING_CHECKPOINT')
                original=check_path(job/('.read-'+ref),True)
            else:
                prior=next((dst for src,dst in moves if src==edition),edition)
                require((prior/'B'/'input').is_dir(),'MISSING_CHECKPOINT')
                check_path(prior,True)
                check_path(prior/'B',True)
                original=check_path(prior/'B'/'input',True)
            _,files,sha=snapshot(original)
            a=check_path(job/'A',True)
            fresh=box/'fresh'
            clone(original,fresh,files)
            require(snapshot(fresh)[2]==sha,'CHANGED')
            stash(a/'人物.md')
            stash(a/'avatars')
            move(fresh/'人物.md',a/'人物.md')
            move(fresh/'avatars',a/'avatars')
        elif current=='READ':
            a=check_path(job/'A',True)
            check_path(a/'原稿',True)
            new=box/'fresh'
            new.mkdir()
            (new/'avatars').mkdir()
            stash(a)
            move(box/'A'/'原稿',new/'原稿')
            move(new,job/'A')
            state.pop('read_snapshot',None)
    archive_stage()
    state.update(phase=target,resume_phase=current,epoch=token)

def change(job,op,phase,version,epoch):
    check_path(job,True)
    with lock(job):
        state=load(job)
        require((state['phase'],state['version'],state.get('epoch',''))==(phase,version,epoch),'OLD_VERSION')
        if op=='reset':
            reset(job,state)
        elif op.startswith('to-'):
            reset(job,state,op[3:])
        elif op=='continue':
            path=route(state)
            nxt=state.get('resume_phase')
            require(nxt and phase!='REVIEW' and path.index(nxt)==path.index(phase)+1,'ORDER')
            state['phase']=state.pop('resume_phase')
            if state.get('split_editors') and nxt=='LOCALIZE':
                state['active_part']=next(iter(state.get('remaining',[])),'')
            if state.get('split_editors') and nxt=='SPLIT':
                (jobdir(job,state)/'S').mkdir(parents=True,exist_ok=True)
            save(job,state)
        else:raise Fault('ORDER')
        return state['phase']

if __name__=='__main__':
    try:
        print(change(Path(sys.argv[1]).absolute(),sys.argv[2],sys.argv[3],int(sys.argv[4]),sys.argv[5]))
    except Fault as e:
        print(e.args[0]);sys.exit(2)
    except Exception:
        print('CHECK_FILES');sys.exit(2)
