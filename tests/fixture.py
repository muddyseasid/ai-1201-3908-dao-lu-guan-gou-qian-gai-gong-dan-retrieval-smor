from pathlib import Path
import json
import tempfile
from unittest import TestCase

from gridmark.flow import Desk


DATA = Path(__file__).resolve().parents[1] / 'sample_data'
REGISTRY = json.loads((DATA/'register.json').read_text())
QUERY = json.loads((DATA/'request.json').read_text())
DEGRADED = json.loads((DATA/'late_changes.json').read_text())
SAMPLE = REGISTRY['records'][0]


class Base(TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.desk = self.restart()

    def restart(self):
        return Desk(self.home)

    def publish(self):
        return self.desk.catalog.promote(REGISTRY)

    def hold(self, epoch):
        return self.desk.catalog.hold({'expected_epoch':epoch, 'key':'first', 'blocked':True,
                                      'reason':'desk verification', 'revision':1})
