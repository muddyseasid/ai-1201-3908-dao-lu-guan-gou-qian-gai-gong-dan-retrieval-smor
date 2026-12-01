from dataclasses import replace

from gridmark.work_clearance.service import available, eligible_revision
from gridmark.model import Request
from tests.fixture import Base, QUERY, SAMPLE


class TestVisibility(Base):
    def setUp(self):
        super().setUp()
        self.publish()
        self.request = Request.parse(QUERY)
        self.view = self.desk.catalog.read()

    def test_hidden_sibling_does_not_leave_reason(self):
        allowed, filtered = available(self.view, self.request)
        self.assertIn('first', allowed)
        self.assertNotIn('private', allowed)
        self.assertFalse(any('private' in x.lower() for x in filtered))

    def test_live_hold_denies_visible_item(self):
        self.hold(1)
        allowed, filtered = available(self.desk.catalog.read(), self.request)
        self.assertNotIn('first', allowed)
        self.assertEqual(filtered['LIVE_HOLD'], 1)

    def test_reversed_region_not_enumerable(self):
        wrong = replace(self.request, region='remote')
        self.assertEqual(available(self.view, wrong), ({}, {}))

    def test_explicit_end_is_exclusive(self):  # TRAP-23
        ends = self.view.rows['first']['ends']
        request = replace(self.request, at=ends)
        present, reasons = available(self.view, request)
        self.assertNotIn('first', present)
        self.assertGreater(reasons['OUTSIDE_VALIDITY'], 0)

    def test_revision_check_must_agree_with_current_row(self):
        self.assertIsNone(eligible_revision(self.view, self.request, 'first', 2))
        self.assertEqual(eligible_revision(self.view, self.request, 'first', 1)['key'], 'first')

    def test_content_version_must_equal_disclosure_version(self):
        row = self.view.rows['first'] | {'attributes': {'clearance':'compliance'}}
        rule = {'revision':2,'release_at':12000}
        gated = replace(self.view, rows={'first':row}, policy={'guard':{'clearances':{'compliance':rule}}})
        self.assertEqual(available(gated, self.request), ({},{}))
        renewed = replace(gated, rows={'first':row | {'revision':2}})
        self.assertIn('first', available(renewed, self.request)[0])
