import os
import unittest
from unittest.mock import patch

from src.ai import explain, provider_diagnostics

class FakeResponse:
    def __init__(self,payload,status=200):
        self._payload=payload
        self.status_code=status
    def raise_for_status(self):
        return None
    def json(self):
        return self._payload

class FakeClient:
    def __init__(self):
        self.urls=[]
    async def post(self,url,**kwargs):
        self.urls.append(url)
        return FakeResponse({"choices":[{"message":{"content":"{\"frame\":60,\"summary\":\"ok\"}"}}]})

class AiFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_free_opencode_skips_to_groq(self):
        env={"AI_ANALYSIS_ENABLED":"1","OPENCODE_API_KEY":"x","OPENCODE_MODEL":"mimo-v2.5-free",
             "GROQ_API_KEY":"y","GROQ_MODEL":"llama-3.3-70b-versatile","GEMINI_API_KEY":""}
        with patch.dict(os.environ,env,clear=False):
            client=FakeClient()
            out=await explain(1,[],{"signal":"WAIT"},selected="opencode",client=client,prompt_override="x")
            self.assertEqual(out["provider"],"groq")
            self.assertEqual(client.urls,["https://api.groq.com/openai/v1/chat/completions"])
            self.assertEqual(provider_diagnostics()["opencode"]["status"],"external_free_unsupported")

    async def test_paid_opencode_uses_current_inference_endpoint(self):
        env={"AI_ANALYSIS_ENABLED":"1","OPENCODE_API_KEY":"x","OPENCODE_MODEL":"glm-5.3",
             "GROQ_API_KEY":"","GEMINI_API_KEY":""}
        with patch.dict(os.environ,env,clear=False):
            client=FakeClient()
            out=await explain(1,[],{"signal":"WAIT"},selected="opencode",client=client,prompt_override="x")
            self.assertEqual(out["provider"],"opencode")
            self.assertEqual(client.urls,["https://opencode.ai/inference/openai/v1/chat/completions"])
