#!/usr/bin/env python3
"""Manage per-user Bearer tokens for the ECFS read-only MCP server.

Tokens are stored hashed (SHA-256) in `/mnt/data/_ECFS_/mcp_tokens.json`
(mode 0600, override via `ECFS_MCP_TOKENS_PATH` or `--path`). Plaintext tokens
are printed once at creation time and never persisted.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.mcp_auth import create_token, default_tokens_path, list_tokens, revoke_token


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp_tokens.py",
        description="Create, list, and revoke per-user ECFS MCP Bearer tokens.",
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Override token store path (default: ECFS_MCP_TOKENS_PATH or /mnt/data/_ECFS_/mcp_tokens.json)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="Mint a new Bearer token (prints plaintext once)")
    p_create.add_argument("--label", required=True, help="Collaborator or client label (e.g. alice-external)")
    p_create.add_argument("--rpm", type=int, default=60, help="Requests per minute limit (default: 60)")
    p_create.add_argument(
        "--heavy-rpm",
        type=int,
        default=10,
        help="Heavy-tool requests per minute limit (default: 10)",
    )

    sub.add_parser("list", help="List token metadata (never prints hashes or secrets)")

    p_revoke = sub.add_parser("revoke", help="Disable an existing token immediately")
    p_revoke.add_argument("token_id", help="Token ID to revoke (e.g. tok_a1b2c3d4)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store_path = args.path or default_tokens_path()

    if args.command == "create":
        try:
            plaintext, record = create_token(
                store_path,
                label=args.label,
                rpm=args.rpm,
                heavy_rpm=args.heavy_rpm,
            )
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"token_id:   {record.token_id}")
        print(f"label:      {record.label}")
        print(f"rpm:        {record.rpm} (heavy: {record.heavy_rpm})")
        print(f"created_at: {record.created_at}")
        print(f"token:      {plaintext}")
        print("NOTE: Save this token now — only its SHA-256 digest was stored.", file=sys.stderr)
        return 0

    if args.command == "list":
        records = list_tokens(store_path)
        if not records:
            print(f"No tokens found in {store_path}")
            return 0
        header = f"{'TOKEN_ID':<14} {'ENABLED':<8} {'RPM':<5} {'HEAVY':<6} {'CREATED_AT':<22} LABEL"
        print(header)
        print("-" * len(header))
        for rec in records:
            status = "yes" if rec.enabled else "revoked"
            print(
                f"{rec.token_id:<14} {status:<8} {rec.rpm:<5} {rec.heavy_rpm:<6} "
                f"{rec.created_at:<22} {rec.label}"
            )
        return 0

    if args.command == "revoke":
        try:
            rec = revoke_token(args.token_id, store_path)
        except KeyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Revoked {rec.token_id} ({rec.label}) in {store_path}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
