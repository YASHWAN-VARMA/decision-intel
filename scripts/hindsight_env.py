#!/usr/bin/env python3
"""Write the memory service's env file, using a second key when one is configured.

    .venv/bin/python scripts/hindsight_env.py            # writes ./.hindsight.env
    .venv/bin/python scripts/hindsight_env.py --check    # only verify the keys, write nothing
    .venv/bin/python scripts/hindsight_env.py --out /path/to/.hindsight.env

Hindsight makes its own LLM calls. If it shares the app's key, both processes draw on one
per-minute budget and a paced app run still collides with a recall. Set HINDSIGHT_API_LLM_API_KEY
to a second free key and this script points the memory service at it. Unset, it falls back to the
app's key so a single-key setup keeps working unchanged.

The key is checked against Google before it is written, because a rejected key does not fail
loudly: Hindsight starts, logs "Failed to verify GEMINI connection: 401 Unauthorized", and then
serves a stack whose model calls all fail. The check prints a masked key, never the key itself.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import urllib.error
import urllib.request

VERIFY_URL = "https://generativelanguage.googleapis.com/v1beta/models?key={key}"
GENERATE_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def read_env(path: pathlib.Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def mask(key: str) -> str:
    """Enough to tell two keys apart, not enough to use."""
    key = key.strip()
    if len(key) <= 12:
        return f"{key[:2]}...{key[-2:]} (length {len(key)})"
    return f"{key[:6]}...{key[-4:]} (length {len(key)})"


def verify(key: str, timeout: float = 15.0) -> tuple[bool | None, str]:
    """Ask Google whether the key works. True, False, or None when the check cannot run."""
    if not key:
        return False, "no value"
    try:
        with urllib.request.urlopen(VERIFY_URL.format(key=key), timeout=timeout) as response:
            return True, f"HTTP {response.status}, accepted"
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = ((json.loads(exc.read().decode()).get("error") or {}).get("message") or "").strip()
        except Exception:  # a body that is not JSON says nothing extra
            detail = ""
        return False, f"HTTP {exc.code}, rejected{': ' + detail if detail else ''}"
    except Exception as exc:  # no network, DNS, TLS, timeout
        return None, f"could not check ({str(exc)[:120]})"


def probe_native(key: str, model: str, timeout: float = 20.0) -> tuple[bool | None, str]:
    """One real generateContent call with x-goog-api-key, the way the app's fallback calls it.

    This is the check that matters for the app: a key can pass the ?key= models list and still be
    refused here, and here is where a room question would fail.
    """
    if not key:
        return False, "no value"
    payload = json.dumps({"contents": [{"role": "user", "parts": [{"text": "ping"}]}],
                          "generationConfig": {"maxOutputTokens": 8}}).encode()
    request = urllib.request.Request(GENERATE_URL.format(model=model), data=payload, method="POST",
                                     headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return True, f"HTTP {response.status}, answered"
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = ((json.loads(exc.read().decode()).get("error") or {}).get("message") or "").strip()
        except Exception:
            detail = ""
        return False, f"HTTP {exc.code}, rejected{': ' + detail if detail else ''}"
    except Exception as exc:
        return None, f"could not check ({str(exc)[:120]})"


def candidates(app: dict[str, str]) -> list[tuple[str, str]]:
    """The key lines in the app env, most specific first, with their values."""
    found = []
    for name in ("HINDSIGHT_API_LLM_API_KEY", "GEMINI_API_KEY"):
        value = (app.get(name) or "").strip()
        if value:
            found.append((name, value))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default=".env", help="the app's env file to read")
    parser.add_argument("--out", default=".hindsight.env", help="where to write the memory service env")
    parser.add_argument("--check", action="store_true", help="verify the keys and print a verdict; write nothing")
    parser.add_argument("--probe-native", action="store_true",
                        help="make one real generateContent call with the app's key and print the verdict")
    args = parser.parse_args()

    app = read_env(pathlib.Path(args.env))
    out_path = pathlib.Path(args.out)
    existing = read_env(out_path)

    found = candidates(app)

    if args.probe_native:
        # the app's own key is what its model calls use, so check that one here
        app_key = (app.get("GEMINI_API_KEY") or "").strip() or (app.get("HINDSIGHT_API_LLM_API_KEY") or "").strip()
        if not app_key:
            print("no GEMINI_API_KEY in the app env: the app cannot call a model", flush=True)
            return 2
        source = "GEMINI_API_KEY" if (app.get("GEMINI_API_KEY") or "").strip() else "HINDSIGHT_API_LLM_API_KEY"
        model = app.get("LLM_MODEL", "gemini-3.5-flash-lite")
        ok, detail = probe_native(app_key, model)
        print(f"  {args.env}:{source}={mask(app_key)} -> generateContent as {model}: {detail}")
        if ok is False:
            print(f"\nREJECTED: the Gemini API refuses this key ({detail}).\n"
                  f"Create a key at https://aistudio.google.com/apikey and put it in {args.env} as "
                  f"GEMINI_API_KEY=<key>. A key from another Google product (Vertex, an Agent "
                  f"Platform key) is not accepted by generativelanguage.googleapis.com.")
            return 1
        if ok is None:
            print("\nCould not verify (no network). Nothing is known to be wrong; carrying on.")
            return 0
        print("\nOK: the app's key is accepted by the Gemini API.")
        return 0

    if not found:
        print("no key: set HINDSIGHT_API_LLM_API_KEY or GEMINI_API_KEY in the app env", flush=True)
        return 2

    chosen_name, chosen_key = found[0]
    others = [(name, value) for name, value in found[1:] if value != chosen_key]

    # a value already in .hindsight.env is what the service reads when .env has no line for it
    file_key = (existing.get("HINDSIGHT_API_LLM_API_KEY") or "").strip()
    if file_key and file_key not in [chosen_key, *(value for _, value in others)]:
        others.append((f"{out_path.name}:HINDSIGHT_API_LLM_API_KEY", file_key))

    print(f"checking {1 + len(others)} key line(s) against Google (keys masked)")
    ok, detail = verify(chosen_key)
    print(f"  {args.env}:{chosen_name}={mask(chosen_key)} -> {detail}")

    other_verdicts: list[tuple[str, bool | None, str]] = []
    for name, value in others:
        other_ok, other_detail = verify(value)
        other_verdicts.append((name, other_ok, other_detail))
        print(f"  {name}={mask(value)} -> {other_detail}")

    if args.check:
        if ok is False:
            print(f"\nREJECTED: the key this script would use ({args.env}:{chosen_name}, "
                  f"{mask(chosen_key)}) is not accepted by Google.")
            working = [name for name, verdict, _ in other_verdicts if verdict]
            if working:
                print(f"The other line works: {', '.join(working)}. Put that value on the "
                      f"{chosen_name} line, or delete the {chosen_name} line so this script uses "
                      f"the working one.")
            else:
                print("None of the key lines here is accepted. Get a new key at "
                      "aistudio.google.com -> Get API key.")
            return 1
        if ok is None:
            print("\nCould not verify (no network). Nothing is known to be wrong; carrying on.")
            return 0
        print("\nOK: the key this script would use is accepted by Google.")
        return 0

    if ok is False:
        print(f"\nNOT WRITING {out_path.name}: the key it would use ({args.env}:{chosen_name}, "
              f"{mask(chosen_key)}) is rejected by Google ({detail}).", flush=True)
        working = [name for name, verdict, _ in other_verdicts if verdict]
        if working:
            print(f"The other line works: {', '.join(working)}. Put that value on the {chosen_name} "
                  f"line, or delete the {chosen_name} line so this script uses the working one.")
        else:
            print("None of the key lines here is accepted. Get a new key at aistudio.google.com "
                  "-> Get API key.")
        print("A rejected key here is the usual cause of \"Failed to verify GEMINI connection: 401\".")
        return 1
    if ok is None:
        print(f"note: could not verify the key ({detail}); writing {out_path.name} anyway")

    provider = app.get("HINDSIGHT_LLM_PROVIDER", app.get("LLM_PROVIDER", "gemini"))
    model = app.get("HINDSIGHT_LLM_MODEL", app.get("LLM_MODEL", "gemini-3.5-flash-lite"))
    split = chosen_name == "HINDSIGHT_API_LLM_API_KEY"

    out_path.write_text(
        "# generated by scripts/hindsight_env.py\n"
        f"HINDSIGHT_API_LLM_PROVIDER={provider}\n"
        f"HINDSIGHT_API_LLM_MODEL={model}\n"
        f"HINDSIGHT_API_LLM_API_KEY={chosen_key}\n"
        "HINDSIGHT_API_EMBEDDINGS_PROVIDER=onnx\n"
        "HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_ID=intfloat/multilingual-e5-small\n"
        "HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS=384\n"
        "HINDSIGHT_API_RERANKER_PROVIDER=rrf\n"
        "HINDSIGHT_API_DATABASE_URL=pg0\n"
        "HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION=false\n"
        "HINDSIGHT_API_RETAIN_EXTRACTION_MODE=chunks\n"
    )
    out_path.chmod(0o600)
    print(f"wrote {out_path} using {chosen_name} ({mask(chosen_key)}, "
          f"{'the separate memory key' if split else 'the app key, no separate memory key set'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
