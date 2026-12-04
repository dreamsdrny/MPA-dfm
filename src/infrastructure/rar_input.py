"""Bounded RAR/RAR5 reads using Windows system libarchive, never extract-all."""
import ctypes
import os
from pathlib import Path
from src.infrastructure.cancellation import checkpoint


def is_rar(path):
    with Path(path).open("rb") as stream:
        return stream.read(8).startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00"))


def _library():
    if os.name != "nt":raise ValueError("RAR读取需要Windows系统libarchive；可使用ZIP/TGZ或目录")
    system=ctypes.create_unicode_buffer(32768)
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.GetSystemDirectoryW.argtypes=[ctypes.c_wchar_p,ctypes.c_uint]
    kernel.GetSystemDirectoryW.restype=ctypes.c_uint
    length=kernel.GetSystemDirectoryW(system,len(system))
    if not 0<length<len(system):raise ValueError("无法定位系统RAR读取库")
    try:lib=ctypes.CDLL(str(Path(system.value)/"archiveint.dll"))
    except OSError as exc:raise ValueError("缺少系统RAR解码库；请更新Windows或使用ZIP/TGZ/目录") from exc
    signatures={
        "archive_read_new":([],ctypes.c_void_p),
        "archive_read_support_filter_all":([ctypes.c_void_p],ctypes.c_int),
        "archive_read_support_format_rar":([ctypes.c_void_p],ctypes.c_int),
        "archive_read_support_format_rar5":([ctypes.c_void_p],ctypes.c_int),
        "archive_read_open_filename_w":([ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_size_t],ctypes.c_int),
        "archive_read_next_header":([ctypes.c_void_p,ctypes.POINTER(ctypes.c_void_p)],ctypes.c_int),
        "archive_entry_pathname_utf8":([ctypes.c_void_p],ctypes.c_char_p),
        "archive_entry_filetype":([ctypes.c_void_p],ctypes.c_uint),
        "archive_entry_size":([ctypes.c_void_p],ctypes.c_int64),
        "archive_entry_hardlink":([ctypes.c_void_p],ctypes.c_char_p),
        "archive_entry_symlink":([ctypes.c_void_p],ctypes.c_char_p),
        "archive_entry_is_encrypted":([ctypes.c_void_p],ctypes.c_int),
        "archive_read_data":([ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t],ctypes.c_ssize_t),
        "archive_error_string":([ctypes.c_void_p],ctypes.c_char_p),
        "archive_read_free":([ctypes.c_void_p],ctypes.c_int),
    }
    try:
        for name,(args,result) in signatures.items():
            function=getattr(lib,name);function.argtypes=args;function.restype=result
    except AttributeError as exc:raise ValueError("系统RAR库版本不支持RAR5；请用ZIP或目录") from exc
    return lib


def stage_rar(path,root,max_file,max_total,max_files):
    from src.infrastructure.isolated import isolated_call
    return isolated_call(__name__,"_stage_rar",(str(path),str(root),max_file,max_total,max_files),timeout=90)


def _stage_rar(path,root,max_file,max_total,max_files):
    from src.infrastructure.archives import safe_name
    lib=_library();handle=lib.archive_read_new()
    if not handle:raise ValueError("RAR读取器初始化失败")
    def check(code):
        if code<0:
            message=(lib.archive_error_string(handle) or b"invalid RAR").decode("utf-8",errors="replace")
            raise ValueError("RAR损坏/加密/不支持的压缩方式："+message)
    total=declared=members=0;names=set();files={}
    reserved={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}
    try:
        check(lib.archive_read_support_filter_all(handle))
        check(lib.archive_read_support_format_rar(handle));check(lib.archive_read_support_format_rar5(handle))
        check(lib.archive_read_open_filename_w(handle,str(Path(path).resolve()),65536))
        entry=ctypes.c_void_p();buffer=ctypes.create_string_buffer(65536)
        while True:
            checkpoint();code=lib.archive_read_next_header(handle,ctypes.byref(entry))
            if code==1:break
            check(code);members+=1
            if members>max_files:raise ValueError("RAR成员数量超出预算")
            raw=lib.archive_entry_pathname_utf8(entry)
            if not raw:raise ValueError("RAR缺少有效UTF-8路径")
            name=safe_name(raw.decode("utf-8",errors="strict"))
            if not name:continue
            if any(":" in part or part.endswith((" ",".")) or any(ord(c)<32 for c in part)
                   or part.split(".")[0].upper() in reserved for part in name.split("/")):
                raise ValueError("RAR含非法Windows路径："+name)
            if name.casefold() in names:raise ValueError("RAR含重复/大小写冲突路径："+name)
            names.add(name.casefold())
            kind=lib.archive_entry_filetype(entry)
            if lib.archive_entry_hardlink(entry) or lib.archive_entry_symlink(entry) or kind not in (0o100000,0o040000):
                raise ValueError("RAR不接受链接/特殊文件："+name)
            if lib.archive_entry_is_encrypted(entry):raise ValueError("不支持加密RAR，请提供未加密制造资料")
            if kind==0o040000:continue
            size=lib.archive_entry_size(entry);declared+=max(0,size)
            if size<0 or size>max_file or declared>max_total:raise ValueError("RAR声明解压大小超出预算")
            target=Path(root)/name;target.parent.mkdir(parents=True,exist_ok=True);read=0
            with target.open("xb") as output:
                while True:
                    checkpoint();count=lib.archive_read_data(handle,buffer,len(buffer))
                    if count<0:check(count)
                    if not count:break
                    read+=count;total+=count
                    if read>max_file or total>max_total:raise ValueError("RAR实际解压大小超出预算")
                    output.write(buffer.raw[:count])
            if read!=size:raise ValueError("RAR成员长度不一致/截断："+name)
            files[name]=target
        return files
    finally:lib.archive_read_free(handle)
