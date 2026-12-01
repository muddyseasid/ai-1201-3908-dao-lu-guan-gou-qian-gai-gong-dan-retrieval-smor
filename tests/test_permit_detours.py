from dataclasses import replace
import json

from gridmark.permit_detours.service import assess, validate
from gridmark.crew_load.contracts import Cohort
from gridmark.model import Candidate, Request
from tests.fixture import Base, DATA, QUERY


CONDITIONS = json.loads((DATA/'operator_checks.json').read_text())


class TestOperations(Base):
    def setUp(self):
        super().setUp()
        self.publish()
        self.snapshot = self.desk.catalog.read()
        row = self.snapshot.rows['first']
        self.first = Candidate('first', row, 1)

    def operation(self, options='accept', entries=None):
        query = Request.parse(QUERY)
        query = replace(query, facets=query.facets | CONDITIONS[options])
        return assess(self.snapshot, query, [self.first] if entries is None else entries, Cohort())

    def test_published_reference_check_yields_witness(self):
        accepted, filtered = self.operation()
        self.assertEqual(filtered,{})
        self.assertEqual(len(accepted),1)
        evidence = [line for line in accepted[0].evidence if line['type']=='operator_check']
        self.assertEqual(len(evidence),1)
        self.assertIn(CONDITIONS['evidence'], evidence[0])

    def test_structured_conflict_excludes_candidate(self):
        accepted, filtered = self.operation('deny')
        self.assertEqual(accepted,[])
        self.assertEqual(filtered,{CONDITIONS['reason']:1})

    def test_repeat_after_process_restart_keeps_business_result(self):
        direct = self.operation()
        self.snapshot = self.restart().catalog.read()
        self.assertEqual(self.operation(), direct)

    def test_empty_operator_batch_is_neutral(self):
        self.assertEqual(self.operation(entries=[]),([],{}))

    def test_operator_check_does_not_mutate_original(self):
        evaluation, _ = self.operation()
        self.assertEqual(self.first.evidence, ())
        self.assertTrue(evaluation[0].evidence)
        self.assertEqual(evaluation[0].row,self.first.row)

    def test_declared_operation_coexists_with_empty_policy(self):
        self.assertIsNotNone(validate({}))
        self.assertIsNotNone(validate(self.snapshot.policy))
