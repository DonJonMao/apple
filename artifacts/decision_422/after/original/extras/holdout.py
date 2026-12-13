"""Run from this directory with patched application, tests and tools available to Python. No real data."""
import gzip,json,os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import datetime
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE, FLY, _items, training_clock
from tests.integration.test_monthly_followup_handoff import _clock
from tests.sleep_strength_fixture import import_sleep
from tools.weekly_replay import issue
from tests.weekly_fixture import END,ZONE
import pretraining_replay as rpt
base=Path.cwd()
dates=('2026-11-10','2026-11-16','2026-11-21','2026-11-25')
rows={}
def run(key,values, *, prep=False,change=None,sleep=None,day=None):
    with closing(rpt.Repository(key+'.db')) as repo:
        seed=rpt.seed_judgment_user(repo,publication_dates=dates,bench=values[0],incline=values[1],fly=values[2],incline_last_after=10)
        svc=rpt.TrainingService(repo)
        if prep:
            with patch('healthzip.workflows.period_report.datetime',_clock(END)):
                prior=issue(repo,{'cutoff_time':END,'timezone':ZONE,'selection_context':{}})
                (base/(key+'.md')).write_text(prior['markdown'])
        if sleep:import_sleep(repo,datetime.fromisoformat('2026-12-05T17:00:00+08:00'),sleep)
        with training_clock('2026-12-05T17:00:00+08:00'):
            session=svc.start_session(template_id=seed['templates'][CHEST])
        if change:
            row=session['exercises'][0]['sets'][0]
            with training_clock('2026-12-05T17:01:00+08:00'):
                svc.update_set_target(row['set_uuid'],{**row['planned'],**change},base_revision=row['revision'])
        rpt._save_state(repo,'2026-12-05T17:05:00+08:00',fatigue=0,pain='denied',muscle='chest')
        review=rpt._sign(repo,session,rpt.CHECK,key,base)
        actual=review['today_reading']
        rows[key]={'dates':dates,'reps':values,'prior_report':prep,'changed_plan':change,'sleep':sleep,'review':review}
        (base/'probes.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
        print(key,*(actual[k] for k in ['headline','brief','action','reason','reassess','body','followup']),flush=True)
with TemporaryDirectory() as temp:
    os.chdir(temp)
    for tag,values in {'plateau':((12,11,8,8),)*3,'turn':((6,7,12,10),(11,7,12,10),(11,11,11,10)),
                     'drop':((8,9,10,11),(13,12,10,8),(10,10,10,10))}.items():
        for prep in [False,True]:
            run(tag+str(prep),values,prep=prep,change={'load_value':65} if tag=='drop' else None)
    run('below_range',((7,6,6,6),)*3,change={'reps_min':10,'reps_max':12})
    run('above_range',((9,10,12,13),)*3,change={'reps_min':6,'reps_max':8})
    run('one_minute',((12,11,10,8),)*3,sleep=449)
with TemporaryDirectory() as temp:
    os.chdir(temp)
    run('in_range',((7,6,6,6),)*3,change={'reps_min':5,'reps_max':7})
    run('unchanged_sleep',((12,11,10,8),)*3,sleep=450)
    run('steadyTrue',((8,8,8,8),)*3,prep=True)
    run('drop_original',((8,9,10,11),(13,12,10,8),(10,10,10,10)),prep=True)
    run('bench_lower',((9,8,8,8),(11,11,11,11),(11,11,11,11)),change={'reps_min':10,'reps_max':12})
    run('bench_ok',((9,8,8,8),(11,11,11,11),(11,11,11,11)),change={'reps_min':7,'reps_max':9})
