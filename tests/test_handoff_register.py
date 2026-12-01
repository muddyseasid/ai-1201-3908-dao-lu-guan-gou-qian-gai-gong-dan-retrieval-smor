from concurrent.futures import ThreadPoolExecutor

from gridmark.handoff_register.contracts import RunKey
from gridmark.model import Conflict, ContractError, Missing, Request
from tests.fixture import Base, QUERY


class TestReceipt(Base):
    def setUp(self):
        super().setUp()
        self.publish()
        self.results = self.desk.receipts
        self.key = RunKey.build(Request.parse(QUERY), self.desk.catalog.read())

    def initial(self):
        return self.results.save(self.key, 'pilot', {'items': [], 'filtered':{'SLOT_IN_USE':2}})

    def event(self, **updates):
        payload = {'event':'visit-failed', 'run':self.key.request_id, 'epoch':self.key.epoch, 'at':12100, 'failed':True}
        return payload | updates

    def test_write_once_across_concurrent_retries(self):
        with ThreadPoolExecutor(2) as workers:
            results = list(workers.map(lambda _: self.initial(), (0,1)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.results.summary(self.key.epoch)['requests'], 1)
        self.assertEqual(self.results.summary(self.key.epoch)['filtered']['SLOT_IN_USE'], 2)

    def test_reused_request_must_match_signature(self):
        self.initial()
        alt = RunKey.build(Request.parse(QUERY | {'limit': 1}), self.desk.catalog.read())
        with self.assertRaisesRegex(Conflict, 'REUSED_REQUEST_ID'):
            self.results.replay(alt)

    def test_outcome_is_idempotent_if_identical(self):
        self.initial()
        self.assertFalse(self.results.record_outcome(self.event())['duplicate'])
        self.assertTrue(self.results.record_outcome(self.event())['duplicate'])
        self.assertEqual(self.results.observations(1, 1, 12101), {'pilot':{'total':1,'failed':1}})

    def test_event_at_end_not_visible_to_same_time_request(self):
        self.initial()
        self.results.record_outcome(self.event())
        self.assertEqual(self.results.observations(1, 1, 12100), {})
        self.assertEqual(self.results.observations(2, 1, 13000), {})

    def test_conflicting_outcome_rejected(self):
        self.initial()
        self.results.record_outcome(self.event())
        with self.assertRaisesRegex(Conflict, 'OUTCOME_ALREADY_RECORDED'):
            self.results.record_outcome(self.event(failed=False))

    def test_unlinked_event_cannot_move_metric(self):
        with self.assertRaisesRegex(Missing, 'EXPOSURE_NOT_FOUND'):
            self.results.record_outcome(self.event())
        self.assertEqual(self.results.observations(1, 1, 20000), {})

    def test_earlier_outcome_refused_by_contract(self):
        self.initial()
        with self.assertRaisesRegex(ContractError, 'OUTCOME_PRECEDES_REQUEST'):
            self.results.record_outcome(self.event(at=10000))

    def test_ordered_timeline_survives_reopen(self):
        expected = self.initial()
        renewed = self.restart().receipts
        self.assertEqual(renewed.recall_decision(1, self.key.request_id)['response'], expected)
        self.assertEqual(len(renewed.timeline(1, 12000, 1)), 1)
        self.assertEqual(renewed.timeline(1, 12001, 1), [])
