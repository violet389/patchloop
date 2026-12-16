"""One fixed public fixture per request. Parse proposals, never execute them."""

import argparse
import ast
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from context_map import locate
from engine import Span, patch
from model import ask
from strategy import SYSTEM, VERSION, assemble, fingerprint

MANIFEST = {
    "shop": {
        "issue.txt": "753c73482c41516598dc3f8c4c20123ba3013aa805eacd9afac632ccc4dcc196",
        "pricing.py": "75d115d3e404c54f6bd776f6d32bc01b5237b604c4edbe389a9f459d574e58b6",
    },
    "cart": {
        "issue.txt": "95dc23e692a74f90381d0834d8ea97ad75b8976fe69a0f1b472f7a007b5846a6",
        "cart.py": "39bcd6af9b5441ba771908237db8748114eca1369ea448e2de098b472821d963",
    },
    "inventory": {
        "issue.txt": "4ad9ca6b69731d196424a34c88747f14bb64690f98fbda8cb9249be6b46a5c93",
        "availability.py": "abb9974285271b5e6aba4a512eb3b61b66d0a3d6308179be9d7e0151b08e20bb",
        "ledger.py": "3b19fbc0ce5bf3b6c11af6f2e044b465d820e7875e2bdbe86b8a1065f7a4d887",
    },
}
REFERENCE = {
    "shop": ("pricing.py", "total > 100", "total >= 100", "test_threshold"),
    "cart": ("cart.py", "count + price", "count * price", "test_total, test_empty"),
    "inventory": (
        "availability.py",
        "quantity < available",
        "quantity <= available",
        "test_sell_last_units",
    ),
}


def evaluate(case, root):
    for name, digest in MANIFEST[case].items():
        data = (Path(__file__).parent / "examples" / case / name).read_text(
            encoding="utf-8"
        )
        if fingerprint(data) != digest:
            raise ValueError("Fixture changed")
        (root / name).write_text(data, encoding="utf-8")
    issue = (root / "issue.txt").read_text(encoding="utf-8")
    filename, old, new, failure = REFERENCE[case]
    target = root / filename
    expected = ast.parse(target.read_text(encoding="utf-8").replace(old, new, 1))
    state = locate(root, issue + " " + failure)
    payload = assemble(issue, dict(state, baseline={"log": failure}, history=[]), 16000)
    proposal, usage = ask(SYSTEM, payload, 700)
    result = {"completion_tokens": usage.get("completion_tokens"), "ast_match": False}
    if (
        proposal.get("action", "patch") != "patch"
        or proposal.get("id") not in payload["functions"]
    ):
        return result
    spans = [Span(**row) for row in state["locations"]]
    patch(root, spans, proposal)
    actual = ast.parse(target.read_text(encoding="utf-8"))
    result["ast_match"] = ast.dump(expected) == ast.dump(actual)
    return result


def check(case):
    result = {"case": case, "model": os.environ["AGENT_MODEL"], "version": VERSION}
    start = time.monotonic()
    try:
        with TemporaryDirectory() as folder:
            result.update(evaluate(case, Path(folder)))
    except httpx.HTTPStatusError as exc:
        result["http_status"] = exc.response.status_code
        try:
            code = str(exc.response.json()["error"]["code"])
            if code.isdigit():
                result["provider_code"] = code[:6]
        except (KeyError, ValueError, TypeError):
            pass
    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        KeyError,
        SyntaxError,
        IndexError,
        AttributeError,
    ) as exc:
        result["error"] = type(exc).__name__
    return dict(result, ms=round((time.monotonic() - start) * 1000))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=MANIFEST)
    print(json.dumps(check(parser.parse_args().case)))
