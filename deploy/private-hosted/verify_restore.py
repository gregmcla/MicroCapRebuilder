#!/usr/bin/env python3
"""Offline semantic checks on an isolated native restore; never resume work."""
import argparse
import json
import math
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))


def verify(restored_root):
    data = Path(restored_root).resolve() / 'data'
    if data == (ROOT / 'data').resolve():
        raise ValueError('semantic verifier requires an isolated restore, not runtime data')
    if not (data / 'portfolios.json').is_file():
        raise ValueError('restore registry missing')
    os.environ['MCR_DATA_DIR'] = str(data)
    import data_files
    import portfolio_state
    import portfolio_registry
    import evaluation_ledger
    from verify_ledger import derive_holdings
    # Legacy roots are deliberately redirected before any state read. Even
    # fetch_prices=False normally probes regime; this diagnostic must not.
    data_files.DATA_DIR = data
    data_files.PORTFOLIOS_DIR = data / 'portfolios'
    data_files.CONFIG_FILE = data / 'config.json'
    old_regime = portfolio_state._get_cached_regime_analysis
    portfolio_state._get_cached_regime_analysis = lambda _config: SimpleNamespace(regime='UNKNOWN')
    reports, errors = [], []
    try:
        registry = portfolio_registry.load_registry(strict=True)
        for desk in portfolio_registry.list_portfolios(active_only=False):
            state = portfolio_state.load_portfolio_state(fetch_prices=False, portfolio_id=desk.id)
            derived = derive_holdings(state.transactions)
            if any(shares < 0 for shares in derived.values()):
                errors.append(desk.id + ': negative ledger holdings')
            if not state.positions.empty and state.positions['ticker'].duplicated().any():
                errors.append(desk.id + ': duplicate position rows')
            actual = dict(zip(state.positions['ticker'], state.positions['shares'].astype(int)))
            if actual != derived:
                errors.append(desk.id + ': holdings do not reconcile')
            if not math.isfinite(state.cash):
                errors.append(desk.id + ': cash is not finite')
            base = data / 'portfolios' / desk.id
            ledger = base / 'evaluation' / 'ledger.jsonl'
            verification = evaluation_ledger.verify_ledger(ledger)
            if not verification.ok:
                errors.extend(desk.id + ': ' + error for error in verification.errors)
            # Verify structure of durable work; no finalization/approval dispatch.
            pending = []
            for pattern in ('.last_analysis*.json', '.executing*.json', '.decisions*.json',
                            'journal_pending/*.json', 'execution_recovery/*.json'):
                for path in base.glob(pattern):
                    doc = json.loads(path.read_text())
                    if not isinstance(doc, dict):
                        errors.append(desk.id + ': pending record is not an object')
                    pending.append(str(path.relative_to(data)))
            reports.append({'desk': desk.id, 'lifecycle': desk.status, 'holdings_reconcile': actual == derived,
                            'evaluation_events': verification.event_count, 'durable_pending': len(pending)})
        for path in (data / 'telegram' / 'pending').glob('*.json'):
            json.loads(path.read_text())
        registered = set(registry['portfolios'])
        preserved_unregistered = sorted(p.name for p in (data / 'portfolios').iterdir() if p.is_dir() and p.name not in registered)
    finally:
        portfolio_state._get_cached_regime_analysis = old_regime
    return {'ok': not errors, 'desks': reports, 'preserved_unregistered': preserved_unregistered, 'errors': errors,
            'limitations': ['No provider calls, risk replay, execution, promotion or finalization performed.',
                            'Hashes/manifest verification is a separate prerequisite.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('restored_root', type=Path)
    args = parser.parse_args()
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if any(word in key for word in ('API_KEY', 'TOKEN', 'SECRET', 'PASSWORD')):
            os.environ[key] = ''
    def no_network(*args, **kwargs):
        raise OSError('restore verification is offline')
    socket.socket.connect = no_network
    result = verify(args.restored_root)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['ok'] else 1)
