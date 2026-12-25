"""Move 16-bit payload words through the model's 32-byte host windows."""
from emulator.host import Command, MAX_PAYLOAD

WORDS = MAX_PAYLOAD // 2


def write_words(host, core, words):
    for address in range(0, len(words), WORDS):
        chunk = words[address:address + WORDS]
        host.transact(Command.WRITE_DATA, core, address, len(chunk),
                      b''.join(word.to_bytes(2, 'little') for word in chunk))


def read_words(host, core, address, count):
    words = []
    while count > 0:
        length = min(count, WORDS)
        raw = host.transact(Command.READ_DATA, core, address, length).payload
        if len(raw) != 2 * length:
            raise RuntimeError('short host data read')
        words.extend(int.from_bytes(raw[i:i + 2], 'little') for i in range(0, len(raw), 2))
        address += length
        count -= length
    return words
