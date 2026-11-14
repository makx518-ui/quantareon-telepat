import sys
sys.argv=['x','/home/claude/handoff/src/outputs','/home/claude/handoff/work/sprites-solid.png','/home/claude/handoff/work/shot.png','/home/claude/handoff/out','--frames']
sys.path.insert(0,'/home/claude/handoff/work')
import runpy
ns=runpy.run_path('/home/claude/handoff/work/render_full.py')
from PIL import Image
def sheet(br, specs, out, box=(450,300,1150,650), cols=3):
  T,f=ns['run'](br)
  ims=[]
  for s in specs:
    t=eval(s,{},T) if isinstance(s,str) else s
    ims.append(f(t).crop(box))
  w,h=ims[0].size
  c=Image.new('RGB',(w*cols,h*((len(ims)+cols-1)//cols)))
  for i,im in enumerate(ims): c.paste(im,((i%cols)*w,(i//cols)*h))
  c.save(out)
