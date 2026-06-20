#!/usr/bin/env python3
"""bin2hex — convert a flat .bin to a $readmemh image (one 32-bit word per line,
little-endian, lowercase hex, no addresses). Pads the final partial word with 0.

    python3 bin2hex.py firmware.bin firmware.hex
"""
import sys

def main():
    if len(sys.argv) != 3:
        sys.exit("usage: bin2hex.py <in.bin> <out.hex>")
    data = open(sys.argv[1], "rb").read()
    if len(data) % 4:
        data += b"\x00" * (4 - len(data) % 4)
    with open(sys.argv[2], "w") as f:
        for i in range(0, len(data), 4):
            word = int.from_bytes(data[i:i + 4], "little")
            f.write(f"{word:08x}\n")

if __name__ == "__main__":
    main()
