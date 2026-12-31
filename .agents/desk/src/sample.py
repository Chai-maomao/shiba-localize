import sys,json
from pathlib import Path
from shutil import copyfile
base=Path(sys.argv[1])
sys.path.insert(0,str(base/'.agents/skills/koharu-lettering-zh/scripts'))
import reader,review
d=base/'sample'
d.mkdir()
copyfile(base/'dummy.png',d/'demo.png')
html=reader.build({'title':'模拟','pages':[{'source':'demo.png','final':'demo.png'}]},d,d/'reader.html')
(d/'reader.html').write_text(html,encoding='utf8')
meta=review.data_block(d/'reader.html','kr-config')
feedback={k:meta[k] for k in ('schema','bookId','title','revision')}
feedback['marks']=[dict(meta['pages'][0],kind='arrow',points=[3,4,6,9],tip=[6,9],side='source',note='check',id='test')]
(d/'marks.json').write_text(json.dumps(feedback))
(d/'mismatch.json').write_text(json.dumps(dict(feedback,revision='other')))
tpl=(base/'.agents/skills/koharu-lettering-zh/assets/proof.html').read_text(encoding='utf-8-sig')
cfg=dict(key="x",title="font",fonts=[],groups=[dict(key="A",name="A",demo="测试",cue="cue",samples=[])])
(d/'fonts.html').write_text(tpl.replace("<!--PROOF_DATA-->",json.dumps(cfg)),encoding="utf8")
import base64
tpl=(base/'.agents/skills/koharu-lettering-zh/assets/grouped-proof.html').read_text(encoding='utf-8-sig')
picture="data:image/png;base64,"+base64.b64encode((base/'dummy.png').read_bytes()).decode('ascii')
cfg.update(key="grouped",faces=[])
cfg['groups'][0]['samples']=[dict(page=1,file='demo.png',box=[0,0,16,16],use='台词',zh='测试',caption='模拟',url=picture)]
(d/'grouped.html').write_text(tpl.replace("__DATA__",json.dumps(cfg)),encoding="utf8")
(d/'fonts.json').write_text(json.dumps(dict(format="lettering-fonts-1",title="font",specimen="x",state="assigned",mappings=[dict(id="A",font="Test",enabled=True)])))



from PIL import Image
from package_book import package
body=base/'body'
(body/'zh-cn').mkdir(parents=True)
for i in range(1,4):
    Image.new('RGB',(64,90),(i*70,0,0)).save(body/'zh-cn'/f'{i:03}.jpg')
package(body,'テスト',3)
