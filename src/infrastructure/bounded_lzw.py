"""Bounded Unix compress (.Z) decoder, modified from unlzw3's decode flow.

Adapted for Python by Brandon Owen, May 2016, from Mark Adler's unlzw.
This altered version uses bounded bytearray output and cancellation checks.

Copyright (C) 2014, 2015 Mark Adler
This software is provided 'as-is', without any express or implied warranty.
In no event will the authors be held liable for any damages arising from the
use of this software. Permission is granted to anyone to use this software
for any purpose, including commercial applications, and to alter it and
redistribute it freely, subject to the following restrictions:
1. The origin of this software must not be misrepresented; you must not claim
that you wrote the original software. If you use this software in a product,
an acknowledgment in the product documentation would be appreciated but is
not required.
2. Altered source versions must be plainly marked as such, and must not be
misrepresented as being the original software.
3. This notice may not be removed or altered from any source distribution.
Mark Adler, madler@alumni.caltech.edu
"""
from src.infrastructure.cancellation import checkpoint


def decompress(data,limit):
    if len(data)<3 or data[:2]!=b"\x1f\x9d" or data[2]&0x60 or not 9<=data[2]&31<=16:
        raise ValueError("Unix compress头无效")
    if limit<=0:raise ValueError("解压预算已耗尽")
    if len(data)==3:return b""
    if len(data)==4:raise ValueError("Unix compress首码截断")
    maximum=max(10,data[2]&31);block=bool(data[2]&128)
    prefix=[0]*65536;suffix=bytearray(65536)
    bits=9;mask=511;end=256 if block else 255
    buffer=data[3]+(data[4]<<8);previous=final=buffer&mask
    if previous>255:raise ValueError("Unix compress首码必须是字面量")
    buffer>>=9;left=7;mark=3;index=5;output=bytearray([final]);codes=0
    while index<len(data):
        codes+=1
        if codes%4096==0:checkpoint()
        if end>=mask and bits<maximum:
            remainder=(index-mark)%bits
            if remainder:
                skip=bits-remainder
                if skip>=len(data)-index:break
                index+=skip
            buffer=0;left=0;mark=index;bits+=1;mask=(mask<<1)+1
        buffer+=data[index]<<left;index+=1;left+=8
        if left<bits:
            if index==len(data):raise ValueError("Unix compress码截断")
            buffer+=data[index]<<left;index+=1;left+=8
        code=buffer&mask;buffer>>=bits;left-=bits
        if code==256 and block:
            remainder=(index-mark)%bits
            if remainder:
                skip=bits-remainder
                if skip>len(data)-index:break
                index+=skip
            buffer=0;left=0;mark=index;bits=9;mask=511;end=255
            continue
        original=code;phrase=bytearray()
        if code>end:
            if code!=end+1 or previous>end:raise ValueError("Unix compress无效字典码")
            phrase.append(final);code=previous
        while code>=256:
            if code>end or len(phrase)>65536:raise ValueError("Unix compress字典链无效")
            phrase.append(suffix[code]);code=prefix[code]
        phrase.append(code);final=code
        if len(output)+len(phrase)>limit:raise ValueError("Unix compress解压超过安全限量预算")
        if end<mask:
            end+=1;prefix[end]=previous;suffix[end]=final
        previous=original;output.extend(reversed(phrase))
    checkpoint();return bytes(output)
