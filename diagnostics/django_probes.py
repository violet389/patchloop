"""Independent development checks derived from public bug reports, run only inside Docker."""

import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch


def markup_checks(name, fn):
    payload = "</script>"
    expected = r'<script type="application/json">"\u003C/script\u003E"</script>'
    yield name + " omitted id", lambda: str(fn(payload)) == expected
    yield name + " explicit None", lambda: str(fn(payload, None)) == expected
    yield (
        name + " escape attribute",
        lambda: (
            'id="a&amp;b"' in fn(payload, "a&b") and r"\u003C" in fn(payload, "a&b")
        ),
    )
    yield name + " retain empty string", lambda: 'id=""' in fn(payload, "")


def checks(suite):
    if suite == "markup":
        from django.template.defaultfilters import json_script as wrapper
        from django.utils.html import json_script as direct

        for name, fn in [("direct", direct), ("wrapper", wrapper)]:
            yield from markup_checks(name, fn)
    elif suite == "aliases":
        import pymysql

        pymysql.install_as_MySQLdb()
        from django.db.backends.mysql.base import DatabaseWrapper
        from django.db.backends.mysql.client import DatabaseClient

        config = {
            "USER": "user",
            "NAME": "default",
            "PASSWORD": "sample",
            "HOST": "",
            "PORT": "",
            "OPTIONS": {},
        }

        def params():
            return DatabaseWrapper(config).get_connection_params()

        def cli(**opts):
            return DatabaseClient.settings_to_cmd_args_env(
                dict(config, OPTIONS=opts), []
            )

        yield (
            "writer uses database",
            lambda: params().get("database") == "default" and "db" not in params(),
        )
        yield (
            "writer uses password",
            lambda: params().get("password") == "sample" and "passwd" not in params(),
        )
        yield (
            "client prefers database",
            lambda: cli(database="new", db="old")[0][-1] == "new",
        )
        yield "client reads db fallback", lambda: cli(db="old")[0][-1] == "old"
        yield "client uses configured default", lambda: cli()[0][-1] == "default"
        yield (
            "client preserves password precedence",
            lambda: cli(password="new", passwd="old")[1]["MYSQL_PWD"] == "new",
        )
    elif suite == "environment":
        from django.db.backends.base.client import BaseDatabaseClient
        from django.db.backends.postgresql.client import DatabaseClient

        def inherits(env):
            with (
                patch.dict(os.environ, {"PARENT": "retained"}),
                patch.object(
                    BaseDatabaseClient,
                    "settings_to_cmd_args_env",
                    return_value=(["client"], env),
                ),
                patch("subprocess.run") as run,
            ):
                BaseDatabaseClient(SimpleNamespace(settings_dict={})).runshell([])
                value = run.call_args.kwargs["env"]
                return (os.environ if value is None else value).get("PARENT") == (
                    env or {}
                ).get("PARENT", "retained")

        yield "base empty mapping inherits parent", lambda: inherits({})
        yield "base None inherits parent", lambda: inherits(None)
        yield "base explicit override", lambda: inherits({"PARENT": "override"})
        yield (
            "postgres empty env returns None",
            lambda: DatabaseClient.settings_to_cmd_args_env({}, [])[1] is None,
        )
        yield (
            "postgres retains password",
            lambda: (
                DatabaseClient.settings_to_cmd_args_env({"PASSWORD": "sample"}, [])[1][
                    "PGPASSWORD"
                ]
                == "sample"
            ),
        )
    else:
        raise ValueError("unknown suite")


if __name__ == "__main__":
    sys.path.insert(0, "/src")
    from django.conf import settings

    settings.configure(USE_I18N=False, SECRET_KEY="probe", INSTALLED_APPS=[])
    import django

    django.setup()
    results = {}
    for label, test in checks(sys.argv[1]):
        try:
            results[label] = "pass" if test() else "mismatch"
        except Exception as e:  # noqa: BLE001 - report individual probe failures
            results[label] = type(e).__name__
    print(json.dumps(results))
