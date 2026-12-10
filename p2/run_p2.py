"""One-command launcher for P2: fresh Mininet and ONOS mode per experiment.
Run on your Ubuntu VM: sudo python3 run_p2.py --count 120 --repeats 5
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.request
from functools import partial
from pathlib import Path

BASE = Path(__file__).resolve().parent
P1 = BASE.parent / 'p1'
ONOS = 'http://127.0.0.1:8181/onos/v1'
AUTH = 'Basic ' + base64.b64encode(b'onos:rocks').decode()


def onos_request(path, method='GET'):
    req = urllib.request.Request(ONOS + path, method=method,
                                 headers={'Authorization': AUTH})
    with urllib.request.urlopen(req, timeout=12) as r:
        data = r.read().decode()
        return json.loads(data) if data else {}


def select_mode(mode):
    method = 'DELETE' if mode == 'static' else 'POST'
    onos_request('/applications/org.onosproject.fwd/active', method)
    app = onos_request('/applications/org.onosproject.fwd')
    state = app.get('state', app.get('application', {}).get('state', 'unknown'))
    print('ONOS fwd state:', state, '(wanted:', 'INACTIVE' if mode == 'static' else 'ACTIVE', ')')
    if state != 'unknown' and (state == 'ACTIVE') != (mode == 'reactive'):
        raise RuntimeError('ONOS did not switch to the requested mode')


def clear_previous_static_flows():
    """Remove only this P2 experiment's old ONOS REST rules.

    We do NOT remove other projects' REST flows or ONOS core flows.
    """
    data = onos_request('/flows')
    old = []
    for rule in data.get('flows', []):
        if (rule.get('appId') == 'org.onosproject.rest' and
                int(rule.get('priority', -1)) == 42000 and
                str(rule.get('deviceId', '')).startswith('of:')):
            old.append(rule)
    if not old:
        return
    print('Removing', len(old), 'old P2 static rules from ONOS...', flush=True)
    for rule in old:
        url = '/flows/' + str(rule['deviceId']) + '/' + str(rule['id'])
        onos_request(url, method='DELETE')
    # Let ONOS finish deleting before beginning the new measurement.
    for attempt in range(20):
        remaining = [rule for rule in onos_request('/flows').get('flows', [])
                     if rule.get('appId') == 'org.onosproject.rest' and
                     int(rule.get('priority', -1)) == 42000]
        if not remaining:
            return
        time.sleep(0.5)
    raise RuntimeError('ONOS still has stale P2 static flows; avoid mixed-mode runs')


def main():
    parser = argparse.ArgumentParser(description='P2: static vs reactive, 40 hosts')
    parser.add_argument('--count', type=int, default=120,
                        help='UDP messages per host (also approximate seconds)')
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--start-run', type=int, default=1)
    parser.add_argument('--mode', choices=['static', 'reactive', 'both'], default='both')
    parser.add_argument('--bulk', choices=['0', '2', 'both'], default='both')
    args = parser.parse_args()

    if os.geteuid() != 0:
        parser.error('Run with sudo (Mininet needs root).')
    if args.count < 10 or args.repeats < 1 or args.start_run < 1:
        parser.error('count>=10, repeats>=1 and start-run>=1')
    if not (P1 / 'p8_topology.py').is_file():
        parser.error('Missing existing P1 topology: ' + str(P1 / 'p8_topology.py'))

    modes = ['static', 'reactive'] if args.mode == 'both' else [args.mode]
    bulks = [0, 2] if args.bulk == 'both' else [int(args.bulk)]
    tests = [(mode, bulk, i)
             for i in range(args.start_run, args.start_run + args.repeats)
             for mode in modes for bulk in bulks]
    for mode, bulk, index in tests:
        folder = BASE / 'logs' / f'{mode}_bulk{bulk}_r{index}'
        if folder.exists() and any(folder.iterdir()):
            parser.error('Will not overwrite existing data: ' + str(folder))

    # Import Mininet only on Ubuntu; this file can still be syntax-checked elsewhere.
    from mininet.clean import cleanup
    from mininet.link import TCLink
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController
    sys.path.insert(0, str(P1))
    from p8_topology import IoTWANTopo
    sample = IoTWANTopo(n=20)
    if not {'dca', 'dcb'}.issubset(set(sample.hosts())):
        raise RuntimeError("P1 cloud host names must be lowercase dca/dcb (check p8_topology.py)")

    onos_request('/devices')  # Fail early if ONOS REST is unavailable.
    print('Ready to run', len(tests), 'fresh experiments.')

    for no, (mode, bulk, index) in enumerate(tests, start=1):
        print(f'\n===== {no}/{len(tests)}: {mode} / bulk={bulk} / run={index} =====', flush=True)
        cleanup()
        select_mode(mode)
        net = None
        try:
            net = Mininet(topo=IoTWANTopo(n=20), controller=None,
                          switch=partial(OVSSwitch, protocols='OpenFlow13'),
                          link=TCLink)
            net.addController('c0', controller=RemoteController,
                              ip='127.0.0.1', port=6653)
            net.start()
            if not net.waitConnected(timeout=20):
                raise RuntimeError('Not all OpenFlow switches connected to ONOS')
            if len(net.hosts) != 42 or len(net.switches) != 8 or len(net.links) != 50:
                raise RuntimeError('Topology mismatch: expected 42 hosts, 8 switches, 50 links')
            if not {'dca', 'dcb'}.issubset(net.nameToNode):
                raise RuntimeError('In p8_topology.py rename dcA/dcB to dca/dcb')

            # Controller remembers previously installed REST flows across experiments.
            # Remove the old P2 ones so reactive mode is truly reactive.
            clear_previous_static_flows()

            if mode == 'static':
                net.staticArp()  # Static forwarding needs manually defined ARP entries.
                code = (BASE / 'static_flows.py').read_text()
                exec(compile(code, 'static_flows.py', 'exec'), {'net': net})
                # Check static paths BEFORE running the expensive workload.
                # This makes a missing OVS rule/port obvious immediately.
                paths = [('h1', '10.0.0.241'), ('h21', '10.0.0.242')]
                if bulk == 2:
                    paths.append(('h21', '10.0.0.241'))
                for host, destination in paths:
                    result = net.get(host).cmd(f'ping -n -c 2 -W 2 {destination}')
                    print(f'STATIC CHECK {host} -> {destination}:\n{result}', flush=True)
                    received = re.search(r'(\d+) received', result)
                    if received is None or int(received.group(1)) == 0:
                        raise RuntimeError(
                            f'Static connectivity failed: {host} -> {destination}. '
                            'Inspect OpenFlow rules and port numbers before retrying.')

            code = (BASE / 'p2_tests.py').read_text()
            exec(compile(code, 'p2_tests.py', 'exec'),
                 {'net': net, 'P2_DIR': str(BASE), 'MODE': mode,
                  'BULK': bulk, 'RUN': index, 'COUNT': args.count})
        finally:
            if net is not None:
                net.stop()
            cleanup()
        time.sleep(2)

    print('\nAll experiments completed. Create graphs with:')
    print(f'python3 {BASE / "p2_graphs.py"} --count {args.count}')


if __name__ == '__main__':
    main()
