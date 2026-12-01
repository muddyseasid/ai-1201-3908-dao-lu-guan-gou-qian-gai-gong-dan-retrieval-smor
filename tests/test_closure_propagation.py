from dataclasses import replace

from gridmark.model import Candidate, Request
from gridmark.permit_detours.permit_detours_rules import (
    Notice,
    derive_closed_intersections,
    district_closures,
    settings,
)
from gridmark.permit_detours.service import assess
from gridmark.work_clearance.service import available
from gridmark.crew_load.contracts import Cohort
from tests.fixture import Base, QUERY


def closure(location, authority, *, confirmed=11900, closes=11000, clears=14000, closed=True):
    return {
        'location': location,
        'authority': authority,
        'confirmed_at': confirmed,
        'closes': closes,
        'clears': clears,
        'closed': closed,
    }


class TestNoticeResolution(Base):
    def test_highest_authority_then_latest_confirmation_wins(self):
        notices = [
            closure('south', 3, confirmed=11900),
            closure('south', 2, confirmed=11950),   # newer but weaker authority
            closure('south', 3, confirmed=11960, closed=False),  # strong reopen
        ]
        self.assertEqual(derive_closed_intersections(notices, 12000), frozenset())

    def test_equal_authority_latest_confirmation_wins(self):
        notices = [closure('south', 2, confirmed=11900),
                   closure('south', 2, confirmed=11960, closed=False)]
        self.assertEqual(derive_closed_intersections(notices, 12000), frozenset())

    def test_inactive_windows_are_ignored(self):
        # Already reopened, not yet started, and confirmed in the future.
        notices = [
            closure('south', 2, closes=11000, clears=11500),
            closure('canal', 2, closes=13000, clears=14000),
            closure('north', 2, confirmed=12100),
        ]
        self.assertEqual(derive_closed_intersections(notices, 12000), frozenset())

    def test_default_authority_is_one(self):
        raw = {'location': 'south', 'confirmed_at': 11900, 'closes': 11000, 'clears': 14000}
        self.assertEqual(derive_closed_intersections([raw], 12000), frozenset({'south'}))


class TestPropagation(Base):
    def setUp(self):
        super().setUp()
        self.publish()
        self.base = self.desk.catalog.read().rows['first']
        self.query = replace(Request.parse(QUERY),
                             facets=Request.parse(QUERY).facets | {'dispatch_from': 'north'})

    def catalog(self, peer_closures, *, policy=None, region='central', roles=None,
                peer_key='peer', revision=1):
        peer = dict(self.base)
        peer['key'] = peer_key
        peer['revision'] = revision
        peer['title'] = '邻队管沟临时封街'
        peer['region'] = region
        if roles is not None:
            peer['roles'] = roles
        peer['attributes'] = {**self.base['attributes'], 'closures': peer_closures}
        payload = {'expected_epoch': self.desk.catalog.read().epoch,
                   'records': [peer]}
        if policy is not None:
            payload['policy'] = policy
        self.desk.catalog.promote(payload)
        return self.desk.catalog.read()

    def assess_first(self, snapshot, own_closures=None, rows=None):
        row = self.base
        if own_closures is not None:
            row = dict(row, attributes={**row['attributes'], 'closures': own_closures})
        visible = snapshot.rows if rows is None else rows
        scope = replace(snapshot, rows=visible)
        return assess(scope, self.query, [Candidate('first', row, 1)], Cohort())

    def evidence(self, accepted):
        return [line for line in accepted[0].evidence if line['type'] == 'operator_check'][0]

    def test_authoritative_peer_closure_blocks_detour(self):
        snapshot = self.catalog([closure('south', 3)])
        accepted, filtered = self.assess_first(snapshot)
        self.assertEqual(accepted, [])
        self.assertEqual(filtered, {'NO_APPROVED_DETOUR': 1})

    def test_authoritative_closure_reranks_when_route_survives(self):
        # Richer graph: north reaches canal via a short path (south, 2 hops) and a
        # longer path (lane-b -> lane-a). Propagated closure of south forces the long
        # detour, so the candidate survives but its score multiplier is reduced.
        graph = {
            'north': ['south', 'lane-b'],
            'south': ['canal'],
            'lane-b': ['lane-a'],
            'lane-a': ['canal'],
        }
        policy = dict(self.desk.catalog.read().policy)
        policy = dict(policy, operation={**policy['operation'],
                                         'district_graph': graph, 'closed_locations': []})
        # Same policy before any closure announcement, then publish the peer closure.
        baseline = self.catalog([], policy=policy, peer_key='quiet')
        snapshot = self.catalog([closure('south', 3)], peer_key='peer')
        before, _ = self.assess_first(baseline)
        after, filtered = self.assess_first(snapshot)
        self.assertEqual(filtered, {})
        self.assertLess(after[0].signal, before[0].signal)
        self.assertEqual(self.evidence(after)['detour_hops'], 3)
        self.assertEqual(self.evidence(after)['propagated_closures'], 1)
        self.assertEqual(self.evidence(after)['local_closures'], 0)

    def test_low_authority_peer_closure_does_not_propagate(self):
        snapshot = self.catalog([closure('south', 1)])
        accepted, filtered = self.assess_first(snapshot)
        self.assertEqual(filtered, {})
        self.assertEqual(len(accepted), 1)
        self.assertEqual(self.evidence(accepted)['propagated_closures'], 0)

    def test_low_authority_closure_still_binds_its_own_work_order(self):
        snapshot = self.catalog([closure('south', 1)])
        peer_row = snapshot.rows['peer']
        accepted, filtered = assess(snapshot, self.query,
                                    [Candidate('peer', peer_row, 1)], Cohort())
        self.assertEqual(accepted, [])
        self.assertEqual(filtered, {'NO_APPROVED_DETOUR': 1})

    def test_high_authority_reopening_restores_traffic(self):
        snapshot = self.catalog([
            closure('south', 3, confirmed=11900),
            closure('south', 3, confirmed=11960, closed=False),
        ])
        accepted, filtered = self.assess_first(snapshot)
        self.assertEqual(filtered, {})
        self.assertEqual(len(accepted), 1)
        self.assertEqual(self.evidence(accepted)['propagated_closures'], 0)

    def test_strong_reopen_overrules_older_strong_closure(self):
        snapshot = self.catalog([
            closure('south', 2, confirmed=11900),
            closure('south', 3, confirmed=11920, closed=False),
        ])
        accepted, _ = self.assess_first(snapshot)
        self.assertEqual(len(accepted), 1)

    def test_threshold_in_policy_gates_propagation(self):
        policy = dict(self.desk.catalog.read().policy)
        operation = dict(policy['operation'])
        operation['propagation_authority'] = 4
        policy = dict(policy, operation=operation)
        snapshot = self.catalog([closure('south', 3)], policy=policy)
        accepted, filtered = self.assess_first(snapshot)
        # Authority 3 no longer reaches the raised threshold, so south stays open.
        self.assertEqual(filtered, {})
        self.assertEqual(len(accepted), 1)

    def test_other_region_closure_does_not_leak(self):
        snapshot = self.catalog([closure('south', 3)], region='remote')
        accepted, filtered = self.assess_first(snapshot)
        self.assertEqual(filtered, {})
        self.assertEqual(len(accepted), 1)

    def test_invisible_work_order_never_broadcasts(self):
        # A role-restricted sibling is filtered out before assessment, so even a strong
        # closure it carries must not affect the public crew's routing.
        hidden = dict(self.base)
        hidden['key'] = 'secret'
        hidden['roles'] = ['internal']
        hidden['attributes'] = {**hidden['attributes'], 'closures': [closure('south', 3)]}
        self.desk.catalog.promote(
            {'expected_epoch': self.desk.catalog.read().epoch, 'records': [hidden]})
        snapshot = self.desk.catalog.read()
        visible, _ = available(snapshot, self.query)
        self.assertNotIn('secret', visible)  # privacy precondition
        accepted, filtered = self.assess_first(snapshot, rows=visible)
        self.assertEqual(filtered, {})
        self.assertEqual(len(accepted), 1)

    def test_malformed_peer_notice_does_not_poison_district(self):
        bad = closure('south', 3)
        bad['clears'] = bad['closes'] - 1  # inverted window
        # 'east' is not on any route from north, so it propagates without blocking travel.
        snapshot = self.catalog([bad, closure('east', 3)])
        accepted, filtered = self.assess_first(snapshot)
        # The bad notice is skipped rather than failing the whole batch; the surviving
        # valid notice still propagates to the shared pool.
        self.assertEqual(filtered, {})
        self.assertEqual(self.evidence(accepted)['propagated_closures'], 1)

    def test_own_inverted_notice_still_raises(self):
        bad = closure('south', 3)
        bad['clears'] = bad['closes'] - 1
        accepted, filtered = self.assess_first(
            self.desk.catalog.read(), own_closures=[bad])
        self.assertEqual(accepted, [])
        self.assertEqual(filtered, {'INVALID_OPERATION_FIELDS': 1})

    def test_propagation_survives_restart(self):
        snapshot = self.catalog([closure('south', 3)])
        reloaded = self.restart().catalog.read()
        accepted, filtered = self.assess_first(reloaded)
        self.assertEqual(filtered, {'NO_APPROVED_DETOUR': 1})
        self.assertEqual(accepted, [])

    def test_district_pool_uses_only_active_notices_at_request_time(self):
        snapshot = self.catalog([closure('south', 3, closes=11000, clears=11500)])
        accepted, filtered = self.assess_first(snapshot)
        self.assertEqual(filtered, {})
        self.assertEqual(len(accepted), 1)


class TestDistrictClosuresHelper(Base):
    def setUp(self):
        super().setUp()
        self.limits = settings({'propagation_authority': 2})
        self.request = Request.parse(QUERY)

    def row(self, key, notices, region='central'):
        return {'key': key, 'region': region, 'attributes': {'closures': notices}}

    def test_notice_dataclass_ordering(self):
        weak = Notice((2, 100), 'south', True)
        strong = Notice((3, 90), 'south', False)
        self.assertGreater(strong, weak)

    def test_pool_excludes_sub_threshold_and_foreign_region(self):
        rows = {
            'a': self.row('a', [closure('south', 1)]),
            'b': self.row('b', [closure('canal', 2)], region='remote'),
            'c': self.row('c', [closure('north', 5)]),
        }
        pool = district_closures(rows, self.request, self.limits)
        self.assertEqual(pool, frozenset({'north'}))
