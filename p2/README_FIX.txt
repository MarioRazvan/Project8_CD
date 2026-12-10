P2 Project 8 — repair for 100% packet loss in STATIC mode
==========================================================

WHAT FAILED
- Sender logs show UDP sent, but dca/dcb receive zero; ping fails too.
- The previous static_flows.py reported 209 calls to ovs-ofctl but did not
  verify the rules survived on the switches.
- ONOS can remove direct ovs-ofctl flows because it considers them unknown.

WHAT CHANGED
1. static_flows.py now installs the SAME 209 fixed paths THROUGH ONOS REST.
   This is still STATIC: all paths are decided before experiments start.
   No reactive routing decisions are made during the STATIC run.
2. run_p2.py deletes only the old P2 REST rules (priority 42000) before each
   run, avoiding contamination of REACTIVE experiments.
3. run_p2.py tests h1 -> dca and h21 -> dcb with 2 pings before starting
   any telemetry. The run STOPS immediately if these pings fail.
4. p2_tests.py refuses to mark a run valid when either DC receives zero UDP.
5. Existing P1 files and folders are unchanged.

INSTALL IN UBUNTU
Close the running P2 script using Ctrl+C. If you still have a Mininet
prompt, type exit. Copy this ZIP into Ubuntu's Downloads folder.

Run in an ORDINARY Ubuntu terminal:
    mkdir -p ~/project8/p2
    unzip -o ~/Downloads/P2_STATIC_REST_FIX.zip -d ~/project8/p2
    cd ~/project8/p2
    python3 -m py_compile *.py
    grep -n 'STATIC CHECK' run_p2.py
    sudo docker start onos
    sudo mn -c

TEST ONLY ONE SMALL STATIC RUN:
    sudo python3 run_p2.py --mode static --bulk 0 --count 10 --repeats 1 --start-run 101

WHAT GOOD OUTPUT LOOKS LIKE
    STATIC rules in ONOS: 209 /209 (priority 42000 )
    STATIC CHECK h1 -> 10.0.0.241:
    ... 2 packets transmitted, 2 received ...
    STATIC CHECK h21 -> 10.0.0.242:
    ... 2 packets transmitted, 2 received ...
    UDP: .../400 received
    dca: loss=..., p50=..., p95=...
    dcb: loss=..., p50=..., p95=...
    RUN VALID

Exact packet-loss and latency values are NOT guaranteed. If either STATIC
CHECK ping fails, the script stops before spending 120 seconds on a bad run.

IF IT STILL FAILS
Please share the 'STATIC rules in ONOS', 'STATIC CHECK' and error output.
This package was syntax-checked and tested with a mocked ONOS REST API, but
it was NOT run against your actual ONOS 2.7.0 VM; test on your machine.

CAUTION
The course PDF forbids AI-assisted submitted code/text and requires disclosure.
Use this as study/debugging material subject to the instructor's rules.
