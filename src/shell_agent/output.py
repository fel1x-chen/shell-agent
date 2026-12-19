"""Decode captured command output for display and stepwise planning."""

from codecs import BOM_UTF8, BOM_UTF16_BE, BOM_UTF16_LE, BOM_UTF32_BE, BOM_UTF32_LE


def format_stream(name: str, data: bytes, *, translate=str) -> str:
    if not data:
        return ""
    title = "Standard output" if name == "stdout" else "Standard error"
    text = decode_output(data)
    return f"{translate(title)} ({name})\n{text}" + ("" if text.endswith("\n") else "\n")


def decode_output(data: bytes) -> str:
    if data.startswith(BOM_UTF8):
        return data.decode("utf-8-sig", errors="replace")
    if data.startswith((BOM_UTF32_LE, BOM_UTF32_BE)):
        return data.decode("utf-32", errors="replace")
    if data.startswith((BOM_UTF16_LE, BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")

    # Some native programs write BOM-less UTF-16 to redirected streams.
    sample = data[:4096]
    if b"\x00" in sample:
        even_zeros = sample[::2].count(0)
        odd_zeros = sample[1::2].count(0)
        if odd_zeros >= max(2, 3 * even_zeros) and (
            odd_zeros * 10 >= len(sample) or b"\r\x00\n\x00" in sample
        ):
            return data.decode("utf-16-le", errors="replace")
        if even_zeros >= max(2, 3 * odd_zeros) and (
            even_zeros * 10 >= len(sample) or b"\x00\r\x00\n" in sample
        ):
            return data.decode("utf-16-be", errors="replace")
    return data.decode("utf-8", errors="replace")
