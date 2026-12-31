"""Assemble the supported examples and measure per-core instruction headroom."""
from itertools import product
from pathlib import Path

from emulator import i2c, spi, uart, wait_benchmark
from emulator.assembler import AssemblyError, assemble


FIRMWARE = Path(__file__).resolve().parents[1] / "firmware"
WORDS_PER_CORE = 256


def program_capacity():
    """Group equal-sized images only after assembling every listed profile."""
    sizes = {}
    profiles = 0

    def measure(name, source):
        nonlocal profiles
        try:
            used = len(assemble(source, capacity=WORDS_PER_CORE))
        except AssemblyError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        profiles += 1
        if sizes.setdefault(name, used) != used:
            raise ValueError(f"{name}: timing parameters changed the image size")
        return {"used_words": used, "spare_words": WORDS_PER_CORE - used}

    examples = {path.name: measure(path.name, path.read_text(encoding="utf-8"))
                for path in sorted(FIRMWARE.rglob("*.asm"))}
    formats = {}
    for framing, baud in product(uart.FORMATS, uart.BAUDS):
        formats[framing] = {
            "tx": measure(f"uart_{framing}_tx", uart.tx_source(framing, baud)),
            "rx": measure(f"uart_{framing}_rx", uart.rx_source(framing, baud)),
        }

    # SPI intervals are independent. Check all eight combinations of endpoint
    # values plus the default profile and the asymmetric demonstration.
    limits = ((40, 65535), (6, 65535), (20, 65535))
    interior = ((50, 50, 50), (50, 63, 57))
    modes = {}
    for mode in range(4):
        for ticks in (*product(*limits), *interior):
            modes[str(mode)] = measure(f"spi_mode{mode}", spi.controller_source(mode, *ticks))

    timeouts = [1, 256, 65535]
    for timeout in timeouts:
        controller = measure("i2c", i2c.controller_source(timeout))

    benchmark = {"peer": measure("benchmark_peer", wait_benchmark.PEER)}
    for method in wait_benchmark.PERIOD:
        benchmark[method] = measure(method, wait_benchmark.source(method))
        benchmark[method + "_batch"] = measure(method + "_batch", wait_benchmark.source(method, batch=True))

    largest = max(sizes, key=sizes.get)
    return {
        "words_per_core": WORDS_PER_CORE,
        "profiles_checked": profiles,
        "largest_image": {"name": largest, "used_words": sizes[largest],
                          "spare_words": WORDS_PER_CORE - sizes[largest]},
        "examples": examples,
        "uart": {"all_bauds": list(uart.BAUDS), "formats": formats},
        "spi": {"tick_order": ["half", "setup", "hold"],
                "endpoint_product": [list(pair) for pair in limits],
                "additional_samples": [list(point) for point in interior], "modes": modes},
        "i2c": {"sampled_timeout_ticks": timeouts, **controller},
        "wait_benchmark": benchmark,
    }
