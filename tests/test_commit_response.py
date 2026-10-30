from pathlib import Path
import importlib.util
import sys
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('finn_commit_tests', root / 'finn_torget_mcp.py')
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


class CommitResponseTests(unittest.TestCase):
    def commit(self, status, body):
        with patch.object(m.api, '_run_safari_request_capture', return_value=status) as request, \
             patch.object(m.api, '_read', return_value=body):
            try:
                return m.api._post_item_body('123', 'private-etag', 'body.json', 'response.json')
            finally:
                request.assert_called_once()
                args = request.call_args.args[0]
                self.assertEqual(args[args.index('-w') + 1], '%{http_code}')

    def test_http_failures_are_reported_even_with_empty_or_json_body(self):
        for status in ('400', '401', '403', '412', '422', '500'):
            for body in ('', '{"message":"private fixture"}'):
                with self.subTest(status=status, body=body), self.assertRaises(RuntimeError) as caught:
                    self.commit(status, body)
                self.assertIn('HTTP ' + status, str(caught.exception))
                self.assertNotIn('private fixture', str(caught.exception))

    def test_no_content_success_is_allowed_for_readback(self):
        for status in ('204', '205'):
            self.assertEqual(self.commit(status, ''), {})

    def test_empty_other_success_is_unconfirmed(self):
        with self.assertRaisesRegex(RuntimeError, 'empty response with HTTP 200; outcome unconfirmed'):
            self.commit('200', '')

    def test_valid_json_success_is_preserved(self):
        self.assertEqual(self.commit('200', '{"violations":[]}'), {'violations': []})

    def test_invalid_json_and_unexpected_types_are_unconfirmed(self):
        for body in ('<html>private fixture</html>', '[]', 'null', '"private fixture"'):
            with self.subTest(body=body), self.assertRaises(RuntimeError) as caught:
                self.commit('200', body)
            self.assertIn('outcome unconfirmed', str(caught.exception))
            self.assertNotIn('private fixture', str(caught.exception))

    def test_validation_errors_do_not_echo_server_values(self):
        with self.assertRaisesRegex(RuntimeError, 'validation violations, HTTP 200') as caught:
            self.commit('200', '{"violations":[{"message":"private fixture"}]}')
        self.assertNotIn('private fixture', str(caught.exception))

    def test_missing_or_malformed_http_status_fails_closed(self):
        for status in ('', '000', 'private fixture', '200 extra'):
            with self.subTest(status=status), self.assertRaises(RuntimeError):
                self.commit(status, '{}')


if __name__ == '__main__':
    unittest.main()
