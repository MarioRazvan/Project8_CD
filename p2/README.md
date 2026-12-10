# Project 8 — P2: static vs reactive (simple, corrected)

**Purpose:** Study and verify a Mininet+ONOS experiment with 40 IoT hosts, 2 DCs, and four forwarding/load conditions. Uses your existing `~/project8/p1/p8_topology.py` (with lowercase `dca`, `dcb`).

## Simple Ubuntu commands

```bash
sudo docker start onos
sudo apt install -y unzip iperf3 python3-matplotlib python3-numpy
mkdir -p ~/project8/p2
unzip -o ~/Downloads/P2_SIMPLU_FINAL.zip -d ~/project8/p2
cd ~/project8/p2
python3 -m py_compile *.py
sudo mn -c
sudo python3 run_p2.py --count 10 --repeats 1 --start-run 99
# Only if the short test works:
sudo python3 run_p2.py --count 120 --repeats 5
python3 p2_graphs.py --count 120
```

P2 produces `logs/{static|reactive}_bulk{0|2}_r{N}/` with per-message CSV, control probe CSV, raw port counters, iperf3 logs, and a `summary.json` with `valid` status. Plots and run summaries go in `graphs/`.

**Honesty about measurement:** first-ping RTT minus steady-state RTT is only a cold-start proxy, NOT an exact controller Packet-In→Flow-Mod interval. Static ARP vs reactive ARP discovery may affect cold starts. Without an explicit trunk capacity the ONOS byte counters do not produce valid utilization percentages. More explanation in `GHID_P2_FINAL.txt`.

**Academic rules:** The course PDF explicitly disallows AI-assisted code/text and requires disclosure. This package is study material; follow your instructor's rules on deliverables and attribution. The files were checked offline; live Mininet+ONOS results must be validated on your VM.
