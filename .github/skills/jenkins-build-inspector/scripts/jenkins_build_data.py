#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Fetch Jenkins build data using a Keychain-stored API token.

The token is read from the macOS Keychain at runtime and never accepted on
the command line. Use `store-token` once to save the token securely.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import subprocess
import sys
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, build_opener, install_opener, urlopen


METADATA_TREE = (
    "fullDisplayName,displayName,number,building,result,url,duration,"
    "estimatedDuration,timestamp,queueId,"
    "actions[causes[*],parameters[name,value]],"
    "culprits[fullName],artifacts[fileName,relativePath],builtOn"
)

TEST_TREE = (
    "failCount,skipCount,passCount,totalCount,"
    "suites[cases[className,name,status,errorDetails,duration]],"
    "duration"
)


@dataclass(frozen=True)
class Auth:
    user: str
    token: str


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="jenkins_build_data.py",
        description="Inspect Jenkins builds using a Keychain-stored API token.",
    )
    subparsers = parser.add_subparsers(dest="command")

    store = subparsers.add_parser(
        "store-token",
        help="Store a Jenkins API token in the macOS Keychain",
    )
    store.add_argument("--host", required=True, help="Keychain service name, usually the Jenkins host")
    store.add_argument("--user", required=True, help="Jenkins username / Keychain account")

    fetch = subparsers.add_parser(
        "fetch",
        help="Fetch build data from Jenkins",
    )
    fetch.add_argument("build_url", help="Jenkins job URL or build URL")
    fetch.add_argument(
        "--include",
        default="metadata",
        help="Comma-separated sections: metadata,console,tests,stages,artifacts,full-console",
    )
    fetch.add_argument("--user", default=os.getenv("JENKINS_USER"), help="Jenkins username")
    fetch.add_argument(
        "--keychain-service",
        default=None,
        help="Keychain service name (defaults to the host part of build_url)",
    )
    fetch.add_argument(
        "--build-ref",
        default="lastBuild",
        help="Ref appended to a job URL when the URL is not already build-specific",
    )
    fetch.add_argument("--console-lines", type=int, default=200, help="Console tail lines when including console")
    fetch.add_argument("--insecure", action="store_true", help="Disable TLS verification")
    fetch.add_argument("--ca-file", help="Custom CA bundle for TLS verification")
    fetch.add_argument("--indent", type=int, default=2, help="JSON indentation")

    parser.set_defaults(command="fetch")
    return parser.parse_args()


def build_ssl_context(args: argparse.Namespace) -> ssl.SSLContext | None:
    if args.insecure:
        return ssl._create_unverified_context()
    if args.ca_file:
        return ssl.create_default_context(cafile=args.ca_file)
    return None


def read_keychain_token(user: str, service: str) -> str:
    proc = subprocess.run(
        ["security", "find-generic-password", "-a", user, "-s", service, "-w"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        message = proc.stderr.strip() or proc.stdout.strip() or "keychain lookup failed"
        raise RuntimeError(message)
    return proc.stdout.rstrip("\n")


def store_keychain_token(user: str, service: str) -> None:
    eprint("Enter the Jenkins API token when prompted by Keychain.")
    proc = subprocess.run(
        ["security", "add-generic-password", "-a", user, "-s", service, "-U", "-w"],
    )
    if proc.returncode != 0:
        raise RuntimeError("failed to store token in Keychain")


def normalize_build_url(raw_url: str, build_ref: str) -> str:
    url = raw_url.rstrip("/")
    path = urlparse(url).path.rstrip("/")
    leaf = path.rsplit("/", 1)[-1] if path else ""
    if leaf in {"lastBuild", "lastSuccessfulBuild", "lastCompletedBuild"}:
        return url
    if leaf.isdigit():
        return url
    if build_ref:
        return f"{url}/{build_ref.strip('/')}"
    return url


def request(url: str, auth: Auth, context: ssl.SSLContext | None) -> tuple[int, bytes, str]:
    req = Request(
        url,
        headers={
            "Authorization": basic_auth_header(auth.user, auth.token),
            "Accept": "*/*",
        },
    )
    opener = build_opener()
    install_opener(opener)
    with urlopen(req, context=context) as resp:  # nosec - authenticated Jenkins read-only lookup
        return resp.status, resp.read(), resp.headers.get_content_type()


def basic_auth_header(user: str, token: str) -> str:
    import base64

    value = base64.b64encode(f"{user}:{token}".encode("utf-8")).decode("ascii")
    return f"Basic {value}"


def fetch_json(url: str, auth: Auth, context: ssl.SSLContext | None) -> Any:
    status, body, _ = request(url, auth, context)
    if status >= 400:
        raise RuntimeError(f"HTTP {status} for {url}")
    return json.loads(body.decode("utf-8"))


def fetch_text(url: str, auth: Auth, context: ssl.SSLContext | None) -> str:
    status, body, _ = request(url, auth, context)
    if status >= 400:
        raise RuntimeError(f"HTTP {status} for {url}")
    return body.decode("utf-8", errors="replace")


def safe_fetch_json(url: str, auth: Auth, context: ssl.SSLContext | None) -> dict[str, Any]:
    try:
        data = fetch_json(url, auth, context)
    except HTTPError as exc:
        return {"error": f"HTTP {exc.code}"}
    except URLError as exc:
        return {"error": str(exc.reason)}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    return data


def summarize_tests(test_report: dict[str, Any]) -> dict[str, Any]:
    summary = {
        "failCount": test_report.get("failCount"),
        "skipCount": test_report.get("skipCount"),
        "passCount": test_report.get("passCount"),
        "totalCount": test_report.get("totalCount"),
        "failingTests": [],
    }
    failing: list[dict[str, Any]] = []
    for suite in test_report.get("suites", []):
        for case in suite.get("cases", []):
            status = str(case.get("status", "")).upper()
            if status and status != "PASSED":
                failing.append(
                    {
                        "className": case.get("className"),
                        "name": case.get("name"),
                        "status": case.get("status"),
                        "errorDetails": case.get("errorDetails"),
                        "duration": case.get("duration"),
                    }
                )
    summary["failingTests"] = failing
    return summary


def tail_lines(text: str, limit: int) -> str:
    if limit <= 0:
        return text
    lines = text.splitlines()
    return "\n".join(lines[-limit:])


def main() -> int:
    args = parse_args()

    if args.command == "store-token":
        store_keychain_token(args.user, args.host)
        return 0

    if not args.user:
        raise SystemExit("Jenkins username is required (use --user or JENKINS_USER).")

    includes = {item.strip() for item in args.include.split(",") if item.strip()}
    base_url = normalize_build_url(args.build_url, args.build_ref)
    service = args.keychain_service or urlparse(args.build_url).hostname
    if not service:
        raise SystemExit("Could not determine a Keychain service name; pass --keychain-service.")

    auth = Auth(user=args.user, token=read_keychain_token(args.user, service))
    context = build_ssl_context(args)

    metadata_url = f"{base_url}/api/json?tree={METADATA_TREE}"
    result: dict[str, Any] = {"metadata": fetch_json(metadata_url, auth, context)}

    if "stages" in includes:
        result["stages"] = safe_fetch_json(f"{base_url}/wfapi/describe", auth, context)
    if "tests" in includes:
        report = safe_fetch_json(f"{base_url}/testReport/api/json?tree={TEST_TREE}", auth, context)
        result["tests"] = summarize_tests(report) if isinstance(report, dict) and "error" not in report else report
    if "console" in includes:
        result["console"] = tail_lines(fetch_text(f"{base_url}/consoleText", auth, context), args.console_lines)
    if "full-console" in includes:
        result["full-console"] = fetch_text(f"{base_url}/consoleText", auth, context)
    if "artifacts" in includes:
        result["artifacts"] = result["metadata"].get("artifacts", [])

    print(json.dumps(result, indent=args.indent, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
