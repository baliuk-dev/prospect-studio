"""Shared helpers for the Demo Studio (stage 9) tests. No network is used anywhere."""
import struct
import zlib

ALL_DESIGNS = ("apple_glass", "premium_dark", "editorial_minimal", "modern_motion")


def png(width: int = 4, height: int = 3) -> bytes:
    """A real (tiny) PNG of the given size."""
    raw = b"".join(b"\x00" + b"\xff\x80\x00" * width for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


def png_header(width: int, height: int) -> bytes:
    """Only the signature and IHDR (enough to read the size; used for "too large")."""
    data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(data)) + b"IHDR" + data
            + struct.pack(">I", zlib.crc32(b"IHDR" + data)) + b"\x00" * 64)


def jpeg(width: int = 8, height: int = 6) -> bytes:
    """A minimal JPEG stream: SOI, APP0, SOF0 with the size, EOI."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def gif(width: int = 2, height: int = 2) -> bytes:
    size = struct.pack("<HH", width, height)
    return (b"GIF89a" + size + b"\x00\x00\x00" + b"\x2c\x00\x00\x00\x00" + size
            + b"\x00\x02\x02\x44\x01\x00\x3b")


def webp(width: int = 5, height: int = 4) -> bytes:
    """A RIFF/WEBP container with a VP8X chunk (sizes are stored minus one)."""
    vp8x = (b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00"
            + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little"))
    body = b"WEBP" + vp8x
    return b"RIFF" + struct.pack("<I", len(body)) + body


def create_business(client, name="Кав'ярня «Ранок»", *, phone="+380671234567",
                    email=None, instagram=None, **fields) -> dict:
    response = client.post("/api/crm/leads", json={"name": name, **fields})
    assert response.status_code == 201, response.text
    lead = response.json()
    for kind, value in (("PHONE", phone), ("EMAIL", email), ("INSTAGRAM", instagram)):
        if value:
            added = client.post(f"/api/crm/leads/{lead['id']}/contacts",
                                json={"type": kind, "value": value})
            assert added.status_code == 201, added.text
    return lead


def create_demo(client, business_id: int, **fields) -> dict:
    response = client.post("/api/demo-studio/demos", json={"business_id": business_id, **fields})
    assert response.status_code == 201, response.text
    return response.json()[0]


def detail(client, demo_id: int) -> dict:
    response = client.get(f"/api/demo-studio/demos/{demo_id}")
    assert response.status_code == 200, response.text
    return response.json()


def save(client, demo_id: int, spec: dict, revision: int):
    return client.put(f"/api/demo-studio/demos/{demo_id}/spec",
                      json={"spec": spec, "revision": revision})


def section(spec: dict, section_id: str) -> dict:
    return next(s for s in spec["sections"] if s["id"] == section_id)


def upload(client, demo_id: int, data: bytes, name="photo.png", mime="image/png"):
    return client.post(f"/api/demo-studio/demos/{demo_id}/assets",
                       files={"file": (name, data, mime)})


def error_code(response) -> str:
    return response.json()["error"]["code"]
