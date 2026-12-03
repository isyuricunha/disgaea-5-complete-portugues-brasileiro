"""Rebuild the verified title-screen texture from local game resources."""

import argparse
import base64
from pathlib import Path
import shutil
import struct
import tempfile
import zlib

from inspect_native import DECODE, ENCODE
from native_package import MENU_SHA256, stream_hash
from toolkit import new_output, read_json

ORIGINAL = "b5455b54831a7da44ca534a1d36cda422564805255f3fc15ad0a3ccec4f238bd"
MEMBER_NAME = b"anm09062.lzs"
ALIGNMENT = 2048


def read(f):
 h=f.read(16).translate(DECODE);assert h.startswith(b'NISPACK')
 return bytearray(h+f.read(int.from_bytes(h[12:16],'little')*44).translate(DECODE))
def entries(h):
 return [(i,a[0].split(b'\0')[0],a[1],a[2]) for i,a in enumerate(struct.iter_unpack('<32sIII',h[16:]))]
def decode(d):
 ext,u,c,m=struct.unpack_from('<4sIII',d);assert ext==b'dat\0' and c in (len(d),len(d)-4)
 m&=255;z=bytearray();i=16;mk=bytes([m])
 while i<len(d):
  j=d.find(mk,i)
  if j<0:z+=d[i:];break
  z+=d[i:j];v=d[j+1]
  if v==m:z.append(m);i=j+2;continue
  v-=v>m;n=d[j+2];i=j+3
  assert 0<v<=len(z)
  z+=(z[-v:]*((n+v-1)//v))[:n]
 assert len(z)==u
 return z
def read_target(path):
 with path.open('rb') as f:
  h=read(f)
  _,_,o,n=next(x for x in entries(h) if x[1]==b'anm09062.lzs')
  f.seek(o)
  return decode(f.read(n).translate(DECODE))
def tex(z,i):
 base,_,nt,np,_=struct.unpack_from('<5I',z);base+=16
 fmt,w,h,_,x=struct.unpack_from('<4sHHII',z,base-16*(nt+np)+i*16)
 assert fmt[0]==0
 return (w,h),base+x

def rebuild(original, output):
    original = original.resolve(strict=True)
    output = new_output(output, original.parent)
    with original.open("rb") as source:
        if stream_hash(source) != ORIGINAL:
            raise ValueError("ANM_HI_EN.dat original incompatível com o teste do menu")
    animation = read_target(original)
    labels = read_json(Path(__file__).with_name("menu-labels.json"))
    for label in labels:
        (width, height), position = tex(animation, label["texture"])
        left, top, right, bottom = label["box"]
        pixels = zlib.decompress(base64.b64decode(label["argb"], validate=True))
        row_size = (right - left) * 4
        if not (0 <= left < right <= width and 0 <= top < bottom <= height
                and len(pixels) == row_size * (bottom - top)):
            raise ValueError("retângulo ou dados de textura inválidos")
        for row in range(top, bottom):
            offset = position + (row * width + left) * 4
            start = (row - top) * row_size
            animation[offset:offset + row_size] = pixels[start:start + row_size]
    marker = min(range(256), key=lambda value: animation.count(bytes([value])))
    literal = bytes([marker])
    body = animation.replace(literal, literal * 2)
    compressed = struct.pack("<4sIII", b"dat\0", len(animation), 12 + len(body), marker) + body

    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        staged = Path(staging) / "ANM_HI_EN.dat"
        with original.open("rb") as source, staged.open("xb") as target:
            header = read(source)
            members = entries(header)
            index, _, start, _ = next(row for row in members if row[1] == MEMBER_NAME)
            following = min(row[2] for row in members if row[2] > start)
            new_start = (start + len(compressed) + ALIGNMENT - 1) // ALIGNMENT * ALIGNMENT
            struct.pack_into("<I", header, 16 + index * 44 + 36, len(compressed))
            for index, _, offset, _ in members:
                if offset >= following:
                    struct.pack_into("<I", header, 16 + index * 44 + 32, offset + new_start - following)
            target.write(header.translate(ENCODE))
            remaining = start - source.tell()
            while remaining:
                chunk = source.read(min(remaining, 4 * 1024 * 1024))
                if not chunk:
                    raise ValueError("arquivo original truncado")
                target.write(chunk)
                remaining -= len(chunk)
            target.write(compressed.translate(ENCODE))
            target.write(bytes([ENCODE[0]]) * (new_start - target.tell()))
            source.seek(following)
            shutil.copyfileobj(source, target, 4 * 1024 * 1024)
        with staged.open("rb") as result:
            if stream_hash(result) != MENU_SHA256:
                raise ValueError("reconstrução diverge do menu validado no jogo")
        staged.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        rebuild(args.original, args.output)
    except (OSError, ValueError, KeyError, TypeError, struct.error) as error:
        parser.exit(1, str(error) + chr(10))


if __name__ == "__main__":
    main()
