from dataclasses import replace

from gridmark.crew_load.service import distribution
from gridmark.model import Candidate, Request, record
from tests.fixture import Base, QUERY, SAMPLE


class TestSignal(Base):
    def setUp(self):
        super().setUp()
        self.publish()
        self.snapshot = self.desk.catalog.read()
        self.query = Request.parse(QUERY)
        self.hit = Candidate('first', record(SAMPLE), 1.0)

    def decision(self, row=None, request=None, stats=None):
        item = self.hit if row is None else replace(self.hit, row=record(row))
        return distribution(self.snapshot, request or self.query, [item], stats or {})

    def test_provenance_count_is_exact(self):
        _, results, info = self.decision()
        self.assertEqual(info.count, 1)
        self.assertEqual(sum(info.origins.values()), 1)
        self.assertEqual(info.mass, round(results[0].signal, 7))

    def test_empty_pool_keeps_finite_mass(self):
        _, entries, summary = distribution(self.snapshot, self.query, [], {})
        self.assertEqual(entries, [])
        self.assertEqual(summary.mass, 0)
        self.assertEqual(summary.fallback, 0)

    def test_bad_signals_leave_usable_candidate(self):
        _, rows, summary = self.decision(SAMPLE | {'attributes': {}})
        self.assertGreater(rows[0].signal, 0)
        self.assertEqual(summary.count, 1)

    def test_candidate_invariance_in_mixed_batch(self):  # TRAP-53
        _, alone, _ = self.decision()
        second = replace(self.hit, key='others', relevance=0.1, row=record(SAMPLE | {'attributes': {}}))
        _, batch, _ = distribution(self.snapshot, self.query, [second, self.hit], {})
        self.assertEqual(alone[0], batch[1])

    def test_load_uses_point_in_time_reports(self):  # TRAP-42

        rows = [{'source':'a','at':11998,'seconds':70},{'source':'b','at':11999,'seconds':70}]
        dirty = rows + [{'source':'a','at':11997,'seconds':0},{'source':'b','at':12001,'seconds':0}]
        result = lambda data: self.decision(SAMPLE | {'attributes':{'load':data}})[1][0].signal
        self.assertAlmostEqual(result(rows), result(dirty))
        self.assertAlmostEqual(result(rows), (1+.25*(1-70/7200))/(1+.75*70/200))

    def test_sources_are_counted_once(self):
        readings = [{'source':'a','at':t,'seconds':v} for t,v in [(11997,50),(11998,53),(11999,55)]]
        _, _, verdict = self.decision(SAMPLE | {'attributes':{'load': readings}})
        self.assertEqual(verdict.origins, {'TOO_FEW_DISPATCH_REPORTS':1})
