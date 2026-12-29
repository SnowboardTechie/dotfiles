#!/usr/bin/env python3
"""Copy a Markdown draft to the clipboard as rich text, so links paste clickable into Slack.

Renders [label](https://...) links, `code` spans and line breaks, and leaves everything else literal.
Exits non-zero, with the reason on stderr, when nothing was copied.
"""
import argparse
import ctypes
import html
import json
import os
import re
import shutil
import subprocess
import sys

# A code span, or an http(s) link. The label may hold code spans and one level of
# [brackets]; the URL may hold one level of (parentheses).
INLINE = re.compile(
    r"`(?P<code>[^`\n]+)`"
    r"|\[(?P<label>(?:`[^`\n]+`|\[[^\[\]`\n]*\]|[^\[\]`\n])+)\]"
    r"\((?P<url>https?://(?:[^\s()]|\([^\s()]*\))+)\)"
)
HTML_TYPE = "public.html"
PLAIN_TYPE = "public.utf8-plain-text"


def normalize(text):
    """Unify line endings and drop blank lines around the draft; refuse an empty one."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\A(?:[ \t]*\n)+", "", text).rstrip()
    if not text.strip():
        raise ValueError("the draft is empty")
    return text


def _escape(text):
    return html.escape(text, quote=False)


def _inline_html(text, links=True):
    out, pos = [], 0
    for m in INLINE.finditer(text):
        out.append(_escape(text[pos:m.start()]))
        if m["code"] is not None:
            out.append(f"<code>{_escape(m['code'])}</code>")
        elif links:
            label = _inline_html(m["label"], links=False)
            out.append(f'<a href="{html.escape(m["url"], quote=True)}">{label}</a>')
        else:
            out.append(_escape(m[0]))
        pos = m.end()
    out.append(_escape(text[pos:]))
    return "".join(out)


def render_html(text):
    return _inline_html(normalize(text)).replace("\n", "<br>")


def render_plain(text):
    return INLINE.sub(
        lambda m: m[0] if m["code"] is not None else f"{m['label']} ({m['url']})", normalize(text)
    )


def copy_macos(html_text, plain, *, unique_pasteboard=False):
    """Write both flavors to the pasteboard and return them as read back.

    unique_pasteboard=True uses a throwaway pasteboard, leaving the real clipboard alone.
    """
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    ptr, chars = ctypes.c_void_p, ctypes.c_char_p
    boolean, size = ctypes.c_bool, ctypes.c_ulong
    objc.objc_getClass.argtypes, objc.objc_getClass.restype = [chars], ptr
    objc.sel_registerName.argtypes, objc.sel_registerName.restype = [chars], ptr

    def send(restype, receiver, selector, *args):
        """Call objc_msgSend through its exact signature; args are (ctype, value) pairs."""
        if not receiver:
            raise RuntimeError(f"no object to send {selector} to")
        proto = ctypes.CFUNCTYPE(restype, ptr, ptr, *(kind for kind, _ in args))
        call = proto(("objc_msgSend", objc))
        return call(receiver, objc.sel_registerName(selector.encode()), *(value for _, value in args))

    def cls(name):
        return objc.objc_getClass(name.encode())

    def nsstring(value):
        made = send(ptr, cls("NSString"), "stringWithUTF8String:", (chars, value.encode("utf-8")))
        if not made:
            raise RuntimeError("could not create an NSString")
        return made

    def read(board, kind):
        string = send(ptr, board, "stringForType:", (ptr, nsstring(kind)))
        if not string:
            raise RuntimeError(f"the pasteboard holds no {kind}")
        return send(chars, string, "UTF8String").decode("utf-8")

    pool = send(ptr, send(ptr, cls("NSAutoreleasePool"), "alloc"), "init")
    try:
        selector = "pasteboardWithUniqueName" if unique_pasteboard else "generalPasteboard"
        board = send(ptr, cls("NSPasteboard"), selector)
        if not board:
            raise RuntimeError("no macOS pasteboard is available")
        try:
            send(ctypes.c_long, board, "clearContents")
            raw = html_text.encode("utf-8")
            data = send(ptr, cls("NSData"), "dataWithBytes:length:", (chars, raw), (size, len(raw)))
            if not send(boolean, board, "setData:forType:", (ptr, data), (ptr, nsstring(HTML_TYPE))):
                raise RuntimeError(f"the pasteboard refused {HTML_TYPE}")
            if not send(boolean, board, "setString:forType:", (ptr, nsstring(plain)), (ptr, nsstring(PLAIN_TYPE))):
                raise RuntimeError(f"the pasteboard refused {PLAIN_TYPE}")
            got = read(board, HTML_TYPE), read(board, PLAIN_TYPE)
            if got != (html_text, plain):
                raise RuntimeError("the pasteboard does not hold what was written")
            return got
        finally:
            if unique_pasteboard:
                send(None, board, "releaseGlobally")
    finally:
        send(None, pool, "drain")


def copy_wayland(html_text):
    # wl-copy leaves a child serving the clipboard; an inherited or piped output
    # would keep the caller waiting on that child.
    # For a text/html copy it also serves the same HTML bytes as text/plain, so
    # plain-text targets and the Omarchy clipboard bridge receive HTML source.
    # On Wayland, use this only for pasting into Slack on the same machine.
    done = subprocess.run(
        ["wl-copy", "--type", "text/html"],
        input=html_text.encode("utf-8"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if done.returncode != 0:
        raise RuntimeError(f"wl-copy exited {done.returncode}")


def copy(html_text, plain):
    """Copy through this machine's clipboard and return the backend's name."""
    if sys.platform == "darwin":
        if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
            raise RuntimeError("no local macOS clipboard in an SSH session")
        copy_macos(html_text, plain)
        return "macos"
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        copy_wayland(html_text)
        return "wayland"
    raise RuntimeError("no rich-text clipboard is available here (needs macOS, or Wayland with wl-copy)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("file", nargs="?", default="-", help="the draft; - or nothing reads stdin")
    source.add_argument("--text", help="the draft itself")
    parser.add_argument("--dry-run", action="store_true", help="print the rendered html and plain text; copy nothing")
    args = parser.parse_args(argv)
    try:
        if args.text is not None:
            text = args.text
        elif args.file == "-":
            text = sys.stdin.buffer.read().decode("utf-8")
        else:
            with open(args.file, encoding="utf-8") as handle:
                text = handle.read()
        rendered = {"html": render_html(text), "plain": render_plain(text)}
        if args.dry_run:
            print(json.dumps(rendered))
        else:
            print(json.dumps({"copied": True, "backend": copy(rendered["html"], rendered["plain"])}))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"copy_rich_text: nothing copied: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
