"""Only reviewed native titles get a profile; no search endpoints are called."""
from copy import deepcopy
from unittest.mock import Mock
import unittest
from test_app_configuration import m, h

class AssignmentTests(unittest.TestCase):
    def test_assignment_resume_and_conflicts(self):
        rows={1:dict(radarrId=1,title='One',path='/data/media/movies/One/a.mkv',profileId=None),
              2:dict(radarrId=2,title='Two',path='/data/media/movies/Two/b.mkv',profileId=None)}
        writes=[]; interrupt=[True]
        def request(method,path,data=None,query=None,**kwargs):
            if path=='/system/languages/profiles':return [{'profileId':3,'name':'Reviewed'}]
            self.assertEqual(path,'/movies')
            if method=='GET':return {'data':[deepcopy(rows[query['radarrid[]']])]}
            self.assertEqual(method,'POST');self.assertTrue(kwargs['form'])
            writes.append(deepcopy(data));rows[data['radarrid'][0]]['profileId']=int(data['profileid'][0])
            if interrupt.pop() if interrupt else False:raise ConnectionError('Lost acknowledgement')
        api=Mock();api.request.side_effect=request
        reviewed=m.subtitle_plan(api,'movies',[1,2],3)
        with self.assertRaises(ConnectionError):m.subtitle_apply(api,[1,2],reviewed)
        m.subtitle_apply(api,[1,2],m.subtitle_plan(api,'movies',[1,2],3))
        m.subtitle_apply(api,[1,2],m.subtitle_plan(api,'movies',[1,2],3))
        self.assertEqual(len(writes),2)
        rows[2]['profileId']=4
        with self.assertRaises(h.SafetyError):m.subtitle_plan(api,'movies',[1,2],3)
