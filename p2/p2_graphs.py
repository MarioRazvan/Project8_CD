"""P2: read real CSV logs, calculate P50/P95/loss and graph 4 scenarios.
Default: results with COUNT=120. Never invent or type measurements.
"""
import argparse
import csv
import json
import math
import os
import statistics
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

BASE = Path(os.environ.get('P2_DIR', '/home/mario/project8/p2'))
SCENARIOS = [('static', 0), ('static', 2), ('reactive', 0), ('reactive', 2)]


def percentile(numbers, percent):
    values = sorted(numbers)
    if not values:
        return None
    pos = (len(values) - 1) * percent / 100
    lo = int(pos)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def mean_ci95(numbers):
    """Mean and Student-t 95% CI for the five-run P2 design."""
    if not numbers:
        return None, None
    mean = statistics.mean(numbers)
    if len(numbers) < 5:
        return mean, None  # Fewer than the five required P2 repeats.
    # Student-t 95% two-sided critical values (degrees of freedom = n-1).
    critical = {5: 2.776, 6: 2.571, 7: 2.447, 8: 2.365,
                9: 2.306, 10: 2.262, 11: 2.228, 12: 2.201,
                13: 2.179, 14: 2.160, 15: 2.145, 16: 2.131,
                17: 2.120, 18: 2.110, 19: 2.101, 20: 2.093}
    if len(numbers) > 20:
        return mean, None  # Keep the calculation easy to audit.
    ci = critical[len(numbers)] * statistics.stdev(numbers) / math.sqrt(len(numbers))
    return mean, ci


def read_run(folder, count, dc):
    summary = json.loads((folder / 'summary.json').read_text())
    if not summary.get('valid'):
        raise ValueError('Run marked invalid: ' + str(folder))
    if summary['count'] != count:
        raise ValueError('Wrong duration: ' + str(folder))
    warm = int(count * 0.2)  # Discard first 20% of each sender/probe.
    latency = []
    with open(folder / 'udp_messages.csv', newline='') as f:
        for row in csv.DictReader(f):
            if row['site'] == dc and int(row['seq']) > warm:
                latency.append(float(row['latency_ms']))
    if not latency:
        raise ValueError('No UDP data after warm-up in ' + str(folder))
    expected = 20 * (count - warm)
    if len(latency) > expected:
        raise ValueError('Unexpected duplicate UDP rows in ' + str(folder))

    host = 'h2' if dc == 'dca' else 'h22'
    rtts = []
    with open(folder / ('probe_' + host + '.csv'), newline='') as f:
        for row in csv.DictReader(f):
            if int(row['seq']) > count * 2:
                rtts.append(float(row['rtt_ms']))
    proxy = summary['probes'][host]['cold_rtt_penalty_ms']
    return {
        'mean': statistics.mean(latency),
        'p50': percentile(latency, 50),
        'p95': percentile(latency, 95),
        'loss': 100 * (expected - len(latency)) / expected,
        'probe_rtt_p50': percentile(rtts, 50),
        'cold_proxy': proxy,
        'udp_samples': len(latency),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=120)
    args = parser.parse_args()
    graphs = BASE / 'graphs'
    graphs.mkdir(exist_ok=True)
    all_rows = []

    for dc in ['dca', 'dcb']:
        for mode, bulk in SCENARIOS:
            folders = sorted((BASE / 'logs').glob(f'{mode}_bulk{bulk}_r*'))
            values = []
            for folder in folders:
                if not (folder / 'summary.json').is_file():
                    continue
                summary = json.loads((folder / 'summary.json').read_text())
                if summary.get('count') != args.count:
                    continue
                values.append(read_run(folder, args.count, dc))
            if not values:
                raise FileNotFoundError(f'Missing P2 results: {dc} {mode} bulk={bulk}, count={args.count}')
            row = {'dc': dc, 'mode': mode, 'bulk': bulk,
                   'runs': len(values), 'count': args.count,
                   'udp_samples': sum(v['udp_samples'] for v in values)}
            for key in ['mean', 'p50', 'p95', 'loss', 'probe_rtt_p50', 'cold_proxy']:
                series = [v[key] for v in values if v[key] is not None]
                row[key], row[key + '_ci95'] = mean_ci95(series)
            all_rows.append(row)

    with open(graphs / 'p2_summary.csv', 'w', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=list(all_rows[0]))
        writer.writeheader()
        for row in all_rows:
            writer.writerow({k: round(v, 3) if isinstance(v, float) else v
                             for k, v in row.items()})

    # Make just a few graphs that are easy to explain during the presentation.
    for dc in ['dca', 'dcb']:
        rows = [r for r in all_rows if r['dc'] == dc]
        labels = [f"{r['mode']}\nbulk {r['bulk']}" for r in rows]
        x = list(range(4))
        fig, ax = plt.subplots(figsize=(9, 5))
        for shift, key, label in [(-0.25, 'p50', 'p50'), (0, 'p95', 'p95')]:
            width = 0.25
            ax.bar([i + shift for i in x], [r[key] for r in rows], width,
                   yerr=[r[key + '_ci95'] or 0 for r in rows],
                   capsize=3, label=label)
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.set_ylabel('One-way UDP latency (ms)')
        ax.set_title(f'{dc.upper()} - Static vs Reactive, {args.count}s')
        ax.legend()
        ax.grid(axis='y', alpha=0.2)
        fig.tight_layout()
        fig.savefig(graphs / f'p2_{dc}.png', dpi=150)
        plt.close(fig)

    for key, name, ylabel in [('loss', 'loss', 'UDP packet loss after warm-up (%)'),
                              ('probe_rtt_p50', 'control_rtt', 'Control RTT p50 (ms)'),
                              ('cold_proxy', 'flow_setup_proxy', 'Cold RTT penalty (ms), estimate')]:
        fig, ax = plt.subplots(figsize=(10, 5))
        x = list(range(len(all_rows)))
        labels = [f"{r['dc']}\n{r['mode']}\nb{r['bulk']}" for r in all_rows]
        ax.bar(x, [r[key] if r[key] is not None else math.nan for r in all_rows],
               yerr=[r[key + '_ci95'] or 0 for r in all_rows], capsize=3)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=8)
        ax.set_ylabel(ylabel)
        ax.set_title('P2 - ' + name.replace('_', ' '))
        ax.grid(axis='y', alpha=0.2)
        fig.tight_layout()
        fig.savefig(graphs / f'p2_{name}.png', dpi=150)
        plt.close(fig)

    for row in all_rows:
        print(f"{row['dc']:3s} {row['mode']:8s} bulk={row['bulk']} "
              f"n={row['runs']} p95={row['p95']:.2f}ms loss={row['loss']:.2f}%")
    print('Saved:', graphs / 'p2_summary.csv')
    if any(r['runs'] != 5 for r in all_rows):
        print('NOTE: 95% confidence intervals require 5-20 valid runs per scenario.')


if __name__ == '__main__':
    main()
