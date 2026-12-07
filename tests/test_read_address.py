import asyncio
from contextlib import contextmanager
from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator

root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('finn_address_tests', root / 'finn_torget_mcp.py')
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


class ReadAddressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = {tool.name: tool for tool in asyncio.run(m.mcp.list_tools())}

    def read(self, tool, arguments, data):
        @contextmanager
        def form(_):
            yield 'fixture.html'

        state = {'state': 'Aktiv', 'state_raw': 'ACTIVE', 'state_source': 'owner_by_id',
                 'publication_status': 'published', 'publication_status_verified': True}
        with patch.object(m, '_torget_owner_lookup', return_value=(200, {'id': '123'})) as owner, \
             patch.object(m, '_html_state', side_effect=form) as fetch, \
             patch.object(m.api, '_item_put_body_from_create_html', return_value=('123', None, data)), \
             patch.object(m, '_listing_state', return_value=state), \
             patch.object(m, '_request') as request, \
             patch.object(m, '_listing_search_metadata') as search:
            result = asyncio.run(m.mcp.call_tool(tool, arguments)).structured_content
        owner.assert_called_once_with('123')
        fetch.assert_called_once_with('123')
        request.assert_not_called()
        search.assert_not_called()
        errors = list(Draft202012Validator(self.tools[tool].output_schema).iter_errors(result))
        self.assertEqual(errors, [])
        return result

    def test_single_returns_complete_saved_address_without_additional_fetches(self):
        address = {'postalcode': '0001', 'postalname': 'Test location', 'country': 'NO',
                   'latitude': '1.25', 'longitude': 2.5, 'accuracy': 1,
                   'metadata': {'fixture': True}}
        data = {'title': 'Test', 'address': address}
        before = deepcopy(data)
        result = self.read('get_listing', {'listing_id': '123', 'include_description': False,
                           'include_search_metadata': False}, data)
        self.assertEqual(result['address'], address)
        self.assertEqual(data, before)

    def test_missing_null_empty_and_malformed_address(self):
        for data, expected in [({}, None), ({'address': None}, None),
                               ({'address': {}}, {}), ({'address': 'invalid'}, None)]:
            with self.subTest(data=data):
                result = self.read('get_listing', {'listing_id': '123',
                                   'include_search_metadata': False}, data)
                self.assertEqual(result['address'], expected)

    def test_many_field_selection_and_wildcard(self):
        address = {'postalcode': '0001', 'latitude': '0', 'longitude': '0'}
        for fields in (None, ['address'], ['*']):
            with self.subTest(fields=fields):
                arguments = {'listing_ids': ['123']}
                if fields is not None:
                    arguments['include_fields'] = fields
                result = self.read('get_listings_many', arguments,
                                   {'title': 'Test', 'address': address})
                listing = result['results'][0]['listing']
                if fields is None:
                    self.assertEqual(listing, {'id': '123', 'title': 'Test'})
                else:
                    self.assertEqual(listing['address'], address)
                    if fields == ['address']:
                        self.assertEqual(set(listing), {'id', 'title', 'address'})


if __name__ == '__main__':
    unittest.main()
