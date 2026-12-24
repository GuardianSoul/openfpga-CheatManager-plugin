#!/usr/bin/env python3
"""Run the plugin (plugin.wasm) headless, the way Pocket Sync and pupdate do: the SD card folder is the plugin's pocket/ and its log
goes to stdout. Needs the extism Python host (python3 -m pip install extism).

  python3 plugin/host/run_plugin.py plugin.wasm /path/to/sd-card
"""
import argparse
import json
from pathlib import Path
import sys

import extism

LOG = []


@extism.host_fn(name='print_msg', signature=([extism.ValType.I64], [extism.ValType.I64]))
def print_msg(plugin, inputs, outputs):
    text = plugin.input_string(inputs[0])
    LOG.append(text)
    sys.stdout.write(text)
    sys.stdout.flush()


@extism.host_fn(name='open_url', signature=([extism.ValType.I64], [extism.ValType.I64]))
def open_url(plugin, inputs, outputs):
    print(f'[open_url {plugin.input_string(inputs[0])}]')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('wasm', type=Path)
    parser.add_argument('card', type=Path)
    parser.add_argument('--host-folder', type=Path, help="the plugin's own folder on the computer (the plugin's host/)")
    parser.add_argument('--config', action='append', default=[], metavar='KEY=VALUE', help='plugin config (tests)')
    parser.add_argument('--host', action='append', default=[], help='host the plugin may fetch from')
    args = parser.parse_args()
    paths = {str(args.card.resolve()): 'pocket'}
    if args.host_folder: paths[str(args.host_folder.resolve())] = 'host'
    manifest = {'wasm': [{'path': str(args.wasm.resolve())}], 'allowed_paths': paths,
                'allowed_hosts': args.host, 'config': dict(c.split('=', 1) for c in args.config)}
    with extism.Plugin(manifest, wasi=True, functions=[print_msg, open_url]) as plugin:
        message = json.loads(plugin.call('start', b''))
        if message != 'Exit': raise SystemExit(f'unexpected message: {message}')


if __name__ == '__main__':
    main()
