#!/usr/bin/env bash
# Run the current Tiny Tapeout top in Linux/WSL. Day 1 used the template adder.
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir"
venv_dir="${ASIC_VENV:-$HOME/.venvs/multiprotocol-emulator}"
if [[ ! -x "$venv_dir/bin/python" ]]; then
    printf 'Missing environment. Run: python3 -m venv "$HOME/.venvs/multiprotocol-emulator"\n' >&2
    exit 1
fi
export PATH="$venv_dir/bin:$PATH"
mkdir -p reports/local
{
    printf 'Source revision: '
    git rev-parse HEAD
    git status --short
    python --version
    python -m pip freeze
    iverilog -V 2>&1
    verilator --version
    yosys -V
} > reports/local/environment.txt

# Match the one-line-per-source manifest used by the Tiny Tapeout template.
top=$(awk '/^  top_module:/ {gsub(/"/,"",$2); print $2}' info.yaml)
mapfile -t sources < <(awk '/^  source_files:/ {src=1; next}
    src && /^    - / {gsub(/"/,"",$2); print "src/" $2; next} src {exit}' info.yaml)
[[ "$top" =~ ^tt_um_[a-zA-Z0-9_]+$ && ${#sources[@]} -gt 0 ]] || {
    echo "Missing or invalid project manifest" >&2
    exit 1
}
for file in "${sources[@]}"; do
    [[ "$file" =~ ^src/[a-zA-Z0-9_]+\.v$ && -f "$file" ]] || {
        echo "Missing or invalid RTL path $file" >&2
        exit 1
    }
done

(
    cd test
    make clean
    make
    python -m cocotb_tools.check_results results.xml
) 2>&1 | tee reports/local/rtl-test.log
cp test/results.xml reports/local/results.xml

verilator --lint-only --top-module "$top" "${sources[@]}" \
    2>&1 | tee reports/local/lint.log
yosys -p "read_verilog ${sources[*]}; hierarchy -check -top $top; proc; flatten; opt; check -assert; select -assert-count 2 t:RM_IHPSG13_1P_512x32_c2_bm_bist; stat" \
    2>&1 | tee reports/local/structural-check.log
printf '\nWrapper RTL, lint and two-SRAM structural checks passed. Run the physical workflow separately.\n'
