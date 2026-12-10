"""P2: one experiment (40 UDP senders, 10-Hz probes, optional 2 TCP flows).
Run from Mininet using px exec(..., {'net': net, 'MODE': ..., 'BULK': ..., 'RUN': ..., 'COUNT': ...}).
The optional run_p2.py launches this script automatically.
"""
import base64
import csv
import json
import os
import re
import statistics
import threading
import time
import urllib.request
from pathlib import Path

# Retain the directory used by the original, working P1/P2 setup.
BASE = Path(globals().get('P2_DIR', os.environ.get('P2_DIR', '/home/mario/project8/p2')))
UDP = BASE / 'udp_telemetry.py'
MODE = globals().get('MODE', 'static')
BULK = int(globals().get('BULK', 0))
RUN = int(globals().get('RUN', 1))
COUNT = int(globals().get('COUNT', 120))

if MODE not in ('static', 'reactive') or BULK not in (0, 2) or COUNT < 10 or RUN < 1:
    raise ValueError('Use MODE=static/reactive, BULK=0/2, COUNT>=10, RUN>=1')
if not UDP.is_file():
    raise FileNotFoundError('Missing ' + str(UDP))

folder = BASE / 'logs' / f'{MODE}_bulk{BULK}_r{RUN}'
if folder.exists() and any(folder.iterdir()):
    raise FileExistsError('Results already exist; use another RUN: ' + str(folder))
folder.mkdir(parents=True, exist_ok=True)
print(f'P2: mode={MODE}, bulk={BULK}, run={RUN}, seconds={COUNT}', flush=True)

open_files = []
processes = []
stop_stats = threading.Event()


def start(host, command, filename):
    """Start a real process in a Mininet host and save its output."""
    out = open(folder / filename, 'w', encoding='utf-8')
    open_files.append(out)
    p = net.get(host).popen(command, stdout=out, stderr=out)
    processes.append(p)
    return p


def port_stats():
    """Every second, obtain raw port counters through ONOS REST."""
    userpass = base64.b64encode(b'onos:rocks').decode()
    url = 'http://127.0.0.1:8181/onos/v1/statistics/ports'
    with open(folder / 'port_stats.csv', 'w', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(['time_ns', 'device', 'port', 'bytes_sent', 'bytes_received'])
        while not stop_stats.is_set():
            try:
                request = urllib.request.Request(
                    url, headers={'Authorization': 'Basic ' + userpass})
                with urllib.request.urlopen(request, timeout=2) as response:
                    data = json.load(response)
                stamp = time.time_ns()
                for device in data.get('statistics', []):
                    for port in device.get('ports', []):
                        writer.writerow([stamp, device.get('device', ''),
                                         port.get('port', ''),
                                         port.get('bytesSent', ''),
                                         port.get('bytesReceived', '')])
                output.flush()
            except Exception as error:
                # Traffic must still run if a statistics API call fails.
                with open(folder / 'port_stats_errors.txt', 'a') as f:
                    f.write(str(error) + '\n')
            stop_stats.wait(1)


def parse_ping(path):
    """Extract RTT for every successful ping from the unmodified ping log."""
    values = {}
    pattern = re.compile(r'icmp_seq=(\d+).*?time=([0-9.]+)')
    for line in path.read_text(errors='replace').splitlines():
        m = pattern.search(line)
        if m:
            values[int(m.group(1))] = float(m.group(2))
    return values


receivers = []
clients = []
probes = []
senders = []
collector = None
start_ns = time.time_ns()

try:
    for dc, first_id in [('dca', 1), ('dcb', 21)]:
        receivers.append(start(dc, ['python3', '-u', str(UDP), 'recv',
                                    '--label', dc, '--first-id', str(first_id),
                                    '--hosts', '20', '--count', str(COUNT),
                                    '--duration', str(COUNT + 12)], 'udp_' + dc + '.log'))

    if BULK == 2:
        for port in [5201, 5202]:
            start('dca', ['iperf3', '-s', '-1', '-p', str(port)],
                  'iperf_server_' + str(port) + '.log')

    time.sleep(0.8)  # Allow receivers and TCP servers to bind their ports.
    if BULK == 2:
        for host, port in [('h1', 5201), ('h21', 5202)]:
            clients.append(start(host, ['iperf3', '-c', '10.0.0.241',
                                        '-p', str(port), '-t', str(COUNT + 7), '-J'],
                                 'iperf_' + host + '.json'))

    collector = threading.Thread(target=port_stats, daemon=True)
    collector.start()

    # Two control-probe streams, each at 10 Hz, while the UDP load is running.
    for host, dest in [('h2', '10.0.0.241'), ('h22', '10.0.0.242')]:
        probes.append(start(host, ['ping', '-n', '-i', '0.1', '-c',
                                   str(COUNT * 10), '-W', '1', dest],
                            'ping_' + host + '.txt'))

    # 40 simultaneous senders, each emitting exactly COUNT 200-byte packets.
    for i in range(1, 41):
        dest = '10.0.0.241' if i <= 20 else '10.0.0.242'
        senders.append(start('h' + str(i),
                             ['python3', '-u', str(UDP), 'send',
                              '--host-id', str(i), '--dest', dest,
                              '--count', str(COUNT), '--interval', '1'],
                             'sender_h' + str(i) + '.log'))

    for p in senders + probes + receivers + clients:
        p.wait()

finally:
    stop_stats.set()
    if collector is not None:
        collector.join(timeout=3)
    for p in processes:
        if p.poll() is None:
            p.terminate()
    for p in processes:
        if p.poll() is None:
            try:
                p.wait(timeout=2)
            except Exception:
                p.kill()
    for f in open_files:
        f.close()

# Convert ALL received packets (not only the first/last one) into one CSV.
fields = ['site', 'host', 'seq', 'bytes', 'sent_ns', 'received_ns', 'latency_ms']
receivers_summary = {}
row_count = 0
with open(folder / 'udp_messages.csv', 'w', newline='') as output:
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for dc in ['dca', 'dcb']:
        for line in (folder / ('udp_' + dc + '.log')).read_text().splitlines():
            if line.startswith('RECEIVED '):
                parsed = dict(field.split('=', 1) for field in line.split()[1:])
                parsed['site'] = dc
                writer.writerow({key: parsed[key] for key in fields})
                row_count += 1
            elif line.startswith('SUMMARY_JSON '):
                receivers_summary[dc] = json.loads(line[len('SUMMARY_JSON '):])

# The first successful probe minus the steady-state median is NOT the
# internal ONOS flow-installation time. ARP and other delays can affect it.
probe_summary = {}
for host in ['h2', 'h22']:
    values = parse_ping(folder / ('ping_' + host + '.txt'))
    kept = [rtt for seq, rtt in values.items() if seq > COUNT * 2]
    cold = (round(values[1] - statistics.median(kept), 3)
            if 1 in values and kept else None)
    probe_summary[host] = {
        'expected': COUNT * 10,
        'received': len(values),
        'loss_percent': round(100 * (1 - len(values) / (COUNT * 10)), 3),
        'cold_rtt_penalty_ms': cold,
        'first_reply_received': 1 in values,
        'p50_after_warmup_ms': round(statistics.median(kept), 3) if kept else None,
    }
    with open(folder / ('probe_' + host + '.csv'), 'w', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(['seq', 'rtt_ms'])
        writer.writerows(sorted(values.items()))

iperf_ok = True
if BULK == 2:
    for host, p in zip(['h1', 'h21'], clients):
        path = folder / ('iperf_' + host + '.json')
        try:
            result = json.loads(path.read_text())
            if p.returncode != 0 or result.get('error') or not result.get('end'):
                iperf_ok = False
        except (OSError, ValueError):
            iperf_ok = False

sender_ok = all(p.returncode == 0 for p in senders)
expected_received = sum(x['received_packets'] for x in receivers_summary.values())
# Do not accept a run with no usable telemetry at either data center.
# Packet loss can be measured, but p50/p95 need actual received samples.
received_at_both = (len(receivers_summary) == 2 and
                    all(receivers_summary[dc]['received_packets'] > 0
                        for dc in ('dca', 'dcb')))
valid = (sender_ok and iperf_ok and received_at_both and
         row_count == expected_received and
         all(p.returncode == 0 for p in receivers))

summary = {
    'mode': MODE, 'bulk': BULK, 'run': RUN, 'count': COUNT,
    'duration_target_s': COUNT, 'udp_offered_messages_per_s': 40,
    'udp_payload_bytes': 200,
    'start_ns': start_ns, 'end_ns': time.time_ns(),
    'receivers': receivers_summary, 'csv_rows': row_count,
    'probes': probe_summary, 'tcp_ok': iperf_ok,
    'senders_ok': sender_ok, 'received_at_both': received_at_both, 'valid': valid,
    'flow_setup_note': 'cold RTT minus steady RTT: proxy, not packet-in to flow-mod',
}
(folder / 'summary.json').write_text(json.dumps(summary, indent=2))

print(f'UDP: {row_count}/{COUNT * 40} received, data saved to {folder}')
for dc, result in receivers_summary.items():
    print(f"{dc}: loss={result['packet_loss_percent']}%, "
          f"p50={result['p50_one_way_latency_ms']}ms, "
          f"p95={result['p95_one_way_latency_ms']}ms")
if not valid:
    print('RUN INVALID: at least one required delivery or process check failed.')
    if not received_at_both:
        print('CHECK: no UDP data at dca or dcb; inspect static connectivity and ARP.')
    raise RuntimeError('Invalid run: inspect receiver, sender, iperf3 and summary logs at ' + str(folder))
print('RUN VALID; ONOS statistics in port_stats.csv')
