import sys, os, runpy
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0,'/home/claude/handoff/work')
base=['x','/home/claude/handoff/src/outputs','/home/claude/handoff/work/sprites-solid.png','/home/claude/handoff/work/shot.png','/home/claude/handoff/out','--frames']
def scene(jarfile, scale):
    if jarfile: os.environ['JAR_FILE']=jarfile
    else: os.environ.pop('JAR_FILE',None)
    os.environ['JAR_SCALE']=str(scale)
    sys.argv=base[:]; ns=runpy.run_path('/home/claude/handoff/work/render_full.py')
    T,f=ns['run']('no-donation'); return f(T['popup']+2)
old=scene(None,.37); new=scene('/home/claude/handoff/work/jar-v3.png',.55)
box=(640,370,1000,600)
F=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',26)
c=Image.new('RGB',(1400,1325),(16,20,34)); d=ImageDraw.Draw(c)
for i,(p,label) in enumerate([('/home/claude/handoff/src/outputs/ghost-main-visual-v2/jar-design.png','Сейчас'),('/home/claude/handoff/work/jar-v3.png','Новая')]):
    j=Image.open(p).convert('RGBA'); bg=Image.new('RGBA',j.size,(30,36,58,255)); bg.alpha_composite(j)
    c.paste(bg.convert('RGB'),(110+i*700,50)); d.text((350+i*700,25),label,font=F,fill='#ffe7a3',anchor='mm')
for i,im in enumerate([old,new]):
    c.paste(im.crop(box).resize((700,448),Image.Resampling.LANCZOS),(i*700,670))
d.text((700,1140),'вверху сцена увеличена ×2, внизу — реальный размер на сайте',font=F,fill='#aab6cc',anchor='mm')
for i,im in enumerate([old,new]):
    c.paste(im.crop((720,440,940,590)),(240+i*700,1165))
c.save('/home/claude/handoff/frames/jar_compare.jpg', quality=92)
