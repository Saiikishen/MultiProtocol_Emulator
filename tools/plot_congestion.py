"""Map OpenROAD FastRoute markers on the emulator's 8x4 CMOS5L floorplan.

Use the final -congestion_report_file and the raw openroad-globalrouting.log
from the same run. FastRoute writes markers from its *2D* graph. Never infer
individual layers from those markers or add their excess to the GRT-0096
per-layer totals. See OpenROAD openroad/grt/src/fastroute/src/utility.cpp
(FastRouteCore::saveCongestion) and openroad/grt/test/congestion7.rptok.
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re


DIE = (1724.16, 710.64)
BIN = 100  # micrometers, origin at the bottom left
MACRO = 'RM_IHPSG13_1P_512x32_c2_bm_bist'
CONFIG = Path(__file__).resolve().parents[1] / 'src/config.json'
NUMBER = r'(-?\d+(?:\.\d+)?)'
POINT = rf'\(\s*{NUMBER}\s*,\s*{NUMBER}\s*\)'
RECORD = re.compile(
    r'violation type:\s*(Horizontal|Vertical) congestion\s+'
    r'srcs:[ \t]*([^\n]*)\s+'
    r'(?:comment|congestion information):\s*capacity:\s*(\d+)\s+'
    r'usage:\s*(\d+)\s+(?:congestion|overflow):\s*(\d+)\s+'
    rf'bbox\s*=\s*{POINT}\s*-\s*{POINT}\s+on Layer\s+(?:-|Metal[234])'
)
ROW = re.compile(r'^(Metal[1-4]|Total)\s+\d+\s+\d+\s+[\d.]+%\s+\d+\s*/\s*\d+\s*/\s*(\d+)\s*$', re.M)


@dataclass(frozen=True)
class Marker:
    direction: str
    x: float
    y: float
    overflow: int
    nets: tuple[str, ...]


def parse_markers(text):
    """Support both recent 'comment' and older 'congestion information' reports."""
    result = []
    for block in re.split(r'(?=^violation type:)', text.strip(), flags=re.M):
        if not block.strip():
            continue
        m = RECORD.fullmatch(block.strip())
        if not m:
            raise ValueError(f'Unexpected congestion marker {len(result) + 1}: {block[:70]!r}')
        capacity, usage, excess = map(int, m.group(3, 4, 5))
        if excess <= 0 or usage - capacity != excess:
            raise ValueError('Expected positive usage minus capacity to equal overflow')
        x0, y0, x1, y1 = map(float, m.group(6, 7, 8, 9))
        x, y = round((x0 + x1) / 2, 5), round((y0 + y1) / 2, 5)
        if not (x0 < x1 and y0 < y1 and 0 <= x < DIE[0] and 0 <= y < DIE[1]):
            raise ValueError('Invalid bounding box or marker outside the 8x4 die')
        nets = tuple(sorted(set(re.findall(r'net:(\S+)', m[2]))))
        result.append(Marker(m[1], x, y, excess, nets))
    return result


def layer_totals(log):
    """Take the final GRT-0096 table, rejecting missing or partial results."""
    _, header, table = log.rpartition('Final congestion report:')
    rows = ROW.findall(table)
    totals = {name: int(n) for name, n in rows}
    required = {'Metal2', 'Metal3', 'Metal4', 'Total'}
    if (not header or not required.issubset(totals) or len(rows) != len(totals)
            or sum(n for k, n in totals.items() if k != 'Total') != totals['Total']):
        raise ValueError('Missing, ambiguous or inconsistent global routing table')
    return totals


def sram_boxes(config):
    instances = config['MACROS'][MACRO]['instances']
    if len(instances) != 2:
        raise ValueError('The map requires two 512x32 banks')
    boxes = {}
    for bank in ('bank0', 'bank1'):
        inst = instances[f'system_i.engines.memory.{bank}.sram']
        x, y = inst['location']
        x1, y1 = round(x + 416.64, 3), round(y + 191.34, 3)
        if (inst['orientation'] not in ('N', 'S', 'FS', 'FN') or
                not (0 <= x < x1 <= DIE[0] and 0 <= y < y1 <= DIE[1])):
            raise ValueError(f'Unsupported orientation or coordinates for {bank}')
        boxes[bank] = [x, y, x1, y1]
    return boxes


def summarize(markers, boxes, totals):
    bins = defaultdict(list)
    by_x = Counter()
    for m in markers:
        x0, y0 = int(m.x // BIN) * BIN, int(m.y // BIN) * BIN
        bins[x0, y0].append(m)
        by_x[x0] += m.overflow
    regions = []
    for (x, y), group in sorted(bins.items()):
        sources = Counter(net for m in group for net in m.nets)
        regions.append({
            'bounds_um': [x, y, min(x + BIN, DIE[0]), min(y + BIN, DIE[1])],
            'markers': len(group),
            'overflow': sum(m.overflow for m in group),
            'peak_marker_overflow': max(m.overflow for m in group),
            'top_source_net_marker_counts': dict(sorted(sources.items(), key=lambda p: (-p[1], p[0]))[:5]),
        })
    regions.sort(key=lambda r: -r['overflow'])
    return {
        'die_um': DIE, 'configured_sram_boxes_um': boxes, 'bin_um': BIN,
        'method': 'Each 2D marker contributes usage minus capacity to the bin containing its center. '
                  'Bounds are [left, bottom, right, top] from the lower-left die corner. '
                  'Source counts show associations only. Layer totals come from a separate routing table.',
        'marker_count': len(markers),
        'marker_overflow': sum(m.overflow for m in markers),
        'marker_overflow_by_direction': {
            d: sum(m.overflow for m in markers if m.direction == d)
            for d in ('Horizontal', 'Vertical')
        },
        'marker_overflow_by_x_strip': [
            {'x_um': [x, min(x + BIN, DIE[0])], 'overflow': n}
            for x, n in sorted(by_x.items(), key=lambda p: (-p[1], p[0]))
        ],
        'final_layer_overflow': totals, 'regions': regions,
    }


def render(markers, summary):
    """Bin shading shows excess. Dashes locate actual 2D marker centers."""
    scale = 1040 / DIE[0]
    def x(u):
        return round(62 + u * scale, 2)

    def y(v):
        return round(96 + (DIE[1] - v) * scale, 2)

    def rect(bounds, fill, edge='none'):
        a, b, c, d = bounds
        return (f'<rect x="{x(a)}" y="{y(d)}" width="{(c-a)*scale:.2f}" '
                f'height="{(d-b)*scale:.2f}" fill="{fill}" stroke="{edge}"/>')

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 674" role="img">',
           '<title>Global routing congestion on the 8×4 CMOS5L die</title>',
           '<rect width="1160" height="674" fill="#ffffff"/>',
           '<g font-family="Arial, sans-serif" font-size="15" fill="#142f44">',
           '<text x="62" y="41" font-size="28" font-weight="bold">Global routing congestion</text>',
           '<text x="62" y="70">8 × 4 CMOS5L   /   1724.16 × 710.64 µm   /   coordinates in µm</text>',
           rect([0, 0, *DIE], '#f4f7fa', '#8ba0b3')]
    for a in range(0, int(DIE[0]), BIN):
        svg.append(f'<path d="M{x(a)} 96 V{y(0)}" stroke="#d6dfe5"/>')
        if a % 200 == 0:
            svg.append(f'<text x="{x(a)}" y="548" text-anchor="middle">{a}</text>')
    for b in range(0, int(DIE[1]), BIN):
        svg.append(f'<path d="M62 {y(b)} H1102" stroke="#d6dfe5"/>')
        svg.append(f'<text x="52" y="{y(b)+5}" text-anchor="end">{b}</text>')
    for bank, bounds in summary['configured_sram_boxes_um'].items():
        svg.append(rect(bounds, '#d3dfe9', '#6c889e'))
        svg.append(f'<text x="{x(bounds[0])+12}" y="{y(bounds[3])+23}">SRAM {bank[-1]}</text>')

    regions = summary['regions']
    peak = regions[0]['overflow'] if regions else 0
    if regions:
        strip = summary['marker_overflow_by_x_strip'][0]
        a, b = strip['x_um']
        svg.append(f'<text x="1102" y="41" text-anchor="end" font-weight="bold">'
                   f'{strip["overflow"]:,} of {summary["marker_overflow"]:,} excess units '
                   f'at x = {a}–{b} µm</text>')
        a, b, c, d = regions[0]['bounds_um']
        svg.append(f'<text x="1102" y="70" text-anchor="end">Peak bin   /   '
                   f'{peak:,} at x = {a}–{c}, y = {b}–{d} µm</text>')
    for region in regions:
        value = region['overflow']
        svg.append(f'<g opacity="{0.18+0.7*value/peak:.3f}"><title>Excess {value}</title>')
        svg.append(rect(region['bounds_um'], '#ffb83e') + '</g>')
    for i, (direction, count) in enumerate(summary['marker_overflow_by_direction'].items()):
        color, delta = ('#104870', 'h6') if i == 0 else ('#ae195d', 'v6')
        symbols = ''.join(f'M{x(m.x)-3*(1-i):g} {y(m.y)-3*i:g}{delta}'
                          for m in markers if m.direction == direction)
        if symbols:
            svg.append(f'<path stroke="{color}" stroke-width="2" d="{symbols}"/>')
        svg.append(f'<text x="{62+i*228}" y="585" fill="{color}" font-weight="bold">'
                   f'{direction} excess   {count:,}</text>')
    svg += ['<rect x="540" y="572" width="18" height="14" fill="#ffb83e"/>',
            '<text x="569" y="585">Darker bins show greater 2D excess per 100 × 100 µm.</text>',
            '<path d="M62 607 H1102" stroke="#d6dfe5"/>']
    layers = summary['final_layer_overflow']
    footer = 'Layer report unavailable'
    if layers:
        footer = 'Final layer overflow' + ''.join(
            f'     /     {k}   {layers[k]:,}' for k in ('Metal2', 'Metal3', 'Metal4', 'Total'))
    svg.append(f'<text x="62" y="642" font-weight="bold">{footer}</text></g></svg>')
    return '\n'.join(svg) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--log', type=Path, help='Raw OpenROAD global routing log from the same trial')
    parser.add_argument('--svg', type=Path, required=True)
    parser.add_argument('--json', type=Path, required=True)
    args = parser.parse_args()
    inputs = {'report': args.report, 'config': args.config}
    markers = parse_markers(args.report.read_text(encoding='utf-8-sig'))
    totals = None
    if args.log:
        inputs['log'] = args.log
        totals = layer_totals(args.log.read_text(encoding='utf-8-sig'))
    if not markers and (not totals or totals['Total']):
        parser.error('Empty marker file without a matching zero-overflow log')
    summary = summarize(markers, sram_boxes(json.loads(args.config.read_bytes())), totals)
    summary['sha256'] = {k: sha256(p.read_bytes()).hexdigest() for k, p in inputs.items()}
    args.json.write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8', newline='\n')
    args.svg.write_text(render(markers, summary), encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
