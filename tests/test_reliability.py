"""V3 regression checks: request contract and previously observed failure paths."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from labops.agent import Agent
from labops.model import Model
from labops.retrieval import Corpus
from labops.server import ROOT
from labops.store import Store
from test_core import FixtureModel

class ReliabilityTests(unittest.TestCase):
    def test_local_compatible_requests_constrained_json(self):
        env={"LABOPS_PROVIDER":"openai-compatible","LABOPS_BASE_URL":"http://127.0.0.1:11435/v1","LABOPS_MODEL":"test"}
        response={"choices":[{"message":{"content":'{"action":"clarify","reason":"missing evidence","question":"Which code?"}'}}],"usage":{"prompt_tokens":1,"completion_tokens":1}}
        with patch.dict(os.environ,env,clear=True),patch('labops.model.urllib.request.build_opener') as opener:
            opener.return_value.open.return_value=io.BytesIO(json.dumps(response).encode())
            model=Model();decision,_=model.decide([{"role":"user","content":"test"}])
            request=opener.return_value.open.call_args.args[0];body=json.loads(request.data)
            self.assertEqual(body['response_format']['type'],'json_schema')
            self.assertIn('excerpt_ids',body['response_format']['json_schema']['schema']['properties']['findings']['items']['required'])
            self.assertEqual(decision['action'],'clarify')
    def test_remote_compatible_requires_explicit_schema_opt_in(self):
        with patch.dict(os.environ,{"LABOPS_PROVIDER":"openai-compatible","LABOPS_BASE_URL":"https://example.invalid/v1"},clear=True):
            self.assertEqual(Model().structured_output,'off')
        with patch.dict(os.environ,{"LABOPS_STRUCTURED_OUTPUT":"invalid"},clear=True):
            self.assertRaises(ValueError,Model)
    def make_case(self,model,description='Repeated E17 with an amber indicator.'):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        store=Store(Path(temp.name)/'state.sqlite3');i=store.create('MIC-014',description)
        return store,i,Agent(store,Corpus(ROOT/'data/manuals'),model)
    def test_malformed_json_receives_format_feedback_and_can_recover(self):
        class InspectModel(FixtureModel):
            def decide(self,messages):
                if 'malformed' in messages[-1]['content']:
                    self.seen=True
                return super().decide(messages)
        model=InspectModel([{'action':'invalid','raw_response':'{broken'}, {'action':'clarify','question':'Which code?'}]);model.seen=False
        store,i,agent=self.make_case(model);result=agent.run(i)
        self.assertTrue(model.seen);self.assertEqual(result['status'],'needs_information')
        self.assertTrue(any(e['kind']=='output_validation' for e in result['events']))
        self.assertFalse(any(e['kind']=='guardrail' and e['payload'].get('attempted_action')=='invalid' for e in result['events']))
    def test_lowercase_error_requires_referenced_diagnostic(self):
        finish={'action':'finish','summary':'Inspect documented causes.','findings':[{'claim':'Two documented causes are cable strain and thermal protection.','source_id':'mc200:1','excerpt_ids':['mc200:1:s2']}]}
        model=FixtureModel([{'action':'read_source','source_id':'mc200:1'},finish,{'action':'clarify','question':'Need diagnostic evidence.'}])
        store,i,agent=self.make_case(model,'The camera disconnects after warm-up with error e17.')
        result=agent.run(i);self.assertEqual(result['status'],'needs_information');self.assertIsNone(result['proposal'])
        self.assertTrue(any('Unread diagnostic reference' in json.dumps(e['payload']) for e in result['events']))
    def history_case(self,max_steps):
        model=FixtureModel([{'action':'read_history'},{'action':'clarify','question':'What is the current code?'}])
        store,i,agent=self.make_case(model);old=store.create('MIC-014','Earlier real-style test fixture')
        store.update(old,status='rejected',result={'summary':'Earlier observation','findings':[]})
        agent.max_steps=max_steps;result=agent.run(i)
        self.assertEqual(result['result']['history_consulted'][0]['id'],old)
        self.assertEqual(result['result']['history_consulted'][0]['status'],'rejected')
        self.assertIsNone(result['ticket']);return result
    def test_clarification_preserves_actual_history_references(self):
        self.assertEqual(self.history_case(2)['result']['status'],'insufficient_evidence')
    def test_bounded_failure_preserves_actual_history_references(self):
        self.assertEqual(self.history_case(1)['result']['status'],'step_limit')
