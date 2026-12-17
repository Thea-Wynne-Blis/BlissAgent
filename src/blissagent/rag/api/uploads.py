"""受限流式读取上传文件。"""

from fastapi import UploadFile

from blissagent.common.errors import payload_too_large


async def read_upload_limited(file: UploadFile, *, max_bytes: int) -> bytes:
    buffer = bytearray()
    while True:
        piece = await file.read(1024 * 1024)
        if not piece:
            break
        buffer.extend(piece)
        if len(buffer) > max_bytes:
            raise payload_too_large("文件大小超过限制")
    return bytes(buffer)
