"""Check an image or operate the dedicated SPI host port on Linux."""
import argparse
import asyncio
import json
from pathlib import Path
import re
from struct import pack, unpack_from
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import CAUSE_CODES, Command, crc16
from tools.linux_gpio import LinuxGPIO
from tools.spi_host import Program, SpiHost, check_range, validate_programs


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate configuration field {key}")
        result[key] = value
    return result


def hex_words(path, digits):
    lines = path.read_text(encoding="ascii").splitlines()
    if not all(re.fullmatch(rf"[0-9a-fA-F]{{{digits}}}", line) for line in lines):
        raise ValueError(f"Expected {digits} hex digits per line in {path}")
    return [int(line, 16) for line in lines]


def read_config(path):
    """Load and validate both programs before requesting any hardware lines."""
    config = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(config, dict) or config.keys() - {"0", "1"}:
        raise ValueError('Expected a JSON object keyed by "0" or "1"')
    programs = {}
    for core, item in config.items():
        if not isinstance(item, dict) or item.keys() - {"program", "data", "owner", "open_drain", "entry"}:
            raise ValueError(f"Unknown or invalid settings for core {core}")
        if not isinstance(item.get("program"), str):
            raise ValueError(f"Core {core} requires a program filename")
        source = path.parent / item["program"]
        if source.suffix == ".asm":
            words = assemble(source.read_text(encoding="utf-8"))
        elif source.suffix == ".hex":
            words = hex_words(source, 8)
        else:
            raise ValueError("Program must be .asm or .hex")
        data = item.get("data", [])
        if isinstance(data, str):
            data = hex_words(path.parent / data, 4)
        elif not isinstance(data, list):
            raise ValueError("Data must be a list of integers or a hex filename")
        programs[int(core)] = Program(words, data, item.get("owner", 0),
                                      item.get("open_drain", 0), item.get("entry", 0))
    validate_programs(programs)
    return programs


def image_summary(programs):
    return {core: {"instructions": len(p.words), "input_words": len(p.data),
                   "crc16": f"{crc16(pack(f'<{len(p.words)}I', *p.words)):04x}",
                   "entry": p.entry, "owner": p.owner, "open_drain": p.open_drain}
            for core, p in programs.items()}


def describe(records):
    causes = {code: name for name, code in CAUSE_CODES.items()}
    cores = []
    for status, snapshot in zip(records["status"], records["snapshots"]):
        state = bytes.fromhex(status)
        fault = bytes.fromhex(snapshot)
        pc, length, timestamp = unpack_from("<III", state, 4)
        cores.append({
            "running": bool(state[0]), "valid": bool(state[1]), "pc": pc, "instructions": length,
            "tick": timestamp, "owner": state[16], "open_drain": state[17], "oe": state[19],
            "upload_active": bool(state[20]),
            "fault": {"cause": causes.get(fault[1], fault[1]), "pc": unpack_from("<I", fault, 4)[0],
                      "tick": unpack_from("<I", fault, 8)[0], "raw": snapshot} if fault[0] else None,
        })
    monitor = bytes.fromhex(records["monitor"])
    return {"cores": cores, "mailboxes": records["mailboxes"],
            "monitor": {"armed": bool(monitor[23] & 2), "raw": records["monitor"],
                        "violation": monitor[1] if monitor[0] else None}}


async def operate(host, args, programs):
    report = {}
    if args.action == "load":
        if args.reset is not None:
            await host.reset()
        report["previous"] = describe(await host.reload(programs))
        report["started"] = image_summary(programs)
    else:
        await host.check_device()
        if args.action == "stop":
            for core in (0, 1):
                await host.request(Command.STOP, core)
    if args.read:
        core, address, count = args.read
        for _ in range(args.polls):
            if not (await host.request(Command.STATUS, core))[0]:
                break
        else:
            raise TimeoutError(f"Core {core} still running. Inspect or stop before reading data")
        report["read"] = {"core": core, "address": address,
                          "words": await host.read_data(core, address, count)}
    report["current"] = describe(await host.diagnose())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("check", help="assemble and validate locally without GPIO")
    check.add_argument("config", type=Path)
    hardware = argparse.ArgumentParser(add_help=False)
    hardware.add_argument("--chip", required=True, help="Linux GPIO chip path")
    hardware.add_argument("--pins", type=int, nargs=5, required=True,
                          metavar=("CS", "SCK", "MOSI", "MISO", "READY"), help="GPIO line offsets")
    hardware.add_argument("--read", type=int, nargs=3, metavar=("CORE", "ADDRESS", "COUNT"))
    hardware.add_argument("--polls", type=int, default=32, help="STATUS checks before giving up on --read")
    load = actions.add_parser("load", parents=[hardware], help="stop both cores, replace session and start")
    load.add_argument("config", type=Path)
    load.add_argument("--reset", type=int, metavar="OFFSET", help="pulse dedicated reset first, losing all records")
    actions.add_parser("inspect", parents=[hardware], help="read status and diagnostics without clearing")
    actions.add_parser("stop", parents=[hardware], help="stop both cores and read diagnostics")
    args = parser.parse_args(argv)
    host = None
    try:
        programs = read_config(args.config) if args.action in ("load", "check") else {}
        if args.action == "check":
            print(json.dumps(image_summary(programs), indent=2))
            return 0
        check_range(args.polls, 1, 1_000_000, "polls")
        if args.read:
            core, address, count = args.read
            check_range(core, 0, 1, "core")
            check_range(address, 0, 255, "address")
            check_range(count, 1, 256 - address, "count")
            if programs and core not in programs:
                raise ValueError("Read only a core selected for loading")
        cs, sck, mosi, miso, ready = args.pins
        with LinuxGPIO(args.chip, cs=cs, sck=sck, mosi=mosi, miso=miso, ready=ready,
                       reset=getattr(args, "reset", None)) as gpio:
            host = SpiHost(gpio)
            result = asyncio.run(operate(host, args, programs))
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        if host is not None and host.last_diagnostics is not None:
            print(json.dumps({"previous": describe(host.last_diagnostics)}), file=sys.stderr)
        print(f"Host error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
