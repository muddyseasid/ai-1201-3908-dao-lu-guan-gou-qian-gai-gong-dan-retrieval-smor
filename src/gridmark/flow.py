from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .model import Candidate, Conflict, Missing, Request, identifier, integer
from .permit_generations.service import Catalog
from .manhole_postings.service import compile_index, inspect_query
from .crew_load.service import distribution, epoch_horizon, validate as validate_signal
from .work_clearance.service import available, validate as validate_gate
from .shift_queue.service import choose_with_metrics, validate as validate_display
from .handoff_register.contracts import RunKey, rolling_funnel
from .handoff_register.service import Receipts
from .permit_detours.service import assess, validate as validate_field


@dataclass
class Inquiry:
    request: Request
    release: object
    receipt: RunKey

    def ingest(self, journal):
        window = epoch_horizon(self.release,self.request.at)
        return journal.observations(self.receipt.epoch,window['first_observation'],window['before'])

    def decide(self, stats):
        permitted, filtered = available(self.release,self.request)
        local = replace(self.release,rows=permitted)
        candidates, receipt = inspect_query(local,self.request)
        route, evidence, weights = distribution(local,self.request,candidates,stats)
        checked, field = assess(local,self.request,evidence,route)
        for code in field:
            filtered[code] = field[code]+filtered.get(code,0)
        screen = choose_with_metrics(local,self.request,route,checked)
        certificate = dict(digest=self.release.digest,at=self.request.at,search=receipt,recalled=len(candidates),
                           route=route.lane,experiment=route.experiment,bucket=route.bucket,route_reason=route.reason)
        return dict(screen,**certificate,filtered=filtered,signals=asdict(weights),observation_window=epoch_horizon(local,self.request.at))


class Desk:
    def __init__(self, root):
        directory = Path(root)
        self.catalog = Catalog(directory/'field.db',self.compile)
        self.receipts = Receipts(directory/'service.db')

    @staticmethod
    def compile(items, settings, previous, pending):
        for component in [validate_signal,validate_gate,validate_display,validate_field]:
            component(settings)
        return compile_index(items,settings,previous,pending)

    def find(self, body):
        request = Request.parse(body)
        retries = 3
        while retries:
            release = self.catalog.read()
            key = RunKey.build(request,release)
            query = Inquiry(request,release,key)
            outcome = self.receipts.replay(key)
            if outcome is None:
                finding = query.decide(query.ingest(self.receipts))
                outcome = self.receipts.save(query.receipt,finding['route'],finding)
            if self.catalog.read().epoch != key.epoch:
                retries -= 1
                continue
            return outcome
        raise Conflict('CATALOG_MOVED_DURING_REQUEST')

    def status(self):
        opened = self.catalog.read()
        return {'status':'ok',**{name:getattr(opened,name) for name in ('version','epoch','digest')}}

    def activity(self):
        state = self.status()
        return {'head':state,'history':self.catalog.history(),'generation':self.catalog.release_info(state['version']),
                'observations':self.receipts.summary(state['epoch']),'recent':self.receipts.timeline(state['epoch'],0,20)}

    def funnel(self, request):
        latest = self.catalog.read()
        timestamp = integer(request.get('at'),'report cutoff')
        active = integer(request.get('epoch',latest.epoch),'activation')
        return {'epoch':active,'at':timestamp,'windows':rolling_funnel(self.receipts,active,timestamp)}

    def citation(self, patch):
        request = Request.parse(patch)
        book = self.catalog.read()
        current = integer(patch.get('version'),'release version',1)
        if current != book.version:
            raise Conflict('CITATION_GENERATION_EXPIRED')
        accessible, _ = available(book,request)
        doc = identifier(patch.get('document'),'document')
        expected = integer(patch.get('revision'),'document revision',1)
        found = accessible.get(doc)
        if found is None or expected != found['revision']:
            raise Missing('NO_CURRENT_CITATION')
        result, _ = assess(book,request,[Candidate(doc,found,1)],None)
        if not result:
            raise Missing('NO_CURRENT_CITATION')
        span = found['body']
        start = integer(patch.get('start'),'excerpt starts',0,len(span))
        end = integer(patch.get('end'),'excerpt ends',start+1,len(span))
        if self.catalog.read().epoch != book.epoch:
            raise Conflict('CATALOG_MOVED_DURING_REQUEST')
        return {'document':doc,'version':current,'revision':expected,'quote':span[start:end]}
