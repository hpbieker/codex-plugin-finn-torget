from argparse import Namespace
from contextlib import contextmanager
from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from pydantic import ValidationError

root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('finn_location_tests', root / 'finn_torget_mcp.py')
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


def address():
    # Synthetic fixture, unrelated to a seller or account location.
    return {'postalcode':'0001','postalname':'Test location','country':'NO',
            'street':'Test street 1'}


def args():
    return Namespace(title='Test listing',description='Test description',description_file=None,
                     trade_type='SELL',price=100,category=23,select_html_path='test-form')


class CreateLocationTests(unittest.TestCase):
    def test_population_preserves_complete_draft_address(self):
        data={'address':address()}
        original=data['address']
        expected=deepcopy(original)
        with patch.object(m.api,'_apply_select_fields'):
            snapshot=m.api._populate_create_data(data,args())
        self.assertIsNot(data['address'],original)
        self.assertEqual(data['address'],expected)
        self.assertEqual(snapshot,expected)
        self.assertIsNot(snapshot,original)
        self.assertEqual(data['title'],'Test listing')

    def test_invalid_location_fails_before_mutating_fields(self):
        invalid=[None,{},'not-an-address']
        for field in ('postalcode','country'):
            value=address();value.pop(field);invalid.append(value)
        for field,value in [('postalcode',' '),('country',' '),('postalname',123),('street',True)]:
            value_address=address();value_address[field]=value;invalid.append(value_address)
        for location in invalid:
            with self.subTest(location=location):
                data={'title':'Original','address':location}
                before=deepcopy(data)
                with patch.object(m.api,'_apply_select_fields') as select:
                    with self.assertRaisesRegex(ValueError,'verified location'):
                        m.api._populate_create_data(data,args())
                    select.assert_not_called()
                self.assertEqual(data,before)

    def run_create(self, location, *, resume=False, mutate_readback=False, explicit_location=None, commit_error=None,
                   readback_changes=None, publish_requested=False):
        draft={'address':deepcopy(location)}
        saved={}
        @contextmanager
        def form(_):
            yield 'test-form'
        def commit(listing_id,etag,body_path,response_path):
            if commit_error is not None:
                raise commit_error
            saved.update(deepcopy(draft))
            if readback_changes:
                saved.update(readback_changes)
            if mutate_readback:
                saved['address']['postalcode']='0002'
            return {}
        state={'state':'Draft','state_raw':'draft','state_source':'owner_by_id',
               'publication_status':'draft','publication_status_verified':True}
        with patch.object(m,'categories',return_value=[{'kind':'sub_category','value':'1.23'}]), \
             patch.object(m.api,'_new_recommerce_draft',return_value='123') as create, \
             patch.object(m.api,'_fetch_create_data_with_retry',return_value=('123','etag',draft)), \
             patch.object(m.api,'_apply_select_fields'), \
             patch.object(m.api,'_write_json') as write_json, \
             patch.object(m.api,'_post_item_body',side_effect=commit) as write, \
             patch.object(m.api,'_upload_item_image') as upload, \
             patch.object(m,'_html_state',side_effect=form) as readback, \
             patch.object(m.api,'_item_put_body_from_create_html',side_effect=lambda _:('123','etag',saved)), \
             patch.object(m,'_listing_state',return_value=state), \
             patch.object(m.api,'_publish_free_standard') as publish:
            try:
                result=m.create_listing('Test listing','Test description',100,23,
                                        draft_id='123' if resume else None,
                                        location=explicit_location,
                                        publish_free_standard=publish_requested)
            except RuntimeError:
                publish.assert_not_called()
                if commit_error is not None:
                    write.assert_called_once()
                    readback.assert_not_called()
                if location is None and explicit_location is None:
                    write.assert_not_called();write_json.assert_not_called();upload.assert_not_called();publish.assert_not_called()
                raise
            if resume:
                create.assert_not_called()
            self.assertEqual(write.call_count,1)
            self.assertEqual(draft['address'],explicit_location if explicit_location is not None else location)
            publish.assert_not_called()
            return result

    def test_save_http_error_stops_before_readback_and_publication(self):
        with self.assertRaisesRegex(RuntimeError, 'committing listing.*HTTP 412'):
            self.run_create(address(),commit_error=RuntimeError('HTTP 412'),publish_requested=True)

    def test_mismatch_names_fields_without_values_and_never_publishes(self):
        with self.assertRaises(RuntimeError) as caught:
            self.run_create(address(),readback_changes={'title':'private fixture',
                            'description':'private fixture'},publish_requested=True)
        self.assertIn('mismatched fields: title, description',str(caught.exception))
        self.assertNotIn('private fixture',str(caught.exception))

    def test_new_draft_uses_its_own_location(self):
        self.assertTrue(self.run_create(address())['content_verified'])

    def test_resumed_draft_keeps_its_location(self):
        self.assertTrue(self.run_create(address(),resume=True)['resumed_draft'])

    def test_explicit_location_completes_missing_location_for_new_and_resumed_drafts(self):
        for resume in (False, True):
            with self.subTest(resume=resume):
                explicit=address()
                before=deepcopy(explicit)
                self.assertTrue(self.run_create(None,resume=resume,explicit_location=explicit)['content_verified'])
                self.assertEqual(explicit,before)

    def test_explicit_location_replaces_existing_location(self):
        explicit=address();explicit['postalcode']='0002'
        self.assertTrue(self.run_create(address(),explicit_location=explicit)['content_verified'])

    def test_explicit_location_mismatch_is_not_verified(self):
        with self.assertRaisesRegex(RuntimeError,'did not match'):
            self.run_create(None,explicit_location=address(),mutate_readback=True)

    def test_invalid_explicit_location_fails_before_network(self):
        invalid=[{}, {'postalcode':'0001'}]
        for key,value in [('postalcode',' '),('country',' '),('latitude',59.0),
                          ('longitude',10.0),('metadata',{}),('postalname',123),('street',True)]:
            location=address();location[key]=value;invalid.append(location)
        with patch.object(m,'categories') as categories, \
             patch.object(m.api,'_new_recommerce_draft') as create, \
             patch.object(m.api,'_fetch_create_data_with_retry') as fetch:
            for location in invalid:
                with self.subTest(location=location), self.assertRaises(ValidationError):
                    m.create_listing('Test','Test',100,23,location=location)
            categories.assert_not_called();create.assert_not_called();fetch.assert_not_called()

    def test_missing_location_returns_reusable_draft_id_without_saving(self):
        for resume in (False,True):
            with self.subTest(resume=resume):
                with self.assertRaisesRegex(RuntimeError,"ad 123.*verified location"):
                    self.run_create(None,resume=resume)

    def test_postcode_and_country_are_sufficient(self):
        self.assertTrue(self.run_create(None,explicit_location={'postalcode':'0001','country':'NO'})['content_verified'])

    def test_readback_allows_enrichment_of_omitted_postalname(self):
        expected={'postalcode':'0001','country':'NO'}
        self.assertTrue(m.api._listing_address_matches(address(),expected))
        actual=address();actual['postalcode']='0002'
        self.assertFalse(m.api._listing_address_matches(actual,expected))

    def test_serialization_removes_coordinates_and_unknown_metadata(self):
        location=address();location.update(latitude=59.0,longitude=10.0,metadata={'test':True})
        original=deepcopy(location)
        data={'address':location}
        with patch.object(m.api,'_apply_select_fields'):
            snapshot=m.api._populate_create_data(data,args())
        self.assertEqual(snapshot,address())
        self.assertEqual(data['address'],address())
        self.assertEqual(location,original)

    def test_location_change_in_readback_is_not_verified(self):
        with self.assertRaisesRegex(RuntimeError,'did not match'):
            self.run_create(address(),mutate_readback=True)


if __name__=='__main__': unittest.main()
