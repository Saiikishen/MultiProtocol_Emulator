"""Input for the GPIO-free workload shared by the model and RTL demos."""

PEER_BYTES = bytes.fromhex('00 ff a5 81 3c 7e 10 55')
EXPECTED_COUNT = sum(byte.bit_count() for byte in PEER_BYTES)
