#!/usr/bin/env python3
"""bin2img — build a QSPI-flash boot image from an application .bin (SoC Arc S-3).

The image the QSPI flash model serves has a small header the bootloader (boot.S)
reads, followed by the application payload:

    word[0] = MAGIC  (0x54574231 = "TWB1")
    word[1] = ENTRY  (PSRAM address to jump to)
    word[2] = LOAD   (PSRAM address to copy the payload into)
    word[3] = LENGTH (payload byte count, multiple of 4)
    word[4..] = payload (the application image, copied verbatim into PSRAM)

WORD ENDIANNESS NOTE. The QSPI flash model (test/qspi_models.py) assembles a
32-bit read word *big-endian* from image bytes: read(addr) = image[addr]<<24 |
... | image[addr+3]. So to make a 32-bit `lw` from flash return a target word
value V, we must lay V down big-endian (V>>24, V>>16, V>>8, V).

For the payload, the value the core must ultimately execute/read from PSRAM is the
native little-endian word LE(app.bin[i:i+4]); the bootloader copies the flash-read
word straight into PSRAM and the PSRAM model round-trips it unchanged, so we set
each payload target word to LE(app.bin) and lay it down big-endian here. The net
effect: app.bin byte order is preserved through flash -> PSRAM -> core fetch.

    python3 bin2img.py app.bin image.bin <entry_hex> <load_hex>
e.g. python3 bin2img.py hello.bin hello_flash.bin 0x03000000 0x03000000
"""
import sys

MAGIC = 0x54574231  # "TWB1"


def be_word(v):
    """Lay a 32-bit value down big-endian so the flash model's BE read returns v."""
    v &= 0xFFFFFFFF
    return bytes([(v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF])


def main():
    if len(sys.argv) != 5:
        sys.exit("usage: bin2img.py <app.bin> <image.bin> <entry_hex> <load_hex>")
    app = open(sys.argv[1], "rb").read()
    out = sys.argv[2]
    entry = int(sys.argv[3], 0)
    load = int(sys.argv[4], 0)

    if len(app) % 4:
        app += b"\x00" * (4 - len(app) % 4)
    length = len(app)

    img = bytearray()
    img += be_word(MAGIC)
    img += be_word(entry)
    img += be_word(load)
    img += be_word(length)
    # payload: each native little-endian app word, laid down big-endian so the
    # flash read reconstructs the native word and PSRAM round-trips it unchanged.
    for i in range(0, length, 4):
        word = int.from_bytes(app[i:i + 4], "little")
        img += be_word(word)

    with open(out, "wb") as f:
        f.write(img)
    print(f"built {out}: header 16 B + payload {length} B "
          f"(entry=0x{entry:08x} load=0x{load:08x})")


if __name__ == "__main__":
    main()
