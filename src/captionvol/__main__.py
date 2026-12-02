import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .desk import Desk, principal
from .domain import COMMAND, TITLE
from .http_api import server
from .primitives import Problem, decode, record
from .domain import replay, sample_document


class Console:
    def __init__(self, values):
        self.options = values

    def source(self):
        location = self.options.input
        if location == '-':
            return record(decode(sys.stdin.read()), 'input')
        return record(decode(location.read_bytes()), 'input')

    def run(self):
        verb = self.options.verb
        if verb == 'demo':
            with TemporaryDirectory() as folder:
                return replay(Desk(Path(folder,'temporary-state.db')))
        self.desk = Desk(self.options.db)
        if verb == 'serve':
            return server(self.desk,self.options.bind,self.options.port)
        if verb == 'bootstrap':
            return self.desk.bootstrap(sample_document())
        if verb == 'status':
            return self.desk.inspect()
        values = self.source()
        match verb:
            case 'import':
                return self.desk.stage(values)
            case 'publish':
                return self.desk.release(values)
            case 'rollback':
                return self.desk.restore(values)
            case 'signal':
                return self.desk.update(values)
            case _:
                return self.desk.lookup(values,principal(self.options.role))


def parser():
    root = argparse.ArgumentParser(description=TITLE)
    root.add_argument('--db',type=Path,default=os.getenv('DESK_DB','state/catalog.sqlite3'))
    entries = root.add_subparsers(dest='verb',required=True)
    api = entries.add_parser('serve')
    setattr(api,'description','通过 HTTP 访问当前目录')
    api.add_argument('--bind', default='127.0.0.1')
    api.add_argument('--port', type=int, default=8000)
    task = entries.add_parser(COMMAND,help=TITLE)
    task.add_argument('--input',default='-',type=lambda value: value if value=='-' else Path(value))
    task.add_argument('--role',default='reader',choices=('reader','reviewer','operator'))
    for command in ('demo','bootstrap','status'):
        entries.add_parser(command)
    for mutation in ('import','publish','rollback','signal'):
        entry = entries.add_parser(mutation)
        entry.add_argument('--input',default='-',type=lambda value: value if value=='-' else Path(value))
    return root


def perform(args):
    return Console(args).run()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = perform(args)
    except Problem as error:
        print(json.dumps(error.response(),ensure_ascii=False),file=sys.stderr)
        return 2
    except OSError as error:
        print(json.dumps({'error':'LOCAL_IO_ERROR','detail':str(error)},ensure_ascii=False),file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    if result is not None:
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
