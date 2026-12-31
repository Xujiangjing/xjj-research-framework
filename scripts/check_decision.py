#!/usr/bin/env python3
"""Validate internal decision-record consistency; not scientific evidence verification."""
import argparse
import json
import math
from pathlib import Path

GATES = {f'G{i}' for i in range(1, 7)}

def check(record):
    if not isinstance(record, dict):
        return ['record must be an object']
    errors = []
    for k in ('candidate', 'central_claim', 'rationale', 'next_action', 'reopen_condition'):
        if not isinstance(record.get(k), str) or not record[k].strip():
            errors.append(f'{k}: nonempty string required')
    stage = record.get('stage')
    decision = record.get('decision')
    if stage not in ('pilot', 'full-study', 'submission'):
        errors.append('stage: pilot, full-study or submission required')
    if decision not in ('GO', 'PIVOT', 'STOP', 'HOLD'):
        errors.append('invalid decision')
    if record.get('confidence') not in ('low', 'medium', 'high'):
        errors.append('invalid confidence')
    gates = record.get('gates')
    if not isinstance(gates, dict) or set(gates) != GATES:
        return errors + ['exactly G1–G6 required']
    for k, gate in gates.items():
        if not isinstance(gate, dict):
            errors.append(f'{k}: expected object'); continue
        status = gate.get('status')
        if status not in ('PASS','FAIL','UNKNOWN','NA'):
            errors.append(f'{k}: invalid status')
        evidence = gate.get('evidence')
        if not isinstance(evidence, list) or any(not isinstance(x, str) or not x.strip() for x in evidence):
            errors.append(f'{k}: evidence must be a list of nonempty IDs')
        elif status in ('PASS','FAIL') and not evidence:
            errors.append(f'{k}: evidence IDs required for {status}')
        if not isinstance(gate.get('reason'), str) or not gate['reason'].strip():
            errors.append(f'{k}: reason required')
        if decision == 'GO':
            if status == 'FAIL':
                errors.append(f'{k}: FAIL blocks GO')
            if status == 'UNKNOWN' and (stage != 'pilot' or k in {'G1','G2','G3','G4'}):
                errors.append(f'{k}: UNKNOWN blocks GO at {stage}')
    if decision == 'STOP' and not any(isinstance(g, dict) and g.get('status') == 'FAIL' for g in gates.values()):
        errors.append('STOP requires at least one documented FAIL; otherwise consider HOLD')
    cost = record.get('cost')
    if not isinstance(cost, dict):
        errors.append('cost required')
    else:
        numbers = [cost.get(k) for k in ('authorized_paid','actual_paid')]
        if any(not isinstance(n, (int,float)) or isinstance(n,bool) or not math.isfinite(n) or n<0 for n in numbers):
            errors.append('cost amounts must be finite and nonnegative')
        elif numbers[1] > numbers[0]:
            errors.append('actual paid cost exceeds authorized budget; disclose violation')
    return errors

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    try:
        errors = check(json.loads(args.file.read_text(encoding='utf-8')))
    except (OSError, ValueError) as e:
        parser.exit(2, f'Unable to read decision: {e}\n')
    if errors:
        print('\n'.join('ERROR: '+e for e in errors)); return 1
    print('PASS: decision record is structurally consistent (scientific validity not assessed).')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
