"""Pinned SDK import/serialization with an in-memory HTTP transport only."""
import importlib.metadata
import importlib.util
import json
import unittest


@unittest.skipUnless(importlib.util.find_spec('openai'), 'isolated pinned SDK environment required')
class AiSdkInstallationTests(unittest.TestCase):
    def test_pinned_responses_client_serializes_without_real_network(self):
        import httpx
        from openai import OpenAI

        self.assertEqual(importlib.metadata.version('openai'), '2.54.0')
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={
                'id': 'resp_synthetic', 'object': 'response', 'created_at': 0,
                'model': 'synthetic-model', 'status': 'completed',
                'output': [{'id': 'msg_synthetic', 'type': 'message', 'role': 'assistant',
                            'status': 'completed', 'content': [{'type': 'output_text',
                            'text': '{"ok":true}', 'annotations': []}]}],
            })

        with httpx.Client(transport=httpx.MockTransport(respond)) as http_client:
            with OpenAI(api_key='synthetic-not-a-secret', base_url='https://synthetic.invalid/v1',
                        http_client=http_client, max_retries=0) as client:
                result = client.responses.create(model='synthetic-model', store=False,
                    input=[{'role': 'user', 'content': 'SYNTHETIC DATA ONLY'}],
                    max_output_tokens=32, timeout=1,
                    text={'format': {'type': 'json_schema', 'name': 'synthetic_result',
                                    'strict': True, 'schema': {'type': 'object',
                                    'properties': {'ok': {'type': 'boolean'}},
                                    'required': ['ok'], 'additionalProperties': False}}})
        self.assertEqual(result.output_text, '{"ok":true}')
        self.assertEqual(len(requests), 1)
        self.assertEqual(str(requests[0].url), 'https://synthetic.invalid/v1/responses')
        payload = json.loads(requests[0].content)
        self.assertEqual(payload['model'], 'synthetic-model')
        self.assertFalse(payload['store'])
        self.assertTrue(payload['text']['format']['strict'])
        self.assertEqual(payload['input'][0]['content'], 'SYNTHETIC DATA ONLY')
