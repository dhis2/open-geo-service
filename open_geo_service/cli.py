"""Command-line entry point: set up an instance, run it with uvicorn, or export and apply its manifest."""

from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import uvicorn

import open_geo_service.startup  # noqa: F401  # pyright: ignore[reportUnusedImport]

if TYPE_CHECKING:
    from open_geo_service.instance_manifest.instance import Instance

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 9000

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> None:
    """Start the server, or run the subcommand named in *argv* (the command line by default).

    With no subcommand it serves, as it always has, so a container's command needs no change.
    """
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    if args.command in (None, "serve"):
        serve()
    else:
        sys.exit(args.run(args))


def serve() -> None:
    """Start the Open Geo Service server.

    Host, port and trusted proxy addresses come from HOST, PORT and FORWARDED_ALLOW_IPS,
    defaulting to 0.0.0.0:9000 and uvicorn's own 127.0.0.1. ROOT_PATH is read by the app
    itself (`create_service`), so it applies under every launcher, not only this one.

    `startup` is imported above, before the environment is read, because uvicorn builds its
    config from the process environment as `run()` is called, earlier than the app import that
    loads `.env` for everything else. Without it, `FORWARDED_ALLOW_IPS` in `.env` is silently
    ignored. `load_dotenv` does not overwrite variables already set, so compose and the shell
    still win over the file.
    """
    host = os.environ.get("HOST", DEFAULT_HOST)
    port = int(os.environ.get("PORT", DEFAULT_PORT))
    forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS")
    # Here rather than at import, so an app embedding GeoService configures logging itself.
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    _warn_if_open_to_the_network(host)

    uvicorn.run(
        "open_geo_service.main:service",
        host=host,
        port=port,
        forwarded_allow_ips=forwarded_allow_ips,
    )


def _warn_if_open_to_the_network(host: str) -> None:
    """Say so when other computers can reach a server that checks no credential."""
    from open_geo_service.auth.tokens import authentication_on

    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if not local and not authentication_on():
        logger.warning(
            "Authentication is off, and anyone who can reach this computer on the network can use and change "
            "this instance. Set HOST=127.0.0.1 to keep it to this computer (in Docker, publish the port as "
            "127.0.0.1:9000:9000 instead), or turn on authentication: "
            "https://open-geo-service.dhis2.org/security/authentication/"
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="geoservice", description="Set up and run Open Geo Service, or copy an instance's setup."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="Start the server (the default).")
    init = commands.add_parser("init", help="Write a new instance's files in this folder, leaving existing ones alone.")
    init.set_defaults(run=_init)
    address = argparse.ArgumentParser(add_help=False)
    address.add_argument(
        "--url",
        help="The instance's address (default: GEOSERVICE_BASE_URL, else http://127.0.0.1:$PORT). "
        "An operator's token is read from GEOSERVICE_TOKEN.",
    )
    export = commands.add_parser(
        "export",
        parents=[address],
        help="Write the instance's manifest: its datasets, feature collections, access, schedules and pipelines.",
    )
    export.add_argument("-o", "--output", type=Path, help="The file to write (default: standard output).")
    export.set_defaults(run=_export)
    apply = commands.add_parser(
        "apply", parents=[address], help="Make a running writer hold and run what a manifest lists."
    )
    apply.add_argument("manifest", type=Path, help="The manifest file, as export writes it.")
    apply.add_argument("--dry-run", action="store_true", help="Only say what would change.")
    apply.set_defaults(run=_apply)
    return parser


def _init(args: argparse.Namespace) -> int:
    from open_geo_service.instance_init import write_instance_files

    try:
        write_instance_files(Path.cwd(), report=print)
    except (OSError, UnicodeError) as exc:
        print(f"geoservice init: {exc}", file=sys.stderr)
        return 1
    print("\nThe extent in geoservice.yaml is Sierra Leone, as an example. Change it to cover your own area.")
    print("Start the instance with: uv run geoservice serve")
    return 0


def _instance(args: argparse.Namespace) -> Instance:
    from open_geo_service.instance_manifest.instance import Instance, default_address

    return Instance(args.url or default_address(), token=os.environ.get("GEOSERVICE_TOKEN") or None)


def _export(args: argparse.Namespace) -> int:
    from pydantic import ValidationError

    from open_geo_service.instance_manifest.export import export
    from open_geo_service.instance_manifest.instance import InstanceError
    from open_geo_service.instance_manifest.manifest import dump

    try:
        with _instance(args) as instance:
            text = dump(export(instance, report=lambda line: print(line, file=sys.stderr)))
    except (InstanceError, ValidationError) as exc:
        print(f"geoservice export: {exc}", file=sys.stderr)
        return 1
    if args.output is None:
        sys.stdout.write(text)
        return 0
    try:
        args.output.write_text(text, encoding="utf-8")
    except OSError as exc:
        print(f"geoservice export: {exc}", file=sys.stderr)
        return 1
    return 0


def _apply(args: argparse.Namespace) -> int:
    from pydantic import ValidationError

    from open_geo_service.instance_manifest.apply import apply
    from open_geo_service.instance_manifest.instance import InstanceError
    from open_geo_service.instance_manifest.manifest import read

    try:
        manifest = read(args.manifest)
    except (OSError, ValueError, ValidationError) as exc:
        print(f"geoservice apply: {args.manifest} is not a manifest: {exc}", file=sys.stderr)
        return 2
    try:
        with _instance(args) as instance:
            # Before anything changes: the address may come from a .env that names a production instance.
            print(f"{'Comparing' if args.dry_run else 'Applying'} {args.manifest} to {instance.address}", flush=True)
            failed = apply(manifest, instance, dry_run=args.dry_run, report=lambda line: print(line, flush=True))
    except InstanceError as exc:
        print(f"geoservice apply: {exc}", file=sys.stderr)
        return 1
    for failure in failed:
        print(f"Failed: {failure}", file=sys.stderr)
    return 1 if failed else 0
