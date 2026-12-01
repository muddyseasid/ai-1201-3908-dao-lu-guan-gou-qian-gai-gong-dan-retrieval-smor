from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import sqlite3
from urllib.parse import urlsplit

from .flow import Desk
from .model import Conflict, ContractError, Missing, encoded, mapping


INTAKE = '/find-duct'
POSTS = {
    '/releases': ('Publish validated deltas using expected_epoch', 'publish'),
    '/rollback': ('Activate a previous release while preserving live holds', 'rollback'),
    '/holds': ('Apply a monotonic hold or reinstatement', 'hold'),
    INTAKE: ('Run the 道路管沟迁改工单检索 decision', 'find'),
    '/funnel': ('Aggregate outcomes in rolling windows', 'funnel'),
    '/outcomes': ('Record the observed result of a decision', 'outcome'),
    **{},
}
GETS = {
    '/healthz': 'Process state and active generation',
    '/routes': 'Route directory',
    '/activity': 'Local operator release journal and decision totals',
}
MAX_BODY = 2 * 1024 * 1024
LOG = logging.getLogger(__name__)


def post_actions(desk):
    routes = {'publish': desk.catalog.promote, 'rollback': desk.catalog.restore, 'hold': desk.catalog.hold,
              'find': desk.find, 'outcome': desk.receipts.record_outcome, 'funnel': desk.funnel, 'citation': desk.citation}
    return {path: routes[operation] for path, (_, operation) in POSTS.items()}


class InvalidBody(ContractError):
    pass


def reject_constant(value):
    raise InvalidBody('NON_FINITE_JSON')


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidBody('DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def parse(body):
    try:
        return mapping(json.loads(body, parse_constant=reject_constant, object_pairs_hook=unique), 'request body')
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise InvalidBody('INVALID_JSON') from None


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, template, *args):
        LOG.debug(template, *args)

    def respond(self, code, body):
        payload = encoded(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/routes':
            response = {'GET': GETS, 'POST': {key: description for key,(description, _) in POSTS.items()}}
            self.respond(200, response)
        elif path in ('/healthz', '/activity'):
            try:
                getter = self.server.desk.status if path == '/healthz' else self.server.desk.activity
                self.respond(200, getter())
            except sqlite3.OperationalError:
                self.respond(503, {'error': 'STORAGE_UNAVAILABLE'})
        else:
            self.respond(404, {'error': 'UNKNOWN_ROUTE'})

    def do_POST(self):
        action = self.server.actions.get(urlsplit(self.path).path)
        if action is None:
            self.respond(404, {'error': 'UNKNOWN_ROUTE'})
            return
        if self.headers.get_content_type() != 'application/json':
            self.respond(415, {'error': 'JSON_REQUIRED'})
            return
        if self.headers.get('Transfer-Encoding') is not None:
            self.respond(400, {'error': 'CONTENT_LENGTH_REQUIRED'})
            return
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or not lengths[0].isdigit() or len(lengths[0]) > 9:
            self.respond(411, {'error': 'CONTENT_LENGTH_REQUIRED'})
            return
        size = int(lengths[0])
        if not 0 < size <= MAX_BODY:
            self.respond(413, {'error': 'INVALID_REQUEST_SIZE'})
            return
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise InvalidBody('INCOMPLETE_BODY')
            code, body = 200, action(parse(raw))
        except Missing as issue:
            code, body = 404, {'error': str(issue)}
        except Conflict as issue:
            code, body = 409, {'error': str(issue)}
        except InvalidBody as issue:
            code, body = 400, {'error': str(issue)}
        except ValueError as issue:
            code, body = 422, {'error': str(issue)}
        except TimeoutError:
            code, body = 408, {'error': 'BODY_TIMEOUT'}
        except sqlite3.OperationalError:
            code, body = 503, {'error': 'STORAGE_UNAVAILABLE'}
        self.respond(code, body)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, home):
        self.desk = Desk(home)
        self.actions = post_actions(self.desk)
        super().__init__(address, Handler)
