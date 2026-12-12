from __future__ import annotations

import base64
import io
import os
import re
import subprocess
import sys
import tempfile
import zlib
from typing import List, Literal, Optional, Tuple


def _decode_pdf_literal_string(raw: bytes) -> str:
    """Decode a PDF literal string (...) handling escapes and octal codes."""
    out = bytearray()
    i = 0
    n = len(raw)
    escapes = {
        ord("n"): ord("\n"),
        ord("r"): ord("\r"),
        ord("t"): ord("\t"),
        ord("b"): ord("\b"),
        ord("f"): ord("\f"),
        ord("("): ord("("),
        ord(")"): ord(")"),
        ord("\\"): ord("\\"),
    }
    while i < n:
        ch = raw[i]
        if ch == ord("\\") and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
            elif nxt in (ord("\r"), ord("\n")):
                # Line continuation
                i += 2
                if nxt == ord("\r") and i < n and raw[i] == ord("\n"):
                    i += 1
            elif ord("0") <= nxt <= ord("7"):
                oct_digits = bytes([nxt])
                j = i + 2
                while j < n and j < i + 4 and ord("0") <= raw[j] <= ord("7"):
                    oct_digits += bytes([raw[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
            else:
                out.append(nxt)
                i += 2
        else:
            out.append(ch)
            i += 1
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return out.decode("latin-1", errors="replace")


def _extract_pdf_text_from_content_stream(stream_bytes: bytes) -> str:
    """Parse PDF BT...ET content streams and extract text with line breaks."""
    try:
        text_stream = stream_bytes.decode("latin-1", errors="replace")
    except Exception:
        return ""

    lines: List[str] = []
    current_line: List[str] = []

    def flush_line() -> None:
        nonlocal current_line
        joined = "".join(current_line).strip()
        if joined:
            lines.append(joined)
        current_line = []

    # Tokenize BT...ET blocks
    bt_blocks = re.findall(r"\bBT\b(.*?)\bET\b", text_stream, flags=re.DOTALL)
    if not bt_blocks:
        return ""

    # Regex matching PDF literal strings (...), hex strings <...>, arrays [...], or operators
    token_re = re.compile(
        r"\((?:\\.|[^\\()])*\)"
        r"|<[0-9A-Fa-f\s]+>"
        r"|\[(?:[^\[\]]|\((?:\\.|[^\\()])*\))*\]"
        r"|[-+]?\d*\.?\d+"
        r"|[A-Za-z'\*\"][A-Za-z0-9'\*\"]*"
    )

    last_y: Optional[float] = None
    num_stack: List[float] = []
    str_stack: List[str] = []

    for block in bt_blocks:
        for match in token_re.finditer(block):
            tok = match.group(0)
            if tok.startswith("(") and tok.endswith(")"):
                decoded = _decode_pdf_literal_string(tok[1:-1].encode("latin-1"))
                str_stack.append(decoded)
            elif tok.startswith("<") and tok.endswith(">"):
                hex_clean = re.sub(r"\s+", "", tok[1:-1])
                if len(hex_clean) % 2 == 1:
                    hex_clean += "0"
                try:
                    raw_b = bytes.fromhex(hex_clean)
                    if raw_b.startswith(b"\xfe\xff"):
                        str_stack.append(raw_b[2:].decode("utf-16-be", errors="replace"))
                    else:
                        str_stack.append(raw_b.decode("latin-1", errors="replace"))
                except ValueError:
                    pass
            elif tok.startswith("[") and tok.endswith("]"):
                parts: List[str] = []
                for sub in re.finditer(r"\((?:\\.|[^\\()])*\)|[-+]?\d*\.?\d+", tok[1:-1]):
                    st = sub.group(0)
                    if st.startswith("("):
                        parts.append(_decode_pdf_literal_string(st[1:-1].encode("latin-1")))
                    else:
                        try:
                            kern = float(st)
                            if kern < -120:
                                parts.append(" ")
                        except ValueError:
                            pass
                str_stack.append("".join(parts))
            elif re.fullmatch(r"[-+]?\d*\.?\d+", tok):
                try:
                    num_stack.append(float(tok))
                except ValueError:
                    pass
            else:
                op = tok
                if op in ("Tj", "TJ", "'", '"'):
                    if op in ("'", '"'):
                        flush_line()
                    if str_stack:
                        piece = str_stack.pop()
                        if current_line and not current_line[-1].endswith(" ") and not piece.startswith(" "):
                            current_line.append(" ")
                        current_line.append(piece)
                    str_stack.clear()
                    num_stack.clear()
                elif op in ("Td", "TD"):
                    if len(num_stack) >= 2:
                        dy = num_stack[-1]
                        if abs(dy) > 1.0:
                            flush_line()
                    num_stack.clear()
                elif op == "Tm":
                    if len(num_stack) >= 6:
                        y = num_stack[-1]
                        if last_y is not None and abs(y - last_y) > 2.0:
                            flush_line()
                        last_y = y
                    num_stack.clear()
                elif op == "T*":
                    flush_line()
                    num_stack.clear()
                elif op in ("Tf", "TL", "Tc", "Tw", "Tz", "Ts", "Tr"):
                    num_stack.clear()

        flush_line()
        last_y = None

    return "\n".join(lines)


def extract_text_from_pdf_bytes(data: bytes) -> str:
    """Extract text locally from a PDF using pypdf if available, else pure-Python parser."""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        joined = "\n\n".join(p.strip() for p in pages if p.strip())
        if joined:
            return joined
    except ImportError:
        pass
    except Exception:
        pass

    # Pure-Python fallback: scan stream ... endstream blocks
    extracted_chunks: List[str] = []
    pos = 0
    stream_marker = b"stream"
    endstream_marker = b"endstream"

    while True:
        start_idx = data.find(stream_marker, pos)
        if start_idx == -1:
            break
        after_marker = start_idx + len(stream_marker)
        if data[after_marker : after_marker + 2] == b"\r\n":
            body_start = after_marker + 2
        elif data[after_marker : after_marker + 1] in (b"\n", b"\r"):
            body_start = after_marker + 1
        else:
            pos = after_marker
            continue

        end_idx = data.find(endstream_marker, body_start)
        if end_idx == -1:
            break

        raw_stream = data[body_start:end_idx].rstrip(b"\r\n")
        pos = end_idx + len(endstream_marker)

        candidates = [raw_stream]
        try:
            candidates.insert(0, zlib.decompress(raw_stream))
        except Exception:
            pass

        for cand in candidates:
            if b"BT" in cand and b"ET" in cand:
                txt = _extract_pdf_text_from_content_stream(cand)
                if txt.strip():
                    extracted_chunks.append(txt.strip())
                    break

    return "\n\n".join(extracted_chunks).strip()


def _winrt_ocr_file(image_path: str) -> str:
    """Run Windows built-in WinRT OcrEngine on an image file with spatial row reconstruction."""
    escaped = image_path.replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

function Await-WinRT($WinRtTask, $ResultType) {{
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}

$fs = [System.IO.File]::OpenRead('{escaped}')
try {{
    $ras = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
    $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ras)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if (-not $engine) {{ throw 'Windows OCR engine unavailable' }}
    $ocrResult = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

    $words = @()
    foreach ($line in $ocrResult.Lines) {{
        foreach ($w in $line.Words) {{
            $r = $w.BoundingRect
            $words += [PSCustomObject]@{{
                Text = $w.Text
                X = [double]$r.X
                Y = [double]$r.Y
                YC = [double]($r.Y + ($r.Height / 2.0))
                W = [double]$r.Width
                H = [double]$r.Height
            }}
        }}
    }}

    if ($words.Count -eq 0) {{ exit 0 }}
    $sorted = $words | Sort-Object YC, X
    $rows = @()
    $currentRow = @()
    $currentYC = $null
    $rowMaxH = 18.0

    foreach ($w in $sorted) {{
        if ($null -eq $currentYC -or [Math]::Abs($w.YC - $currentYC) -le [Math]::Max(12.0, $rowMaxH * 0.65)) {{
            $currentRow += $w
            if ($null -eq $currentYC) {{
                $currentYC = $w.YC
                $rowMaxH = [Math]::Max(14.0, $w.H)
            }} else {{
                if ($w.H -gt $rowMaxH) {{ $rowMaxH = $w.H }}
            }}
        }} else {{
            $rows += ,($currentRow | Sort-Object X)
            $currentRow = @($w)
            $currentYC = $w.YC
            $rowMaxH = [Math]::Max(14.0, $w.H)
        }}
    }}
    if ($currentRow.Count -gt 0) {{
        $rows += ,($currentRow | Sort-Object X)
    }}

    foreach ($row in $rows) {{
        $maxH = 16.0
        foreach ($w in $row) {{ if ($w.H -gt $maxH) {{ $maxH = $w.H }} }}
        $sb = New-Object System.Text.StringBuilder
        $prevRight = $null
        foreach ($w in $row) {{
            if ($null -ne $prevRight) {{
                $gap = $w.X - $prevRight
                if ($gap -gt ($maxH * 1.5)) {{
                    [void]$sb.Append('    ')
                }} elseif (($w.Text -eq '.' -or $w.Text -eq ',') -and $gap -lt ($maxH * 0.35)) {{
                    # keep decimal dot attached
                }} elseif ($gap -gt 1.0) {{
                    [void]$sb.Append(' ')
                }}
            }}
            [void]$sb.Append($w.Text)
            $prevRight = $w.X + $w.W
        }}
        Write-Output $sb.ToString()
    }}
}} finally {{
    $fs.Dispose()
}}
"""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "WinRT OCR failed")
    return proc.stdout.strip()


def extract_text_from_image_bytes(data: bytes, filename: str = "invoice.png") -> str:
    """Extract text locally from PNG/JPG using pytesseract or Windows WinRT OCR."""
    # 1. Try pytesseract + Pillow if available
    try:
        from PIL import Image  # type: ignore
        import pytesseract  # type: ignore

        img = Image.open(io.BytesIO(data))
        text = pytesseract.image_to_string(img)
        if text and text.strip():
            return text.strip()
    except ImportError:
        pass
    except Exception:
        pass

    # 2. Try Windows WinRT OCR
    if sys.platform == "win32":
        ext = os.path.splitext(filename)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"):
            ext = ".png"
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                tmp.write(data)
                tmp_path = tmp.name
            ocr_text = _winrt_ocr_file(tmp_path)
            if ocr_text:
                return ocr_text
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    raise RuntimeError(
        "No local OCR engine succeeded for this image. "
        "Install pytesseract + Tesseract OCR or configure a multimodal LLM API key."
    )


def parse_uploaded_file(
    data: bytes, filename: str
) -> Tuple[str, Literal["pdf", "image", "text"], Optional[str]]:
    """Parse an uploaded PDF, image, or text invoice locally and return (raw_text, source_type, preview_data_url)."""
    ext = os.path.splitext(filename or "")[1].lower()

    if ext == ".pdf" or data.startswith(b"%PDF"):
        raw_text = extract_text_from_pdf_bytes(data)
        b64 = base64.b64encode(data).decode("ascii")
        preview = f"data:application/pdf;base64,{b64}"
        return raw_text, "pdf", preview

    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif") or (
        data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8\xff")
    ):
        mime = "image/png"
        if ext in (".jpg", ".jpeg") or data.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        elif ext == ".webp":
            mime = "image/webp"
        elif ext == ".bmp":
            mime = "image/bmp"
        raw_text = extract_text_from_image_bytes(data, filename=filename or "invoice.png")
        b64 = base64.b64encode(data).decode("ascii")
        preview = f"data:{mime};base64,{b64}"
        return raw_text, "image", preview

    # Plain text / fallback
    try:
        raw_text = data.decode("utf-8")
    except UnicodeDecodeError:
        raw_text = data.decode("latin-1", errors="replace")
    return raw_text.strip(), "text", None
