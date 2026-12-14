"""Fake numeric-loopback HTTP server only; no real model, installation or cloud."""
from contextlib import contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import time
import unittest
from unittest.mock import patch

from app.domain.document_register import local_ai
from app.domain.document_register.attachment_automation import _hash, plan_attachments


def context():
    result = {"contract_version": 1, "registry_revision": 2, "registry_fingerprint": "f" * 64,
              "policy": {"policy_id": "test", "version": "v1", "authority": "operator_workflow_only",
                         "allow_ai_proposals": True, "rules": []},
              "policy_sha256": "a" * 64,
              "documents": [{"document_id": "logical-1", "source_id": "file-1", "source_sha256": "b" * 64,
                             "pages": [1, 2], "provenance_sha256": "c" * 64, "document_type": "invoice",
                             "evidence": {"citation": "Synthetic invoice metadata"}}]}
    result["documents"][0]["provenance_sha256"] = _hash(result["documents"][0]["evidence"])
    result["policy_sha256"] = _hash(result["policy"])
    result["input_sha256"] = _hash(result)
    return result


def adapter(port, **changes):
    return local_ai.LocalLlamaAdapter(port=port, model_id="test-model", model_sha256="d" * 64,
                                     runtime_version="test-runtime", **changes)


def completion(request, identity):
    supplied = json.loads(request["messages"][1]["content"])
    proposal = {"decisions": [{"document_id": d["document_id"],
                               "action": "selected", "reason": "Synthetic local model proposal"} for d in supplied["documents"]]}
    return {"model": "test-model", "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(proposal)}}]}


@contextmanager
def server(factory=None, *, slow_headers=False, slow_body=False, status=200, chunked=False, extra_length=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            received = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.requests.append((self.path, received))
            self.server.authorizations.append(self.headers.get("Authorization"))
            result = factory(received) if factory else completion(received, adapter(self.server.server_port).identity)
            body = result if type(result) is bytes else json.dumps(result).encode()
            try:
                if slow_headers:
                    self.connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: ")
                    for _ in range(20):
                        time.sleep(0.03)
                        self.connection.sendall(b"a")
                    return
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                if chunked:
                    self.send_header("Transfer-Encoding", "chunked")
                else:
                    self.send_header("Content-Length", str(len(body) + extra_length))
                if status == 302:
                    self.send_header("Location", "https://example.invalid/cloud")
                self.end_headers()
                if chunked:
                    for start in range(0, len(body), 16):
                        if slow_body:
                            time.sleep(0.03)
                        chunk = body[start:start + 16]
                        self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                elif slow_body:
                    for byte in body:
                        time.sleep(0.03)
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                else:
                    self.wfile.write(body)
            except (OSError, ConnectionError):
                pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.requests = []
    httpd.authorizations = []
    thread = threading.Thread(target=lambda: httpd.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=1)


class LocalAITests(unittest.TestCase):
    def test_disabled_default_and_remote_url_config_never_requests(self):
        with server() as httpd:
            with self.assertRaisesRegex(local_ai.LocalAIError, "disabled"):
                adapter(httpd.server_port)(context())
            for bad in (True, "https://remote.example", "127.0.0.1:8080", 0, 65536):
                with self.assertRaises(local_ai.LocalAIError):
                    adapter(bad)
            with self.assertRaises(local_ai.LocalAIError):
                local_ai.LocalLlamaAdapter(port=httpd.server_port, model_id="https://remote.example/model",
                                          model_sha256="d" * 64, runtime_version="fixture")
            self.assertEqual(httpd.requests, [])

    def test_real_fake_http_transport_no_dns_proxy_and_fixed_schema(self):
        with server() as httpd:
            local = adapter(httpd.server_port, enabled=True)
            with patch.object(local_ai.socket, "getaddrinfo", side_effect=AssertionError("No DNS")), patch.dict("os.environ", {"HTTP_PROXY": "http://remote.invalid:8080"}):
                result = local(context())
            self.assertEqual(result["identity"], local.identity)
            self.assertEqual(result["decisions"][0]["action"], "selected")
            path, request = httpd.requests[0]
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(request["temperature"], 0)
            self.assertEqual(request["max_tokens"], 1024)
            self.assertEqual(request["chat_template_kwargs"], {"enable_thinking": False})
            self.assertFalse(request["stream"])
            self.assertNotIn("tools", request)
            self.assertEqual(request["response_format"]["type"], "json_schema")
            self.assertEqual(set(request["response_format"]), {"type", "json_schema"})
            self.assertEqual(request["response_format"]["json_schema"]["name"], "assessor_attachment_decisions")
            self.assertIs(request["response_format"]["json_schema"]["strict"], True)
            self.assertFalse(request["response_format"]["json_schema"]["schema"]["additionalProperties"])
            supplied = context()
            shown = json.loads(request["messages"][1]["content"])
            self.assertEqual(set(shown), {"policy", "documents"})
            from app.domain.document_register.rule_context import for_role
            system = request['messages'][0]['content']
            self.assertIn(for_role('document_assessment')['sha256'], system)
            self.assertIn('B/N', system)
            self.assertIn('dateOfValidity', system)
            self.assertEqual(set(shown["documents"][0]), {"document_id", "document_type", "pages", "evidence"})
            self.assertEqual(shown["policy"], supplied["policy"])
            self.assertEqual(shown["documents"][0]["evidence"], supplied["documents"][0]["evidence"])
            self.assertEqual(shown["documents"][0]["document_id"], "d1")
            self.assertEqual(result["decisions"][0]["document_id"], supplied["documents"][0]["document_id"])
            serialized_request = json.dumps(request)
            for hidden in (supplied["registry_fingerprint"], supplied["input_sha256"],
                           supplied["documents"][0]["source_sha256"], supplied["documents"][0]["provenance_sha256"],
                           local.identity["version"]):
                self.assertNotIn(hidden, serialized_request)
            self.assertEqual(result["input_sha256"], supplied["input_sha256"])
            for key in ("source_id", "source_sha256", "pages", "provenance_sha256"):
                self.assertEqual(result["decisions"][0][key], supplied["documents"][0][key])
            generated_schema = request["response_format"]["json_schema"]["schema"]["properties"]["decisions"]["items"]
            self.assertEqual(set(generated_schema["properties"]), {"document_id", "action", "reason"})
            self.assertEqual(generated_schema["properties"]["reason"]["maxLength"], 300)

    def test_redirect_rejected_without_following(self):
        with server(status=302) as httpd:
            with self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True)(context())
            self.assertEqual(len(httpd.requests), 1)

    def test_unknown_model_unfinished_tools_extra_output_rejected(self):
        mutations = [lambda r: r.update(model="other-model"),
                     lambda r: r["choices"][0].update(finish_reason="length"),
                     lambda r: r["choices"][0]["message"].update(tool_calls=[]),
                     lambda r: r["choices"].append(deepcopy(r["choices"][0]))]
        for mutate in mutations:
            def factory(request):
                result = completion(request, adapter(1).identity)
                mutate(result)
                return result
            with server(factory) as httpd, self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True)(context())

    def test_model_content_duplicate_keys_nan_malformed_extra_and_wrong_evidence(self):
        def content_factory(text):
            def factory(request):
                result = completion(request, adapter(1).identity)
                result["choices"][0]["message"]["content"] = text
                return result
            return factory
        for bad in ('{"x":1,"x":2}', '{"decisions":NaN}', '{"decisions":1e999}', "not-json"):
            with server(content_factory(bad)) as httpd, self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True)(context())
        for key, value in (("confirmed", True), ("source_sha256", "0" * 64), ("document_id", "foreign")):
            def factory(request):
                result = completion(request, adapter(1).identity)
                proposal = json.loads(result["choices"][0]["message"]["content"])
                proposal["decisions"][0][key] = value
                result["choices"][0]["message"]["content"] = json.dumps(proposal)
                return result
            with server(factory) as httpd, self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True)(context())

    def test_response_and_input_size_limits(self):
        with server(lambda _r: b"x" * (local_ai.MAX_BYTES + 1)) as httpd, self.assertRaises(local_ai.LocalAIError):
            adapter(httpd.server_port, enabled=True)(context())
        data = context()
        data["policy"]["oversized"] = "x" * local_ai.MAX_BYTES
        data["input_sha256"] = _hash({k: v for k, v in data.items() if k != "input_sha256"})
        with server() as httpd:
            with self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True)(data)
            self.assertEqual(httpd.requests, [])

    def test_absolute_deadline_blocks_slow_headers_and_body(self):
        for mode in ("headers", "body"):
            start = time.monotonic()
            with server(slow_headers=mode == "headers", slow_body=mode == "body") as httpd:
                with self.assertRaises(local_ai.LocalAIError):
                    adapter(httpd.server_port, enabled=True, timeout_seconds=0.12)(context())
            self.assertLess(time.monotonic() - start, 1)

    def test_concurrency_one_no_request_when_busy(self):
        with server() as httpd:
            self.assertTrue(local_ai._SLOTS.acquire(blocking=False))
            try:
                with self.assertRaisesRegex(local_ai.LocalAIError, "busy"):
                    adapter(httpd.server_port, enabled=True)(context())
            finally:
                local_ai._SLOTS.release()
            self.assertEqual(httpd.requests, [])

    def test_chunked_response_and_slow_chunked_absolute_deadline(self):
        with server(chunked=True) as httpd:
            result = adapter(httpd.server_port, enabled=True)(context())
            self.assertEqual(result["decisions"][0]["action"], "selected")
        with server(chunked=True, slow_body=True) as httpd:
            start = time.monotonic()
            with self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True, timeout_seconds=0.12)(context())
            self.assertLess(time.monotonic() - start, 1)

    def test_valid_json_in_truncated_content_length_is_rejected(self):
        with server(extra_length=20) as httpd:
            with self.assertRaisesRegex(local_ai.LocalAIError, "truncated_http_response"):
                adapter(httpd.server_port, enabled=True)(context())

    def test_token_budget_is_explicit_bounded_configuration(self):
        for invalid in (True, 0, 4097, "1024"):
            with self.assertRaises(local_ai.LocalAIError):
                adapter(1, max_tokens=invalid)
        with server() as httpd:
            adapter(httpd.server_port, enabled=True, max_tokens=512)(context())
            self.assertEqual(httpd.requests[0][1]["max_tokens"], 512)

    def test_ephemeral_api_key_header_only_and_crlf_configuration_rejected(self):
        key = "e" * 64  # synthetic test value, no actual credential
        with server() as httpd:
            local = adapter(httpd.server_port, enabled=True, api_key=key)
            result = local(context())
            self.assertEqual(httpd.authorizations, ["Bearer " + key])
            self.assertNotIn(key, json.dumps(httpd.requests))
            self.assertNotIn(key, json.dumps(local.identity))
            self.assertNotIn(key, json.dumps(result))
            for invalid in (True, key + "\r\nX-Injection: yes", "short", "E" * 64):
                with self.assertRaises(local_ai.LocalAIError) as caught:
                    adapter(httpd.server_port, api_key=invalid)
                self.assertNotIn(str(invalid), str(caught.exception))
            self.assertEqual(len(httpd.requests), 1)

    def test_connection_guard_runs_before_any_key_or_prompt_bytes(self):
        captured = []
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(1)
            def alien():
                conn, _address = listener.accept()
                with conn:
                    conn.settimeout(1)
                    captured.append(conn.recv(8192))
            thread = threading.Thread(target=alien, daemon=True)
            thread.start()
            seen = []
            def refuse(raw):
                seen.append((raw.getsockname(), raw.getpeername()))
                return False
            with self.assertRaises(local_ai.LocalAIError):
                adapter(listener.getsockname()[1], enabled=True, api_key="e" * 64,
                        connection_guard=refuse)(context())
            thread.join(timeout=1)
        self.assertEqual(len(seen), 1)
        self.assertEqual(captured, [b""])

    def test_guard_true_required_and_valid_guard_keeps_protocol(self):
        with server() as httpd:
            with self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True, connection_guard=lambda _raw: 1)(context())
            self.assertEqual(httpd.requests, [])
            result = adapter(httpd.server_port, enabled=True, connection_guard=lambda _raw: True)(context())
            self.assertEqual(result["decisions"][0]["action"], "selected")

    def test_context_revision_policy_and_evidence_binding_rejected_before_network(self):
        for field, value in (("registry_revision", True), ("registry_fingerprint", "invalid"),
                             ("contract_version", True), ("policy_sha256", "0" * 64)):
            data = context()
            data[field] = value
            data["input_sha256"] = _hash({k: v for k, v in data.items() if k != "input_sha256"})
            with server() as httpd:
                with self.assertRaises(local_ai.LocalAIError):
                    adapter(httpd.server_port, enabled=True)(data)
                self.assertEqual(httpd.requests, [])
        data = context()
        data["documents"][0]["evidence"]["citation"] = "changed"
        data["input_sha256"] = _hash({k: v for k, v in data.items() if k != "input_sha256"})
        with server() as httpd:
            with self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True)(data)
            self.assertEqual(httpd.requests, [])

    def test_opaque_original_ids_are_request_local_aliases_and_restored_exactly(self):
        data = context()
        original = "9" * 64
        data["documents"][0]["document_id"] = original
        other = deepcopy(data["documents"][0])
        other["document_id"] = "8" * 64
        other["pages"] = [3]
        data["documents"].append(other)
        data["input_sha256"] = _hash({k: v for k, v in data.items() if k != "input_sha256"})
        before = deepcopy(data)
        with server() as httpd:
            result = adapter(httpd.server_port, enabled=True)(data)
            request = httpd.requests[0][1]
            shown = json.loads(request["messages"][1]["content"])
            self.assertEqual([d["document_id"] for d in shown["documents"]], ["d1", "d2"])
            self.assertNotIn(original, json.dumps(request))
            self.assertEqual([d["document_id"] for d in result["decisions"]], [original, "8" * 64])
            self.assertEqual(result["decisions"][1]["pages"], [3])
            self.assertEqual(data, before)

    def test_forged_alias_duplicate_alias_and_original_id_echo_rejected(self):
        for identity in ("d2", "logical-1"):
            def forged(request):
                result = completion(request, adapter(1).identity)
                content = json.loads(result["choices"][0]["message"]["content"])
                content["decisions"][0]["document_id"] = identity
                result["choices"][0]["message"]["content"] = json.dumps(content)
                return result
            with server(forged) as httpd, self.assertRaises(local_ai.LocalAIError):
                adapter(httpd.server_port, enabled=True)(context())
        def duplicated(request):
            result = completion(request, adapter(1).identity)
            content = json.loads(result["choices"][0]["message"]["content"])
            content["decisions"].append(deepcopy(content["decisions"][0]))
            result["choices"][0]["message"]["content"] = json.dumps(content)
            return result
        with server(duplicated) as httpd, self.assertRaises(local_ai.LocalAIError):
            adapter(httpd.server_port, enabled=True)(context())

    def test_automation_integration_preserves_unknown_on_adapter_failure(self):
        documents = [{"document_id": "logical-1", "source_id": "file-1", "source_sha256": "b" * 64,
                      "document_type": "invoice", "pages": [1, 2], "provenance": {"candidate_id": "fixture"},
                      "registry_revision": 2, "registry_fingerprint": "f" * 64}]
        rules = context()["policy"]
        with server() as httpd:
            local = adapter(httpd.server_port, enabled=True)
            result = plan_attachments(documents, rules, ai_adapter=local, ai_identity=local.identity)
            self.assertEqual(result["engine"], "ai_assisted")
            self.assertEqual(result["documents"][0]["action"], "selected")
            self.assertFalse(result["confirmed"])
            self.assertFalse(result["can_send"])
        local = adapter(1)  # disabled: no connection and no fallback
        result = plan_attachments(documents, rules, ai_adapter=local, ai_identity=local.identity)
        self.assertEqual(result["documents"][0]["action"], "unknown")


if __name__ == "__main__":
    unittest.main()
