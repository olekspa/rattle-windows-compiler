"""Recheck unsupported items and their new dependencies against the Windows overlay."""
from win_emit import project,expose,out,reach
from win_float import install
import names,survey
from names import evaluate,write
stage=out/'compiler-repair'
def repair():
    modules=project(stage)
    modules+=install(stage)
    write(names.src/'WindowsSurvey.antt',(reach/'src/WindowsSurvey.antt').read_text(encoding='utf8').replace('RattleMini.Control','Build.WinControl'))
    names.header=names.header.replace('from RattleMini.Survey use at, callee, first_need, survey, survey_runtime','from Build.WindowsSurvey use at, callee, first_need, survey, survey_runtime')
    rows={s.split(' ',5)[5]:s for s in (reach/'items').read_text(encoding='utf8').splitlines()}
    runtime=set((reach/'runtime-required').read_text().splitlines())
    todo={k for k,v in rows.items() if v.startswith(('stub ','missing '))}
    i=0
    while todo:
        group=sorted(todo)[:100]
        n=f'Repair{i}'
        expose(modules+['WindowsSurvey','Step'+n])
        lines=survey.parse(evaluate(n,'List String','survey Whole [ '+', '.join(group)+' ]',['Whole']))
        needs=set()
        found=set()
        for s in lines:
            if s.startswith('runtime '):runtime.add(s[8:])
            elif s.startswith('needs '):needs.add(s[6:])
            elif s.startswith(('stub ','missing ')):print(s)
            else:
                k=s.split(' ',5)[5]
                rows[k]=s
                found.add(k)
        if found!=set(group):raise ValueError('unresolved items')
        todo.difference_update(found)
        todo.update(needs-rows.keys())
        print(len(rows),len(todo),'pending',flush=True)
        i+=1
    write(stage/'items',''.join(s+'\n' for s in sorted(rows.values(),key=lambda s:int(s.split()[1]))))
    write(stage/'runtime-required',''.join(s+'\n' for s in sorted(runtime)))
if __name__=='__main__':repair()
