"""P2 static forwarding with ONOS REST.

No automatic route decisions: all 209 paths are fixed before the experiment.
ONOS knows about these rules and will not delete them as unknown flows.
Run inside Mininet via run_p2.py (net and other P2 files must already exist).
"""
import base64
import json
import time
import urllib.error
import urllib.request
from collections import defaultdict

ONOS_URL = 'http://127.0.0.1:8181/onos/v1'
AUTH = 'Basic ' + base64.b64encode(b'onos:rocks').decode()
STATIC_PRIORITY = 42000


def onos(path, method='GET', payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {'Authorization': AUTH, 'Accept': 'application/json'}
    # Content-Type describes an outgoing JSON body: only POST needs it.
    if data is not None:
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(
        ONOS_URL + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        raise RuntimeError('ONOS REST HTTP %s at %s: %s' %
                           (exc.code, path, exc.read().decode(errors='replace')[:500])) from exc


def port_catre(switch, vecin):
    """Find the OpenFlow output port from switch to neighbor."""
    for link in net.links:
        a, b = link.intf1, link.intf2
        if a.node.name == switch and b.node.name == vecin:
            return net.get(switch).ports[a]
        if b.node.name == switch and a.node.name == vecin:
            return net.get(switch).ports[b]
    raise RuntimeError('Missing link: ' + switch + ' - ' + vecin)


flows = []


def regula(switch, ip, vecin):
    port = port_catre(switch, vecin)
    flows.append({
        'deviceId': 'of:' + net.get(switch).dpid,
        'priority': STATIC_PRIORITY,
        'timeout': 0,
        'isPermanent': True,
        'treatment': {'instructions': [{'type': 'OUTPUT', 'port': str(port)}]},
        'selector': {'criteria': [
            {'type': 'ETH_TYPE', 'ethType': '0x0800'},
            {'type': 'IPV4_DST', 'ip': ip + '/32'}
        ]}
    })


# 1) Outbound: IoT -> data centers.
for gateway in ['g1', 'g2']:
    regula(gateway, '10.0.0.241', 'w1')
    regula(gateway, '10.0.0.242', 'w1')

for switch, destination, neighbor in [
    ('w1', '10.0.0.241', 'w4'),
    ('w4', '10.0.0.241', 'w6'),
    ('w6', '10.0.0.241', 'dca'),
    ('w1', '10.0.0.242', 'w5'),
    ('w5', '10.0.0.242', 'dcb'),
]:
    regula(switch, destination, neighbor)

# 2) Return: data centers -> each IoT host.
for i in range(1, 41):
    ip = '10.0.0.' + str(i)
    gateway = 'g1' if i <= 20 else 'g2'
    regula('w6', ip, 'w4')
    regula('w4', ip, 'w1')
    regula('w5', ip, 'w1')
    regula('w1', ip, gateway)
    regula(gateway, ip, 'h' + str(i))

if len(flows) != 209:
    raise RuntimeError('Expected 209 rules, got ' + str(len(flows)))

# Register with ONOS; direct ovs-ofctl rules may be removed by ONOS.
# The REST API allows a batch, avoiding 209 separate network calls.
onos('/flows?appId=org.onosproject.rest', 'POST', {'flows': flows})

# Wait until the controller reports that the rules are actually added.
expected = defaultdict(int)
for flow in flows:
    expected[flow['deviceId']] += 1

for attempt in range(80):
    installed = 0
    for device, needed in expected.items():
        entries = onos('/flows/' + device).get('flows', [])
        ready = 0
        for entry in entries:
            if (int(entry.get('priority', -1)) == STATIC_PRIORITY and
                    entry.get('state') == 'ADDED' and
                    entry.get('appId') == 'org.onosproject.rest'):
                ready += 1
        installed += min(ready, needed)
    if installed == 209:
        break
    time.sleep(1)

print('STATIC rules in ONOS:', installed, '/209 (priority', STATIC_PRIORITY, ')', flush=True)
if installed != 209:
    raise RuntimeError('ONOS has not confirmed all 209 static rules. Check its flow table.')
