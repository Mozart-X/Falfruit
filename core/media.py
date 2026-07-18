"""
Range-aware media file serving.

django.views.static.serve ignores the HTTP Range header. That breaks two
things in production when Django (not nginx) serves /media/:

  1. iOS Safari probes video URLs with `Range: bytes=0-1` and refuses to play
     inline video if the server answers 200-with-everything instead of 206 —
     iPhone users silently fall back to the photo hero.
  2. Browsers can't resume/seek/partial-fetch large files, so every hero video
     request re-streams the whole file through a gunicorn worker.

If/when nginx serves /media/ directly, this view simply stops being hit.
"""
import mimetypes
import os
import re
from pathlib import Path

from django.http import (
    FileResponse, Http404, HttpResponse, HttpResponseNotModified,
)
from django.utils.http import http_date
from django.views.static import was_modified_since

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


class _FileSlice:
    """File-like wrapper that reads at most `length` bytes from `fileobj`."""

    def __init__(self, fileobj, length):
        self.fileobj = fileobj
        self.remaining = length

    def read(self, size=-1):
        if self.remaining <= 0:
            return b""
        if size < 0 or size > self.remaining:
            size = self.remaining
        data = self.fileobj.read(size)
        self.remaining -= len(data)
        return data

    def close(self):
        self.fileobj.close()


def media_serve(request, path, document_root):
    root = Path(document_root).resolve()
    fullpath = (root / path).resolve()

    # Path-traversal guard: the resolved target must stay inside MEDIA_ROOT
    if root != fullpath and root not in fullpath.parents:
        raise Http404("Not found")
    if not fullpath.is_file():
        raise Http404("Not found")

    stat = fullpath.stat()
    if not was_modified_since(request.META.get("HTTP_IF_MODIFIED_SINCE"), stat.st_mtime):
        return HttpResponseNotModified()

    content_type = mimetypes.guess_type(str(fullpath))[0] or "application/octet-stream"
    size = stat.st_size

    start = end = None
    match = _RANGE_RE.match(request.META.get("HTTP_RANGE", ""))
    if match:
        start_s, end_s = match.groups()
        if start_s:
            start = int(start_s)
            end = min(int(end_s), size - 1) if end_s else size - 1
        elif end_s:
            # Suffix range: last N bytes
            start = max(0, size - int(end_s))
            end = size - 1

    if start is not None:
        if start >= size or start > end:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        fileobj = open(fullpath, "rb")
        fileobj.seek(start)
        length = end - start + 1
        resp = FileResponse(_FileSlice(fileobj, length), status=206, content_type=content_type)
        resp["Content-Length"] = str(length)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    else:
        resp = FileResponse(open(fullpath, "rb"), content_type=content_type)
        resp["Content-Length"] = str(size)

    resp["Accept-Ranges"] = "bytes"
    resp["Last-Modified"] = http_date(stat.st_mtime)
    return resp
