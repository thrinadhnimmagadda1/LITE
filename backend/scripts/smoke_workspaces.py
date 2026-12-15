"""Live HTTP isolation smoke check; intentionally not a generation load benchmark."""
import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import requests


def run(base, users):
    def user(_):
        started = time.monotonic()
        created = requests.post(base + '/workspaces/', json={}, timeout=15)
        created.raise_for_status()
        workspace = created.json()
        url = base + '/workspaces/' + workspace['id'] + '/'
        header = {'Authorization': 'Bearer ' + workspace['token']}
        response = requests.get(url, headers=header, timeout=15)
        response.raise_for_status()
        assert response.json()['id'] == workspace['id']
        return workspace, time.monotonic() - started

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=users) as pool:
        results = list(pool.map(user, range(users)))
    for index, (workspace, _) in enumerate(results):
        other = results[(index + 1) % len(results)][0]
        if users > 1:
            denied = requests.get(base + '/workspaces/' + workspace['id'] + '/',
                                  headers={'Authorization': 'Bearer ' + other['token']}, timeout=15)
            assert denied.status_code == 403
    latencies = sorted(seconds for _, seconds in results)
    return {'check': 'workspace creation/read and cross-token rejection',
            'users': users, 'passed': True, 'elapsed_seconds': round(time.monotonic() - started, 3),
            'create_and_read_median_seconds': round(statistics.median(latencies), 3),
            'create_and_read_max_seconds': round(max(latencies), 3),
            'includes_arxiv_pdf_or_generation_load': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='http://127.0.0.1:8000/api')
    parser.add_argument('--users', type=int, default=10, choices=range(1, 21))
    args = parser.parse_args()
    print(json.dumps(run(args.base.rstrip('/'), args.users), indent=2))
