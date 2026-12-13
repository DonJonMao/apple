"""Compare work slots in genuine HealthZIP 4.20 local pretraining issuances. No production changes."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing, chdir
from unittest.mock import patch
from tests import pretraining_fixture_419 as fixture
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
import json,gzip,hashlib
P=Path(__file__).resolve().parent

def prepare(repo,case,*,issue=True):
    spec=fixture.inputs('level')
    # For the same three workouts, only vary today's load on the selected planned slot.
    spec['sessions']={day:{fixture.BENCH: [10,10-i,8]} for i,day in enumerate(fixture.DAYS)}
    if '_plain' in case: spec['week']=False
    if '_pain' in case: spec['state']['pain']='reported'
    if '_tired' in case: spec['state']['fatigue']=3
    sets=spec['plan'][0]['targets']['sets']
    if case.startswith('first'):sets[0]['load_value']=55
    if case.startswith('third'):sets[2]['load_value']=55
    if case.startswith('two'):
        sets[1]['load_value']=55
        sets[2]['load_value']=50
    if case.startswith('gap'):
        sets[0]['reps_min']=11
        sets[0]['reps_max']=13
    # Patch only the synthetic test input provider.
    with patch.object(fixture,'inputs',return_value=spec):
        return fixture.scenario(repo,'level',issue=issue)
def run(case):
    with TemporaryDirectory() as temp,chdir(temp),closing(Repository(Path(temp)/'synthetic.db')) as repo:
        d=prepare(repo,case,issue=False)
        svc=TrainingService(repo)
        before=svc.get_session(d['session']['id'])
        review=fixture.sign(repo,d['session'])
        assert svc.get_session(d['session']['id'])==before
        raw=repo.one("SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review' AND event_id=?",(review['review_id'],))[0].encode()
        assert json.loads(raw)['review']==review
        (P/(case+'.json.gz')).write_bytes(gzip.compress(raw,mtime=0))
        if d['reports'] and case=='base':(P/'prior.md').write_text(d['reports'][0]['markdown'])
        action=review['actions'][0]
        targets=[x['target'] for x in action['original_plan']]
        assert [x['load_value'] for x in targets]==[x['load_value'] for x in d['inputs']['plan'][0]['targets']['sets']]
        card=review['today_reading']
        result={'sha256':hashlib.sha256(raw).hexdigest(),'inputs':d['inputs'],'plan':targets,'card':card}
        print(case,[x['load_value'] for x in targets],card['set_position'],card['action'],card['followup'] or card['brief'],card['reassess'],flush=True)
        return result
if __name__=='__main__':
    cases=['base','third','first','two','gap','base_plain','third_plain','first_plain','two_plain','third_pain','third_tired']
    results={k:run(k) for k in cases}
    (P/'summary.json').write_text(json.dumps(results,indent=2,ensure_ascii=False))
