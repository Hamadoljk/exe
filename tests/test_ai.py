import asyncio
import os
import unittest
from unittest.mock import patch
from src.ai import explain, AIUnavailable, _prompt

ROWS=[{'time':i*60,'open':1,'high':2,'low':0.5,'close':1.3} for i in range(70)]
TECH={'signal':'WAIT','indicators':{'RSI':50}}

class FakeResponse:
    def raise_for_status(self): pass
    def json(self): return {'choices':[{'message':{'content':'شرح مختصر'}}]}

class FakeClient:
    def __init__(self): self.calls=[]
    async def post(self,url,**kwargs):
        self.calls.append((url,kwargs))
        return FakeResponse()

class Tests(unittest.TestCase):
    def test_disabled(self):
        with patch.dict(os.environ,{'AI_ANALYSIS_ENABLED':'0','GROQ_API_KEY':'fake-key'}):
            with self.assertRaises(AIUnavailable): asyncio.run(explain(1,ROWS,TECH))
    def test_no_key(self):
        with patch.dict(os.environ,{'AI_ANALYSIS_ENABLED':'1','GROQ_API_KEY':'','GEMINI_API_KEY':'','OPENCODE_API_KEY':''}):
            with self.assertRaises(AIUnavailable): asyncio.run(explain(1,ROWS,TECH))
    def test_groq(self):
        c=FakeClient()
        with patch.dict(os.environ,{'AI_ANALYSIS_ENABLED':'1','AI_PROVIDER':'auto','GROQ_API_KEY':'fake-key','GROQ_MODEL':'openai/gpt-oss-20b','GEMINI_API_KEY':'','OPENCODE_API_KEY':''},clear=False):
            result=asyncio.run(explain(1,ROWS,TECH,selected='groq',client=c))
        self.assertEqual(result['provider'],'groq')
        self.assertEqual(result['technical_signal'],'WAIT')
        self.assertNotIn('fake-key',c.calls[0][1]['json']['messages'][0]['content'])
    def test_prompt_excludes_credentials(self):
        result=_prompt(1,ROWS,TECH)
        self.assertNotIn('token',result.lower())
        self.assertNotIn('cookie',result.lower())

if __name__=='__main__': unittest.main()
