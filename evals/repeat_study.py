"""Reproduce the three-repeat, alternating-policy real-model study.

Export your own LABOPS_* model settings first; private .env files are not loaded.
No existing run is overwritten. There is no scripted model or result fallback.
"""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory = ROOT / 'evals' / 'runs' / (stamp + '-repeat-study')
    directory.mkdir(parents=True, exist_ok=False)
    index = {'started_utc': stamp, 'repetitions_per_task': 3,
             'policies': {}, 'phases': [], 'complete': False}
    index_path = directory / 'run-index.json'
    index_path.write_text(json.dumps(index, indent=2) + '\n')
    for repetition in range(1, 4):
        policies = ['iterative', 'one-shot'] if repetition % 2 else ['one-shot', 'iterative']
        for policy in policies:
            phase = directory / f'{policy}-repeat-{repetition}'
            subprocess.run([sys.executable, '-u', '-m', 'evals.harness',
                            '--limit', '20', '--runs', '1', '--repetition-start', str(repetition),
                            '--case-order-seed', str(20261201 + repetition),
                            '--strategy', policy, '--output', str(phase)], cwd=ROOT, check=True)
            index['policies'].setdefault(policy, []).append(str(phase.relative_to(ROOT)))
            index['phases'].append({'phase': policy, 'repetition': repetition,
                                   'case_order_seed': 20261201 + repetition,
                                   'completed_utc': datetime.now(timezone.utc).isoformat()})
            index_path.write_text(json.dumps(index, indent=2) + '\n')
    index['complete'] = True
    index['completed_utc'] = datetime.now(timezone.utc).isoformat()
    index_path.write_text(json.dumps(index, indent=2) + '\n')
    print('Completed 120 actual sessions. Index:', index_path)
    print('Summarize with: python3 -m evals.summarize_study', index_path)
    print('Run attacks separately with: python3 -m evals.adversarial')


if __name__ == '__main__':
    main()
