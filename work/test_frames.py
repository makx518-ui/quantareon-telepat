import sys, runpy
sys.argv=['render_full.py']+sys.argv[1:5]+['--frames']
ns=runpy.run_path('/home/claude/handoff/work/render_full.py')
T,f=ns['run'](sys.argv[4] if False else sys.argv[-2] if False else BR) if False else (None,None)
