#!/usr/bin/env python3
"""Read-only comparison of actual application NetworkPolicy specs to the repository."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import yaml
ROOT = Path(__file__).resolve().parents[1]

def normalize(spec):
    value = dict(spec)
    for key in ('ingress', 'egress'):
        value.setdefault(key, [])
    value['policyTypes'] = sorted(value.get('policyTypes', []))
    return value

def expected():
    policies = {}
    for relative in ('k3s/base/networkpolicy-default-deny.yaml',
                     'k3s/base/networkpolicy-allow.yaml', 'k3s/postgres/postgres.yaml'):
        for doc in yaml.safe_load_all((ROOT / relative).read_text()):
            if doc and doc.get('kind') == 'NetworkPolicy':
                policies[doc['metadata']['name']] = normalize(doc['spec'])
    return policies

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', required=True)
    args = parser.parse_args()
    result = subprocess.run(['kubectl', '--kubeconfig', args.kubeconfig,
                             '--request-timeout=20s', '-n', 'distro-space', 'get',
                             'networkpolicy', '-o', 'json'], capture_output=True, text=True, timeout=30)
    if result.returncode:
        print('FAIL kubectl read; verify target and permissions', file=sys.stderr)
        return 1
    live = {d['metadata']['name']: normalize(d['spec']) for d in json.loads(result.stdout)['items']}
    want = expected()
    missing = sorted(want.keys() - live.keys())
    extra = sorted(live.keys() - want.keys())
    different = sorted(k for k in want.keys() & live.keys() if live[k] != want[k])
    print('Missing:', ', '.join(missing) or '-')
    print('Unexpected:', ', '.join(extra) or '-')
    print('Different specs:', ', '.join(different) or '-')
    if missing or extra or different:
        print('FAIL: review differences; do not delete unknown policies automatically')
        return 1
    print('PASS: all eight expected policy specs match (this does not prove enforcement)')
    return 0

if __name__ == '__main__':
    sys.exit(main())
