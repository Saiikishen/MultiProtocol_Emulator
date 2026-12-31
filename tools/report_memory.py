"""Reproduce candidate memory capacity and source provenance, not physical sign-off."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PDK_REVISION = '89d42ee6d2fd9b50b86a1aada6fee6673c3e6008'
MACRO = 'RM_IHPSG13_1P_512x32_c2_bm_bist'
PDK_BASE = 'ihp-sg13g2/libs.ref/sg13g2_sram'

# Git blob IDs from the untruncated upstream tree at PDK_REVISION. These are
# inventory evidence; GDS/CDL/Liberty contents were not independently validated.
VIEW_BLOBS = {
    f'doc/{MACRO}.txt': '2ad0a30921f97fcfc5691875e7123e76d6ee60fa',
    f'lef/{MACRO}.lef': 'afaba433968f13da7f14b09d28f888f26bd6a6b6',
    f'gds/{MACRO}.gds': 'cd149cb236a9b850c6b8742fc5e035b170664c51',
    f'cdl/{MACRO}.cdl': '1b58ff2ff63a492afba40aea0f2907aed110c33e',
    f'lib/{MACRO}_fast_1p32V_m55C.lib': 'bc51a983f1cc15c5383465dc1daa30fb341a92af',
    f'lib/{MACRO}_slow_1p08V_125C.lib': '5bf9f229d15a450fb4585ef00f1b0794b980b1aa',
    f'lib/{MACRO}_typ_1p20V_25C.lib': 'e749ab275d4a91da377d2adf6921944ae0b57a89',
    f'verilog/{MACRO}.v': '7c92612d91d791a41d9561c95b057f16b6a6f7ec',
    'verilog/RM_IHPSG13_1P_core_behavioral_bm_bist.v': 'f6f009ecca80cb999fec6b76d2dbe54bf76a5957',
}


def positive_int(value, name):
    if type(value) is not int or value < 1:
        raise ValueError(f'{name} must be a positive integer')
    return value


def capacity_plan(program_words=256, data_words=256, cores=2,
                  macro_words=512, macro_width=32):
    """One physical word per logical word; no halfword packing or spilling."""
    for name, value in locals().copy().items():
        positive_int(value, name)
    required_words = program_words + data_words
    logical_bits = cores * (program_words * 32 + data_words * 16)
    width_ok = macro_width >= 32
    depth_ok = required_words <= macro_words
    return {
        'cores': cores,
        'program_words_per_core': program_words,
        'program_word_bits': 32,
        'data_words_per_core': data_words,
        'data_word_bits': 16,
        'logical_storage_bits': logical_bits,
        'logical_storage_bytes': logical_bits // 8,
        'physical_macros': cores,
        'physical_words_per_macro': macro_words,
        'physical_word_bits': macro_width,
        'physical_storage_bits': cores * macro_words * macro_width,
        'program_window_inclusive': [0, program_words - 1],
        'data_window_inclusive': [program_words, required_words - 1],
        'required_physical_words_per_core': required_words,
        'spare_physical_words_per_core': max(0, macro_words - required_words),
        'word_shortfall_per_core': max(0, required_words - macro_words),
        'width_shortfall_bits': max(0, 32 - macro_width),
        'unused_bits_in_allocated_words': (
            cores * (required_words * macro_width -
                     program_words * 32 - data_words * 16) if width_ok else None),
        'capacity_ok': width_ok and depth_ok,
        'physical_feasibility': 'not_validated',
    }


def example_capacity(example, program_words, data_words):
    """Check address span, not just occupied word count (sparse images matter)."""
    positive_int(program_words, 'program_words')
    positive_int(data_words, 'data_words')
    used = positive_int(example['program_words'], 'program_words_used')
    count = example['initialized_data_words']
    high = example['highest_initialized_data_address']
    if type(count) is not int or count < 0:
        raise ValueError('initialized_data_words must be a nonnegative integer')
    if count == 0:
        if high is not None:
            raise ValueError('empty data image must have no highest address')
        span = 0
    else:
        if type(high) is not int or high < 0 or high + 1 < count:
            raise ValueError('inconsistent initialized data address/count')
        span = high + 1
    return {
        'example': example['example'],
        'program_words': used,
        'program_bytes': used * 4,
        'program_capacity_words': program_words,
        'program_headroom_words': max(0, program_words - used),
        'program_shortfall_words': max(0, used - program_words),
        'program_occupancy_percent': round(100 * used / program_words, 4),
        'initialized_data_words': count,
        'highest_initialized_data_address': high,
        'data_address_span_words': span,
        'data_capacity_words': data_words,
        'data_span_shortfall_words': max(0, span - data_words),
        'fits_current_fixture': used <= program_words and span <= data_words,
        'full_protocol_capacity_proven': False,
    }


def report(root=ROOT, model_report=None):
    root = Path(root)
    examples_path = (Path(model_report).resolve() if model_report is not None
                     else root / 'reports/model_examples_v0.1.json')
    baseline_path = root / 'reports/baseline_results_8x4.json'
    examples = json.loads(examples_path.read_text(encoding='utf-8'))
    baseline = json.loads(baseline_path.read_text(encoding='utf-8'))
    # Fail closed if executable inputs moved since the example report was made.
    paths = [examples_path, baseline_path, root / 'tools/report_memory.py']
    for relative, expected in examples['source_files_sha256'].items():
        if relative.startswith(('emulator/', 'firmware/')) or relative in (
                'tools/report_model.py', 'tools/bit_count_fixture.py'):
            source = root / relative
            if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise ValueError(f'stale example report: regenerate tools/report_model.py ({relative})')
            paths.append(source)
    if baseline['pdk']['PDK_VERSION'] != PDK_REVISION:
        raise ValueError('baseline PDK changed; review pinned macro evidence before regenerating')
    x0, y0, x1, y1 = map(float, baseline['metrics']['design__die__bbox'].split())
    width, height = x1 - x0, y1 - y0
    if width <= 0 or height <= 0:
        raise ValueError('invalid baseline die bounding box')
    macro_width, macro_height = 416.64, 191.34
    outline_area = 2 * macro_width * macro_height
    return {
        'scope': 'Day 3 candidate capacity and source-view study; no SRAM RTL or physical validation',
        'sources_checked_on': '2026-11-28',
        'source_files_sha256': {
            (p.relative_to(root).as_posix() if p.is_relative_to(root) else p.as_posix()):
            hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(set(paths))
        },
        'candidate': capacity_plan(),
        'examples': [example_capacity(e, 256, 256) for e in examples['examples']],
        'macro_evidence': {
            'name': MACRO,
            'status': 'original_day3_candidate',
            'pdk_repository': 'https://github.com/IHP-GmbH/IHP-Open-PDK',
            'pdk_revision': PDK_REVISION,
            'cmos5l_library_symlink': '../../ihp-sg13g2/libs.ref/sg13g2_sram',
            'upstream_views': [
                {'path': f'{PDK_BASE}/{path}', 'git_blob_sha1': blob,
                 'url': f'https://github.com/IHP-GmbH/IHP-Open-PDK/blob/{PDK_REVISION}/{PDK_BASE}/{path}'}
                for path, blob in VIEW_BLOBS.items()
            ],
            'contents_inspected': ['datasheet', 'LEF', 'Verilog wrapper', 'shared behavioral model'],
            'inventory_only': ['GDS', 'CDL', 'Liberty'],
            'lef_origin_um': [0, 0],
            'lef_size_um': [macro_width, macro_height],
            'normal_ports': 1,
            'address_bits': 9,
            'data_bits': 32,
            'read_behavior': 'rising-edge request; registered output after that edge',
            'write_mask': 'one bit per data bit; 1 enables write',
            'a_dly_tie': 1,
            'bist_policy': 'disabled; not a concurrent second core/host port',
            'lef_power_pins': ['VDD!', 'VDDARRAY!', 'VSS!'],
            'lef_power_layer': 'Metal4',
            'liberty_corners': ['fast_1p32V_m55C', 'slow_1p08V_125C', 'typ_1p20V_25C'],
        },
        'outline_arithmetic_only': {
            'baseline_design': baseline['design'],
            'baseline_run_url': baseline['run_url'],
            'tile_boundary_um': [width, height],
            'two_macro_outline_area_um2': round(outline_area, 4),
            'fraction_of_die_percent': round(100 * outline_area / (width * height), 4),
            'excludes': ['halos', 'routing channels', 'power connection', 'cores', 'host loader',
                         'register files', 'clock tree', 'timing checker', 'fault logic', 'event storage'],
            'placement_or_timing_pass': False,
        },
        'limits': [
            'Logical 3 KiB uses two 2 KiB macros: 1 KiB physical padding is unused high data halfwords.',
            'The 512-word layout has no spare physical words. Program and data windows are independent.',
            'See reports/day24_capacity.json and reports/day24_capacity_rtl.json for complete protocol workloads.',
            'The bit counter reserves address 255 for its result even for short inputs.',
            'Separate program/data macros remain an alternative; no area ranking without exact chosen views.',
            'This sizing report does not evaluate routing, SRAM timing, reset, wrapper simulation or precheck.',
            'Fast SRAM characterization is at -55 C; any mapping to -40 C flow corner needs explicit review.',
            'The baseline used for outline arithmetic is the original adder design.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-report', type=Path,
                        help='Read this freshly generated model report instead of the tracked default')
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/memory_plan_v0.1.json')
    args = parser.parse_args()
    result = report(model_report=args.model_report)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"Candidate: {result['candidate']['logical_storage_bytes']} logical bytes, "
          'two 512x32 SRAM macros; physical feasibility unvalidated')
    print(f'Wrote {args.output}')


if __name__ == '__main__':
    main()
