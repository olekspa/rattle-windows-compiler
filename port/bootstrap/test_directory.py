"""Stress the address lookup on an immutable prefix of the real compiler survey."""
from emit_compiler import reach,out,win_layout,process
from join_survey import read
rows,needs,runtime=read(reach,True)
layout=win_layout.plan(rows.values(),sorted(runtime),main_item=reach/'SurveyMain.lines')
selected={layout.main_item,'function_item (callee 65285 C.no_args)'}
print(len(layout.items),'items,',len(layout.places_term),'characters, depth',layout.directory_depth,flush=True)
process(out/'compiler-large-directory',layout,probe_items=selected)
