"""Check a Day 22 wrapper log against the firmware, host codec and cycle model."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint, Request, Response, Status, encode_request, encode_response
from emulator.model import Machine
from emulator.recovery import (
    COLLISION, CONFIG, INSPECT, LAST, RELEASE, RETRY_DELAY, TRIGGER, WORDS, expected_pins,
    original, peer, replacement, violation,
)
from tools.pin_capture import pin_capture


def read_capture(log, *, gates=False):
    capture = pin_capture(log, "RECOVERY", "fault_recovery.fault_recovery_pins", gates=gates)
    if (not isinstance(capture, dict) or type(capture.get("first")) is not int
            or not 0 < capture["first"] < 2**32 or type(capture.get("short_end")) is not int
            or not isinstance(capture.get("pin_sha256"), str) or len(capture["pin_sha256"]) != 64):
        raise ValueError("Missing or malformed timing or trace digest")
    first = capture["first"]
    # Request 13 follows two configurations, two four-packet uploads,
    # CONFIG_MONITOR, ARM_MONITOR and START_BOTH.
    prefix = b"\0" + encode_response(Response(13, Status.OK, original(first)))
    expected = dict(first=first, short_end=capture["short_end"], prefix=prefix.hex(),
                    retry=prefix.ljust(40, b"\0").hex(), replacement=replacement(first).hex(),
                    peer=peer(first).hex(), monitor=violation(first).hex(), received=WORDS.hex(),
                    host_commands=29, pin_sha256=capture["pin_sha256"])
    # Minimum wire time for a request and incomplete reply. READY is bounded
    # by the pin driver's 512-tick timeout.
    earliest = INSPECT + (11 + 22) * 128 + 32
    if capture != expected or not earliest <= capture["short_end"] <= earliest + 512 < TRIGGER:
        raise ValueError("Unexpected timing, packet, data or saved record")
    return capture


def setup():
    machine = Machine()
    host = HostClient(HostEndpoint(machine))
    for core, name in enumerate(("fault_recovery", "fault_peer")):
        host.transact(Command.CONFIG_PINS, core, payload=bytes([1 << core, 0]))
        source = (ROOT / "firmware/examples" / (name + ".asm")).read_text(encoding="utf-8")
        host.load_program(core, assemble(source))
    host.transact(Command.CONFIG_MONITOR, payload=CONFIG)
    host.transact(Command.ARM_MONITOR, payload=b"\x01")
    host.transact(Command.START_BOTH, payload=bytes(4))
    return machine, host


def replay(capture):
    first = capture["first"]
    machine, host = setup()
    machine.cycle = first - 1  # FETCH precedes the simultaneous PIN instructions.
    pins = bytearray()
    for tick in range(-1, COLLISION + RETRY_DELAY + 1):
        # The second rising edge occurs after both HALTs. It must not replace
        # the MISSING record from the simultaneous send and receive.
        high = RELEASE <= tick < LAST + 4 or tick >= LAST + 12
        frame = machine.tick(0x90 if high else 0x10)
        if 0 <= tick <= LAST:
            if (frame.output, frame.oe) != expected_pins(tick):
                raise AssertionError(f"Wrong GPIO at relative tick {tick}")
            pins.extend((frame.output, frame.oe))
        if tick == INSPECT:
            # The model exchanges logical packets between ticks. Only the pin
            # tests measure wire timing. No firmware state changes during this read.
            request = Request(host.sequence, Command.READ_SNAPSHOT_EXT, 0)
            host.endpoint.exchange(encode_request(request))
            host.sequence += 1
        elif tick == capture["short_end"]:
            prefix = host.endpoint.exchange(bytes(22))
            if not host.endpoint.ready or prefix.hex() != capture["prefix"]:
                raise AssertionError("Lost the incomplete response or read the wrong first failure")
        elif tick == RELEASE + 4:
            if machine.cores[0].snapshot is not None or not machine.cores[1].snapshot:
                raise AssertionError("Firmware ACK did not isolate the two snapshots")
        elif tick == COLLISION - 1 and machine.mailboxes != [[0x1234, 0x1235], []]:
            raise AssertionError("Expected two words before the collision")
        elif tick == COLLISION and machine.mailboxes != [[0x1235], []]:
            raise AssertionError("The simultaneous pop must succeed and the third send must fail")

    retry = host.endpoint.exchange(bytes(40))
    if host.endpoint.ready or retry.hex() != capture["retry"]:
        raise AssertionError("Model did not replay the frozen response")
    if sha256(pins).hexdigest() != capture["pin_sha256"]:
        raise AssertionError("Model and pin waveforms differ")

    def snapshot(core):
        return host.transact(Command.READ_SNAPSHOT_EXT, core).payload

    def monitor():
        return host.transact(Command.READ_MONITOR).payload

    live = (snapshot(0), snapshot(1), monitor())
    if live != (replacement(first), peer(first), violation(first)):
        raise AssertionError("Unexpected live records after recovery")
    if (machine.mailbox_counts != (0, 0) or any(c.running for c in machine.cores)
            or host.transact(Command.READ_DATA, 1, count=2).payload != WORDS):
        raise AssertionError("Unfinished transfer or incorrect receiver data")
    host.transact(Command.ACK_SNAPSHOT, 0)
    if (snapshot(0), snapshot(1), monitor()) != (bytes(14), live[1], live[2]):
        raise AssertionError("Core ACK did not isolate the other records")
    host.transact(Command.ACK_MONITOR)
    if monitor() != bytes(23) + b"\x03" or snapshot(1) != live[1]:
        raise AssertionError("Monitor ACK changed the peer or disarmed the monitor")
    host.transact(Command.ACK_SNAPSHOT, 1)
    if snapshot(1) != bytes(14):
        raise AssertionError("Peer ACK did not clear the final record")

    return {
        "scope": "RTL wrapper pins and cycle replay. Host model exchanges occur between ticks.",
        "clock_ns": 50, "capture": capture,
        "relative_ticks_from_first_gpio": {
            "empty_inbox": 2, "peer_timeout": 4, "read_request": INSPECT, "raise_gpio7": TRIGGER,
            "wait_resolved": RELEASE, "firmware_ack": RELEASE + 4, "full_pop_missing": COLLISION,
            "both_halted": LAST, "retry": COLLISION + RETRY_DELAY,
        },
        "retry_delay_from_collision_ticks": RETRY_DELAY,
        "saved_counts": [2, 0], "counts_after_pop": [1, 0], "final_counts": [0, 0],
        "pin_samples": len(pins) // 2, "hash_order": "Interleaved GPIO output and enable from first through both HALTs",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl-log", required=True, type=Path)
    parser.add_argument("--gate-log", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/day22/recovery.json")
    args = parser.parse_args()
    capture = read_capture(args.rtl_log.read_text(encoding="utf-8"))
    if args.gate_log:
        if read_capture(args.gate_log.read_text(encoding="utf-8"), gates=True) != capture:
            raise ValueError("RTL and gate captures differ")
        print("RTL and routed gate captures agree")
    report = replay(capture)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Matched {report['pin_samples']} GPIO samples, frozen reply and three live records")


if __name__ == "__main__":
    main()
