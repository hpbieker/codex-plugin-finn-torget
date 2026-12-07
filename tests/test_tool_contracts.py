import asyncio
import base64
import importlib.util
import json
from pathlib import Path
from contextlib import contextmanager
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from jsonschema import Draft202012Validator
from pydantic import TypeAdapter, ValidationError

root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('finn_contract_tests', root / 'finn_torget_mcp.py')
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = {t.name: t for t in asyncio.run(m.mcp.list_tools())}

    def test_all_tools_publish_valid_output_schemas(self):
        for name, tool in self.tools.items():
            with self.subTest(tool=name):
                self.assertIsNotNone(tool.output_schema)
                Draft202012Validator.check_schema(tool.output_schema)
                Draft202012Validator.check_schema(tool.input_schema)

    def test_download_public_image_uses_gallery_order_and_deduplicates_sizes(self):
        url = "https://www.finn.no/recommerce/forsale/item/123"
        cdn = "https://images.finncdn.no/dynamic"
        body = f"""
            <script type="application/ld+json">
              {{"@type":"Product","sku":"123","name":"Staver",
                "image":"{cdn}/1280w/item/123/first"}}
            </script>
            <img srcset="{cdn}/1600w/item/123/first 1600w">
            <img srcset="{cdn}/1600w/item/123/second 1600w">
            <img src="{cdn}/142w/item/123/first">
            <img src="{cdn}/142w/item/999/unrelated">
        """.encode()
        downloaded = {"path": "/tmp/staver.jpg", "bytes": 15, "content_type": "image/jpeg"}
        with patch.object(m, "_request", return_value=(200, url, body)), \
                patch.object(m, "_download_image", return_value=downloaded) as download:
            listing = m.get_public_listing("123")
            self.assertEqual(listing["images"], [{"uri": "item/123/first"}, {"uri": "item/123/second"}])
            result = m.download_public_image("123", 2, "/tmp/staver.jpg")
            download.assert_called_once_with(f"{cdn}/original/item/123/second", "/tmp/staver.jpg")
            self.assertEqual(result["image_uri"], "item/123/second")
            with self.assertRaisesRegex(ValueError, "between 1 and 2"):
                m.download_public_image("123", 3, "/tmp/staver.jpg")

    def test_public_description_continues_past_show_more_control(self):
        url = "https://www.finn.no/recommerce/forsale/item/452708096"
        description = (
            "Swix Triac 4.0 Aero langrennsstaver i rød og hvit farge. "
            "Stavene har korkhåndtak og lett konstruksjon til klassisk eller skøyting. "
            "Passer til langrennstrening og konkurranse. "
            "Staven er 155 i gammel Swix lengde, men 150 i ny lengde."
        )
        before_toggle = description.split("Passer til langrennstrening", 1)[0].rstrip()
        after_toggle = "Passer til langrennstrening og konkurranse. Staven er 155 i gammel Swix lengde, men 150 i ny lengde."
        body = f'''<script type="application/ld+json">{{"@type":"Product","sku":"452708096","name":"Swix Triac 4.0 Aero stav"}}</script>
            <div data-testid="description">{before_toggle}<button data-testid="toggle-description">Vis hele beskrivelsen</button>{after_toggle}</div>'''.encode()
        with patch.object(m, "_request", return_value=(200, url, body)):
            listing = m.get_public_listing("452708096")
        self.assertEqual(listing["description"], description)

    def test_public_batch_omits_disabled_description_even_when_requested(self):
        example = {"id": "123", "title": "Test", "description": "Full description"}
        with patch.object(m, "_read_public_listing", return_value=example):
            response = asyncio.run(m.mcp.call_tool("get_public_listings_many", {
                "listing_ids": ["123"],
                "include_description": False,
                "include_fields": ["description"],
            }))
        self.assertEqual(
            response.structured_content["results"][0]["listing"],
            {"id": "123", "title": "Test"},
        )

    def test_schema_rejects_bad_inputs_before_execution(self):
        cases = [
            ('get_listing', {'listing_id':'../123'}),
            ('get_listing_seller', {'listing_id':123}),
            ('get_listings_many', {'listing_ids':[]}),
            ('get_listings_many', {'listing_ids':['123'], 'include_fields':[]}),
            ('get_listings_many', {'listing_ids':['123'], 'include_fields':['unknown']}),
            ('get_listings_many', {'listing_ids':['123']*51}),
            ('get_conversation', {'conversation_id':'abc/def'}),
            ('get_conversation', {'conversation_id':'abc_def', 'before':'yesterday'}),
            ('list_listings', {'limit':0}),
            ('list_listings', {'offset':-1}),
            ('list_listings', {'status_facet':'UNKNOWN'}),
            ('search_categories', {'query':'chair', 'limit':51}),
            ('list_categories', {'limit':251}),
            ('search_listings', {'query':'chair', 'price_to':-1}),
            ('search_listings', {'query':'chair', 'location':['Oslo']}),
            ('update_listing', {'listing_id':'123','price':-1}),
            ('update_listing', {'listing_id':'123','price':True}),
            ('create_listing', {'title':' ', 'description':'Test', 'category_id':1, 'price':0}),
            ('send_listing_message', {'listing_id':'123','body':' '}),
            ('update_saved_search', {'search_id':1,'notifications':['sms']}),
        ]
        for tool, args in cases:
            with self.subTest(tool=tool, args=args):
                self.assertTrue(list(Draft202012Validator(self.tools[tool].input_schema).iter_errors(args)))

    def test_direct_calls_reject_invalid_values_without_network_or_writes(self):
        calls = [
            lambda: m.list_listings(limit=0),
            lambda: m.list_listings(limit='10'),
            lambda: m.list_categories(offset=-1),
            lambda: m.search_categories('chair',limit=100),
            lambda: m.list_conversations(limit=101),
            lambda: m.get_conversation('abc_def',limit=0),
            lambda: m.search_messages('test',conversation_limit=51),
            lambda: m.update_listing('123',price=-1),
            lambda: m.update_listing('123',price=True),
            lambda: m.create_listing('Test','Test',-1,1),
            lambda: m.get_listing('123/456'),
            lambda: m.search_listings('chair',price_from=200,price_to=100),
            lambda: m.create_saved_search('chair',price_from=200,price_to=100),
        ]
        with patch.object(m,'_request') as request, patch.object(m,'_message_context') as context, patch.object(m,'_html_state') as owner:
            for call in calls:
                with self.assertRaises(ValueError): call()
            request.assert_not_called()
            context.assert_not_called()
            owner.assert_not_called()

    def test_real_conversation_id_alphabet_is_accepted_for_read_and_send(self):
        # Synthetic opaque ID includes both URL-safe punctuation characters.
        conversation_id='test_Conversation-ID_123'
        args={'conversation_id':conversation_id}
        self.assertFalse(list(Draft202012Validator(self.tools['get_conversation'].input_schema).iter_errors(args)))
        with patch.object(m,'_message_context',return_value=('https://www.finn.no/messages','123')), patch.object(m,'_finn_messages',return_value=[]) as read, patch.object(m,'_message_json'), patch.object(m,'_send_text',return_value={}) as send:
            result=m.get_conversation(conversation_id)
            self.assertEqual(result['conversation_id'],conversation_id)
            self.assertEqual(read.call_args.args[2],conversation_id)
            m.send_message(conversation_id,'Test')
            self.assertEqual(send.call_args.kwargs['conversation_id'],conversation_id)

    def test_run_saved_search_preserves_query_and_uses_requested_page(self):
        for query in ("jacket blue", ["jacket blue"]):
            with self.subTest(query=query):
                saved = {"id": 1, "searchKey": m.api.DEFAULT_SEARCH_KEY, "parameters": {
                    "q": query, "for_rent": ["1"], "location": ["0.20061"],
                    "page": ["99"], "stored-id": ["1"],
                }}
                with patch.object(m, "_request", side_effect=[
                    (200, "", json.dumps([saved]).encode()),
                    (200, "", b'{"docs":[],"metadata":{"paging":{"current":3,"last":3}}}'),
                ]) as request:
                    result = m.search_listings(saved_search_id=1, page=3)
                self.assertEqual(parse_qs(urlparse(request.call_args.args[0]).query), {
                    "q": ["jacket blue"], "for_rent": ["1"], "location": ["0.20061"], "page": ["3"],
                })
                self.assertEqual(result["rental_filter"], "rent")

    def test_run_saved_search_rejects_conflicting_query_and_unknown_id(self):
        with patch.object(m, "_request", return_value=(200, "", b"[]")) as request:
            with self.assertRaisesRegex(ValueError, "cannot be combined"):
                m.search_listings(query="other", saved_search_id=1)
            request.assert_not_called()
            with self.assertRaisesRegex(ValueError, "Could not find a saved search"):
                m.search_listings(saved_search_id=1)
            request.assert_called_once()

    def test_delete_saved_search_requires_matching_id_on_preflight_and_readback(self):
        wrong_id = (200, "", b'{"id":2}')
        with patch.object(m, "_request", return_value=wrong_id) as request:
            with self.assertRaisesRegex(RuntimeError, "did not identify the requested search"):
                m.delete_saved_search(1)
            request.assert_called_once()
        with patch.object(m, "_request", side_effect=[
            (200, "", b'{"id":1,"description":"Fixture"}'), (204, "", b""), wrong_id,
        ]) as request:
            with self.assertRaisesRegex(RuntimeError, "verification failed"):
                m.delete_saved_search(1)
        self.assertEqual(
            [call.kwargs.get("method", "GET") for call in request.call_args_list],
            ["GET", "DELETE", "GET"],
        )

    def test_saved_search_query_update_preserves_existing_filters_and_notifications(self):
        params = {"q": ["old"], "location": ["0.20061", "1.20003.20046"],
                  "product_category": ["2.69.3962.255"], "stored-id": ["1"]}
        before = {"id": 1, "type": "alert", "searchKey": m.api.DEFAULT_SEARCH_KEY,
                  "description": "Old", "parameters": params, "notifications": ["PUSH"]}
        query = "swix triac (145 OR 150)"
        after = {**before, "description": "New", "parameters": {**params, "q": [query]}}
        search_params = {key: value for key, value in after["parameters"].items() if key != "stored-id"}
        metadata = {"metadata": {"is_savable_search": True, "search_key": before["searchKey"],
                                 "params": search_params}}

        with patch.object(m, "_request", side_effect=[
            (200, "", json.dumps([before]).encode()),
            (200, "", json.dumps(metadata).encode()),
            (200, "", b""),
            (200, "", json.dumps([after]).encode()),
        ]) as request:
            result = asyncio.run(m.mcp.call_tool("update_saved_search",
                {"search_id": 1, "query": query, "name": " New "})).structured_content

        validation, write = request.call_args_list[1:3]
        self.assertEqual(parse_qs(urlparse(validation.args[0]).query), search_params)
        self.assertEqual(write.kwargs["method"], "POST")
        self.assertEqual(json.loads(write.kwargs["data"]), {**after, "userKey": None})
        self.assertEqual(result, {"id": 1, "query": query, "name": "New",
                                  "notifications": ["PUSH"], "verified": True})

    def test_saved_search_rejects_query_when_finn_drops_an_existing_filter(self):
        row = {"id": 1, "searchKey": m.api.DEFAULT_SEARCH_KEY,
               "parameters": {"q": ["old"], "location": ["0.20061"]}}
        metadata = {"metadata": {"is_savable_search": True, "search_key": row["searchKey"],
                                 "params": {"q": ["new"]}}}
        with patch.object(m, "_request", side_effect=[
            (200, "", json.dumps([row]).encode()),
            (200, "", json.dumps(metadata).encode()),
        ]) as request:
            with self.assertRaisesRegex(ValueError, "existing filters"):
                m.update_saved_search(1, query="new")
        self.assertEqual(request.call_count, 2)
        self.assertTrue(all(call.kwargs.get("method", "GET") == "GET" for call in request.call_args_list))

    def test_saved_search_notification_update_requires_unchanged_query_on_readback(self):
        row = {"id": 1, "searchKey": m.api.DEFAULT_SEARCH_KEY, "description": "Saved",
               "parameters": {"q": ["original"]}, "notifications": ["PUSH"]}
        after = {**row, "parameters": {"q": ["unexpected"]}, "notifications": []}
        with patch.object(m, "_request", side_effect=[
            (200, "", json.dumps([row]).encode()),
            (200, "", b""),
            (200, "", json.dumps([after]).encode()),
        ]) as request:
            with self.assertRaisesRegex(RuntimeError, "verification failed"):
                m.update_saved_search(1, [])
        payload = json.loads(request.call_args_list[1].kwargs["data"])
        self.assertEqual(payload["parameters"], row["parameters"])
        self.assertEqual(payload["notifications"], [])

    def test_invalid_cursor_positions_are_not_silently_clamped(self):
        cursor=base64.urlsafe_b64encode(json.dumps({'offset':-1,'group':0,'conversation':0}).encode()).decode().rstrip('=')
        with patch.object(m,'_message_context') as context:
            with self.assertRaises(ValueError): m.list_conversations(cursor=cursor)
            context.assert_not_called()

    def test_mcp_roundtrip_preserves_selected_fields(self):
        with patch.object(m,'_request',return_value=(200,'https://www.finn.no',b'{"total":1,"summaries":[{"id":"123","data":{"title":"Test"}}]}')):
            structured=asyncio.run(m.mcp.call_tool('list_listings',{})).structured_content
        self.assertEqual(structured['listings'],[{'id':'123','title':'Test'}])
        self.assertNotIn('price',structured['listings'][0])

    def test_owner_result_does_not_invent_optional_null_fields(self):
        @contextmanager
        def form(_):
            yield 'test-form'
        state={'state':'Active','state_raw':'ACTIVE','state_source':'owner_by_id',
               'publication_status':'published','publication_status_verified':True}
        with patch.object(m,'_torget_owner_lookup',return_value=(200,{'id':'123'})), patch.object(m,'_html_state',form), patch.object(m.api,'_item_put_body_from_create_html',return_value=('123',None,{'title':'Test'})), patch.object(m,'_listing_state',return_value=state):
            structured=asyncio.run(m.mcp.call_tool('get_listing',{'listing_id':'123','include_description':False,'include_search_metadata':False})).structured_content
        self.assertEqual(structured['id'],'123')
        for field in ('listing_id','description','search_metadata','snippets'):
            self.assertNotIn(field,structured)
        tool=self.tools['get_listing']
        self.assertFalse(list(Draft202012Validator(tool.output_schema).iter_errors(structured)))

    def test_output_contract_preserves_missing_and_false_seller_values(self):
        payload={'listing_id':'123','seller':dict.fromkeys(['name','profile_url','type','member_since','identity_verified','rating_score','rating_count'])}
        payload['seller']['identity_verified']=False
        payload['seller']['rating_count']=0
        adapter=TypeAdapter(m.ListingSeller)
        self.assertEqual(adapter.validate_python(payload),payload)
        del payload['seller']['rating_count']
        with self.assertRaises(ValidationError): adapter.validate_python(payload)

    def test_write_result_retains_uncertain_outcome_and_requires_retry_policy(self):
        result={'listing_id':'123','conversation_id':None,'client_message_id':'test-client-id',
                'message_id':None,'verified':False,'outcome':'unconfirmed','write_attempted':True,
                'write_request_accepted':False,'request_error':'TimeoutError','verification_error':None,
                'recovered_after_write_error':False,'retry_send':False}
        adapter=TypeAdapter(m.MessageSend)
        self.assertEqual(adapter.validate_python(result),result)
        result['retry_send']=True
        with self.assertRaises(ValidationError): adapter.validate_python(result)
        result['retry_send']=False
        result['outcome']='sent'
        with self.assertRaises(ValidationError): adapter.validate_python(result)

    def test_owner_scope_is_discoverable(self):
        self.assertIn("own FINN Torget listings",self.tools['get_listing'].description)


if __name__=='__main__': unittest.main()
