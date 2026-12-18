"""Container entry point. Never run generated code on the host."""

import collections
import collections.abc
import contextlib
import json
import os
import sys
import traceback


def main():
    if os.getuid() != 65534 or not os.path.isfile("/.dockerenv"):
        raise RuntimeError("requires disposable runner")
    payload = json.load(sys.stdin)
    # Reproduce the old collections imports used by historical source trees.
    # Apply the identical compatibility layer to every tested revision.
    for name in collections.abc.__all__:
        if not hasattr(collections, name):
            setattr(collections, name, getattr(collections.abc, name))
    sys.path.insert(0, "/work")
    source = payload["script"]
    hits = {}

    def observe(frame, event, arg):
        path = frame.f_code.co_filename
        if event == "call" and path.startswith("/work/"):
            key = path[6:]
            hits[key] = [frame.f_code.co_firstlineno, frame.f_code.co_name]

    result = {"state": "pass"}
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        try:
            if payload["package"] == "django":
                import pymysql

                pymysql.install_as_MySQLdb()
            if payload["package"] == "django" and "settings.configure" not in source:
                from django.conf import settings

                settings.configure(
                    SECRET_KEY="isolated",
                    INSTALLED_APPS=[],
                    USE_I18N=False,
                    DATABASES={
                        "default": {
                            "ENGINE": "django.db.backends.sqlite3",
                            "NAME": ":memory:",
                        }
                    },
                )
                import django

                django.setup()
            sys.setprofile(observe)
            exec(compile(source, "<generated>", "exec"), {"__name__": "__main__"})  # noqa: S102 - isolated container only
        except BaseException as error:  # noqa: BLE001 - report generated program failures
            sys.setprofile(None)
            frames = traceback.extract_tb(error.__traceback__)
            result = {
                "state": "assertion" if isinstance(error, AssertionError) else "error",
                "exception": type(error).__name__,
                "message": str(error)[:190],
                "at": [
                    [f.filename[6:], f.lineno]
                    for f in frames
                    if f.filename.startswith("/work/")
                ][-4:],
                "line": next(
                    (f.lineno for f in frames if f.filename == "<generated>"), 0
                ),
            }
        finally:
            sys.setprofile(None)
    result["calls"] = list(hits.items())[-16:]
    print(json.dumps(result))


if __name__ == "__main__":
    main()
