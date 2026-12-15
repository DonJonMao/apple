import pytest,sys,traceback,sqlite3
class Diagnose:
 def pytest_exception_interact(self,node,call,report):
    f=call.excinfo.traceback[-1].frame.f_locals
    if 'app' not in f:return
    app=f['app']
    print('metric',[(i.label,i.value) for i in app.metric])
    for key in ['error','exception','caption','info','markdown']:
        print(key,[i.value[:159] for i in getattr(app,key)][:15])
    print('route',app.radio(key='main_workspace').value)
    if 'isolated_workspace' in f:
        with sqlite3.connect(f['isolated_workspace']) as db:
            for sql in ['SELECT name,session_date,started_at FROM strength_session','SELECT set_type, completion_state, reps,ended_at FROM strength_set']:
                print('db',db.execute(sql).fetchall())
        import healthzip.analytics.workspace_summary as summary, healthzip.analytics.workspaces as spaces
        print('modules',summary.datetime,spaces.datetime)
        import healthzip.ui.overview as ov
        print('UI binding',ov.workspace_summary)
        print('now',summary.datetime.now(),spaces.datetime.now())
if __name__=='__main__':sys.exit(pytest.main(['-q','-p','no:cacheprovider',*sys.argv[1:]],plugins=[Diagnose()]))
