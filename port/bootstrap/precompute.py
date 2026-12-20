from emit_compiler import *
from repair import stage
layout=win_layout.plan(stage/'items',stage/'runtime-required',main_item=reach/'SurveyMain.lines')
process(out/'compiler-reverse',layout,precompute=out/'compiler-native')
