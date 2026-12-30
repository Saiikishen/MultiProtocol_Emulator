"""Verify reproducible regression seeds and firmware images before a run."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator import i2c, spi, uart
from emulator.assembler import assemble

COCOTB_SEED = 230023
REPORT = ROOT / "reports/day23_manifest.json"


def seeds(root):
    """Read the actual Python RNG initializers and SRAM bench xorshift seed."""
    python = {}
    for folder in ("tools", "tests", "test", "emulator"):
        for path in sorted((root / folder).glob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "random" not in source:
                continue
            tree = ast.parse(source)
            constants = {node.targets[0].id: node.value for node in tree.body
                         if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
            calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                     and ast.unparse(node.func) in ("random.Random", "random.seed")]
            for call in sorted(calls, key=lambda node: node.lineno):
                value = call.args[0] if len(call.args) == 1 else None
                if isinstance(value, ast.Name):
                    value = constants.get(value.id)
                if not isinstance(value, ast.Constant) or type(value.value) is not int:
                    raise ValueError(f"Expected an integer seed in {path}:{call.lineno}")
                python.setdefault(path.relative_to(root).as_posix(), []).append(value.value)
    bench = "test/memory/tb_memory.v"
    matches = re.findall(r"^\s*reg\s+\[31:0\]\s+rng\s*=\s*32'h([0-9a-fA-F]+);",
                         (root / bench).read_text(encoding="utf-8"), re.M)
    if len(matches) != 1:
        raise ValueError("Expected one SRAM bench xorshift32 initializer")
    return {"COCOTB_RANDOM_SEED": COCOTB_SEED, "python_in_source_order": python,
            "xorshift32": {bench: int(matches[0], 16)}}


def image(source):
    words = assemble(source)
    binary = b"".join(word.to_bytes(4, "little") for word in words)
    return {"words": len(words), "bytes": len(binary), "sha256": sha256(binary).hexdigest()}


def manifest(root=ROOT):
    root = Path(root).resolve()
    examples = sorted((root / "firmware").rglob("*.asm"))
    inputs = sorted((root / "firmware").rglob("*.asm.in"))
    inputs += [root / f"emulator/{name}.py" for name in ("assembler", "isa", "uart", "spi", "i2c")]
    # The imported generators read templates relative to their own checkout.
    for path in inputs:
        if root != ROOT and path.read_bytes() != (ROOT / path.relative_to(root)).read_bytes():
            raise ValueError("Run the manifest tool inside the checkout containing the generators")
    profiles = {
        "uart_tx": (uart.tx_source, dict(framing="8E1", baud=115200)),
        "uart_rx": (uart.rx_source, dict(framing="8E1", baud=115200)),
        "i2c": (i2c.controller_source, dict(timeout=256)),
    }
    for mode in range(4):
        profiles[f"spi_mode{mode}"] = (spi.controller_source,
                                       dict(mode=mode, half_ticks=50, setup_ticks=63, hold_ticks=57))
    return {
        "scope": "Simulation seeds and candidate firmware. Images are little-endian 32-bit program words.",
        "seeds": seeds(root),
        "source_files_sha256": {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
                                for p in sorted(examples + inputs)},
        "examples": {p.relative_to(root).as_posix(): image(p.read_text(encoding="utf-8"))
                     for p in examples},
        "generated": {name: {"parameters": params, **image(generator(**params))}
                      for name, (generator, params) in profiles.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--output", type=Path, help="Write the candidate JSON after reviewing changes")
    mode.add_argument("--check", type=Path, nargs="?", const=REPORT,
                      help="Compare with a saved manifest (default reports/day23_manifest.json)")
    args = parser.parse_args()
    result = manifest()
    if args.check:
        saved = json.loads(args.check.read_text(encoding="utf-8"))
        if saved != result:
            changed = sorted(key for key in saved.keys() | result.keys() if saved.get(key) != result.get(key))
            parser.error("Regression manifest changed in " + ", ".join(changed))
        print(f"Verified seeds and {len(result['examples']) + len(result['generated'])} firmware images")
    else:
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(text)


if __name__ == "__main__":
    main()
