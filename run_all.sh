#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Project 8 - One-Command Reproducible Experiment & Plot Runner
# Data Communications (2026-2027) - Group 441G
# ==============================================================================

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
P3_DIR="${ROOT_DIR}/p3"
ONOS_CONTAINER="${ONOS_CONTAINER:-onos}"
ONOS_IMAGE="${ONOS_IMAGE:-onosproject/onos:2.7.0}"
ONOS_URL="http://127.0.0.1:8181/onos/v1"
ONOS_AUTH="onos:rocks"

MODE="full"
NO_RESUME=""

usage() {
    cat <<USAGE
Usage: sudo ./run_all.sh [OPTIONS]

Options:
  --full        Run the complete 95-run Core Matrix (120s x 5 repeats) + plots [default]
  --smoke       Run a fast 1-repeat, 30s sanity check (4 modes, bulk=2) + plots
  --plots-only  Skip Mininet runs and regenerate CSV summaries + PNG plots from existing logs
  --no-resume   Force re-running all tests even if summary.json already exists
  -h, --help    Show this help message
USAGE
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --full)       MODE="full"; shift ;;
        --smoke)      MODE="smoke"; shift ;;
        --plots-only) MODE="plots"; shift ;;
        --no-resume)  NO_RESUME="--no-resume"; shift ;;
        -h|--help)    usage; exit 0 ;;
        *)            echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done

if [[ "$MODE" != "plots" && "${EUID}" -ne 0 ]]; then
    echo "[ERROR] Mininet requires root privileges. Run with: sudo ./run_all.sh"
    exit 1
fi

check_onos() {
    curl -fsS -u "${ONOS_AUTH}" "${ONOS_URL}/devices" >/dev/null 2>&1
}

ensure_onos_running() {
    echo "[1/4] Checking ONOS controller availability..."
    if check_onos; then
        echo "      ONOS REST API is already reachable at ${ONOS_URL}."
    else
        echo "      ONOS not reachable. Checking Docker container '${ONOS_CONTAINER}'..."
        if docker ps -a --format '{{.Names}}' | grep -qx "${ONOS_CONTAINER}"; then
            docker start "${ONOS_CONTAINER}" >/dev/null
        else
            echo "      Creating new ONOS container (${ONOS_IMAGE})..."
            docker run -d --name "${ONOS_CONTAINER}" \
                -p 6653:6653 -p 8181:8181 -p 8101:8101 \
                "${ONOS_IMAGE}" >/dev/null
        fi

        echo -n "      Waiting for ONOS REST API to initialize"
        for _ in $(seq 1 60); do
            if check_onos; then
                echo " [OK]"
                break
            fi
            echo -n "."
            sleep 2
        done

        if ! check_onos; then
            echo ""
            echo "[ERROR] ONOS failed to start within 120 seconds."
            exit 1
        fi
    fi

    echo "      Ensuring OpenFlow provider is active..."
    curl -fsS -u "${ONOS_AUTH}" -X POST "${ONOS_URL}/applications/org.onosproject.openflow/active" >/dev/null || true
    sleep 2
}

cd "${P3_DIR}"
export P3_DIR

if [[ "${MODE}" == "full" ]]; then
    ensure_onos_running
    RESUME_FLAG="--resume"
    [[ -n "${NO_RESUME}" ]] && RESUME_FLAG=""

    echo "[2/4] Cleaning stale Mininet state..."
    mn -c >/dev/null 2>&1 || true

    echo "[3/4] Running full Core Experiment Matrix (95 runs x 120s, ~3.5-4h)..."
    python3 "${P3_DIR}/run_p3.py" \
        --suite all \
        --count 120 \
        --repeats 5 \
        --trunk-bw 10.0 \
        --bulk-rate 4.0 \
        ${RESUME_FLAG}

    echo "[4/4] Generating summary CSV and 95%-CI plots from raw logs..."
    python3 "${P3_DIR}/p3_graphs.py" --count 120

elif [[ "${MODE}" == "smoke" ]]; then
    ensure_onos_running
    echo "[2/4] Cleaning stale Mininet state..."
    mn -c >/dev/null 2>&1 || true

    echo "[3/4] Running fast smoke test (30s runs, 1 repeat, pathing suite)..."
    SMOKE_DIR="${ROOT_DIR}/smoke_test_tmp"
    mkdir -p "${SMOKE_DIR}"
    cp "${P3_DIR}"/*.py "${SMOKE_DIR}/"
    export P3_DIR="${SMOKE_DIR}"
    cd "${SMOKE_DIR}"

    python3 "${SMOKE_DIR}/run_p3.py" \
        --suite pathing \
        --count 30 \
        --repeats 1 \
        --trunk-bw 10.0 \
        --bulk-rate 4.0

    echo "[4/4] Generating smoke-test plots..."
    python3 "${SMOKE_DIR}/p3_graphs.py" --count 30
    echo "      Smoke test artifacts saved in: ${SMOKE_DIR}/graphs"
    exit 0

elif [[ "${MODE}" == "plots" ]]; then
    echo "[1/1] Regenerating summary CSV and plots from existing logs in ${P3_DIR}/logs..."
    python3 "${P3_DIR}/p3_graphs.py" --count 120
fi

echo ""
echo "=============================================================================="
echo "Done! Outputs available at:"
echo "  - Raw logs:    ${P3_DIR}/logs/"
echo "  - Summary CSV: ${P3_DIR}/graphs/p3_summary.csv"
echo "  - Figures:     ${P3_DIR}/graphs/*.png"
echo "=============================================================================="
