"""Generate native-sized EQ product artwork without replacing legacy icons."""
import io
import struct
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SIZES = (16,20,24,32,40,48,64,128,256)


def draw_icon(size):
    scale=4;edge=size*scale
    image=Image.new("RGBA",(edge,edge),(0,0,0,0));draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((0,0,edge-1,edge-1),radius=edge*.19,fill="#153F86")
    font=ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf",int(edge*.53))
    bounds=draw.textbbox((0,0),"EQ",font=font)
    draw.text(((edge-bounds[2]+bounds[0])/2-bounds[0],(edge-bounds[3]+bounds[1])/2-bounds[1]-edge*.015),
              "EQ",font=font,fill="#ffffff")
    draw.rounded_rectangle((edge*.20,edge*.80,edge*.80,edge*.85),radius=edge*.02,fill="#AC7BF2")
    return image.resize((size,size),Image.Resampling.LANCZOS)


def main():
    entries=[];payloads=[];offset=6+16*len(SIZES)
    for size in SIZES:
        stream=io.BytesIO();draw_icon(size).save(stream,format="PNG");data=stream.getvalue()
        entries.append(struct.pack("<BBBBHHII",size%256,size%256,0,0,1,32,len(data),offset))
        payloads.append(data);offset+=len(data)
    (ROOT/"eq.ico").write_bytes(struct.pack("<HHH",0,1,len(SIZES))+b"".join(entries+payloads))
    draw_icon(256).save(ROOT/"eq.png")


if __name__=="__main__":main()
