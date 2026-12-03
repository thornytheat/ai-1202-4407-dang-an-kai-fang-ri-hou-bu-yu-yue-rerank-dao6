import argparse
import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from .desk import VisitDesk
from .fixtures import load_scenario, load_settings, stage_initial, walkthrough
from .server import Service, credentials
from .storage import Problem


def parser():
    root = argparse.ArgumentParser(prog='archivevisit', description='档案开放日候补预约重排')
    root.add_argument('--db', default=os.environ.get('SEARCH_DB', 'state/desk.sqlite3'))
    root.add_argument('--settings', type=Path)
    commands = root.add_subparsers(dest='command', required=True)
    demo = commands.add_parser('demo', help='run the local business walkthrough')
    demo.add_argument('--dirty', action='store_true', help='apply a second edition with late and invalid rows')
    serve = commands.add_parser('serve', help='run the HTTP JSON service')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=8000)
    serve.add_argument('--seed', action='store_true')
    commands.add_parser('seed', help='load the local business register into an empty database')
    commands.add_parser('versions', help='show scheduled and active editions')
    inquiry = commands.add_parser('visit', help='evaluate a visit request')
    inquiry.add_argument('text', nargs='?')
    inquiry.add_argument('--input', type=Path, help='request JSON file containing filters and an optional as-of epoch')
    inquiry.add_argument('--request-id')
    inquiry.add_argument('--actor', default='reader')
    receipt = commands.add_parser('receipt', help='read a decision while its original editions remain valid')
    receipt.add_argument('request_id')
    receipt.add_argument('--actor', default='reader')
    feedback = commands.add_parser('feedback', help='record an action about a presented result')
    feedback.add_argument('input', type=Path)
    feedback.add_argument('--actor', default='reader')
    upload = commands.add_parser('load', help='apply a versioned operational document')
    upload.add_argument('operation', choices=('stage', 'publish', 'restore', 'lexicon', 'restrictions', 'observations'))
    upload.add_argument('input', type=Path)
    return root


def document(file):
    with file.open(encoding='utf-8') as handle:
        return json.load(handle)


def command(args):
    settings = load_settings(args.settings)
    if args.command == 'demo':
        with TemporaryDirectory(prefix='archivevisit-') as home:
            desk = VisitDesk(Path(home)/'walkthrough.sqlite3', settings)
            return walkthrough(desk, args.dirty)
    desk = VisitDesk(args.db, settings)
    if args.command == 'serve':
        if args.seed:
            stage_initial(desk, load_scenario())
        logging.basicConfig(level=logging.INFO)
        operator, readers = credentials()
        with Service((args.host, args.port), desk, operator, readers) as server:
            LOG_ADDRESS = server.server_address
            print(json.dumps({'service': 'archivevisit', 'host': LOG_ADDRESS[0], 'port': LOG_ADDRESS[1], 'status': 'listening'}), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return None
        return None
    if args.command == 'seed':
        return {'seeded': stage_initial(desk, load_scenario()), 'editions': desk.editions()}
    if args.command == 'versions':
        return desk.editions()
    if args.command == 'receipt':
        return desk.receipt(args.actor, args.request_id)
    if args.command == 'feedback':
        return desk.feedback(args.actor, document(args.input))
    if args.command == 'load':
        return desk.manage(args.operation, document(args.input))
    if args.input:
        request = document(args.input)
    else:
        request = {'text': args.text, 'request_id': args.request_id}
    return desk.search(request, args.actor)


def main():
    args = parser().parse_args()
    try:
        out = command(args)
        if out is not None:
            print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({'error': error.code if isinstance(error, Problem) else 'operation_failed',
                          'detail': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
