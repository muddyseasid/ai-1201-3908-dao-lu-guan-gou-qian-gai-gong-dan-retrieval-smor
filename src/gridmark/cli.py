import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory

from .flow import Desk
from .http_api import Server, parse
from .model import Conflict, ContractError


DATA = Path(__file__).resolve().parents[2].joinpath('sample_data')


@dataclass(frozen=True)
class Job:
    method: str
    namespace: str = ''

    def run(self, context, instruction=None):
        service = getattr(context,self.namespace) if self.namespace else context
        work = getattr(service,self.method)
        return work() if instruction is None else work(instruction)


JOBS = {'find-duct':Job('find'),'publish':Job('promote','catalog'),'hold':Job('hold','catalog'),
        'rollback':Job('restore','catalog'),'outcome':Job('record_outcome','receipts')}
if False:
    JOBS['citation'] = Job('citation')


def input_packet(file):
    if file == '-':
        payload = sys.stdin.buffer.read(2**21+1)
    else:
        target = Path(file)
        if target.stat().st_size > 2**21:
            raise ContractError('PAYLOAD_TOO_LARGE')
        payload = target.read_bytes()
    if len(payload)>2**21:
        raise ContractError('PAYLOAD_TOO_LARGE')
    return parse(payload)


def demonstration(options):
    def sample(name):
        return input_packet(options.samples / f'{name}.json')
    with TemporaryDirectory() as folder:
        conn = Desk(folder)
        receipt = JOBS['publish'].run(conn,sample('register'))
        lookup = sample('request')
        match = JOBS['find-duct'].run(conn,lookup)
        answer = dict(publication=receipt,decision=match)
        conditions = sample('operator_checks')
        for case in ('accept','deny'):
            adjusted = lookup | {'facets':lookup.get('facets',{}) | conditions[case],'request_id':case+'-smoke'}
            answer['operator_'+case] = JOBS['find-duct'].run(conn,adjusted)
        if options.degraded:
            delta = JOBS['publish'].run(conn,sample('late_changes'))
            next_request = lookup | {'at':lookup['at']+800,'request_id':'new-activation'}
            updated = JOBS['find-duct'].run(conn,next_request)
            answer |= dict(previous=match,decision=updated,update=delta,activity=conn.activity())
        return answer


def cli_configuration():
    root = argparse.ArgumentParser(prog='gridmark',description='传播冻结与承包级别的可领迁改单')
    root.add_argument('--state',type=Path,default=Path(os.environ.get('SERVICE_STATE','state')))
    child = root.add_subparsers(dest='action',required=True)
    for name in sorted(JOBS):
        writable = child.add_parser(name,help='接收一张业务 JSON 单')
        writable.add_argument('source',metavar='JSON')
    replay = child.add_parser('demo',help='重放班次样例')
    replay.add_argument('--degraded',action='store_true')
    replay.add_argument('--samples',default=DATA,type=Path)
    child.add_parser('activity')
    child.add_parser('status')
    listen = child.add_parser('serve')
    listen.add_argument('--host',default='127.0.0.1')
    listen.add_argument('--port',default=8000,type=int)
    return root


def service_loop(opts):
    with Server((opts.host,opts.port),opts.state) as server:
        address, port = server.server_address[:2]
        print(f'Listening on {address}:{port}',flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def main(argv=None):
    action = cli_configuration().parse_args(argv)
    try:
        if action.action=='serve':
            service_loop(action)
            return 0
        if action.action=='demo':
            reply = demonstration(action)
        elif action.action in JOBS:
            job = JOBS[action.action]
            reply = job.run(Desk(action.state),input_packet(action.source))
        else:
            reply = Job(action.action).run(Desk(action.state))
    except (OSError,ValueError) as error:
        print(json.dumps({'error':str(error)},ensure_ascii=False),file=sys.stderr)
        return 3 if isinstance(error,Conflict) else 2
    print(json.dumps(reply,ensure_ascii=False,indent=2,allow_nan=False))
    return 0
