"""Run feedback actions on a durable, explicitly configured local agent host."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from company_wiki import runtime_feedback

from .coordinator import settle
from .diagnostics import run_background
from .host import process_host, read_hosts
from .host_paths import host_path
from .intake import drain, wake
from .native_host import LocalHost as LocalHost, RECOVERY_OWNERS_ENV as RECOVERY_OWNERS_ENV, valid_action_key
from .observations import read_batch, unique_fields
from .recovery_receipts import save_recovery, save_recovery_error


def _recover_command(args) -> dict:
    discovery = args.hosts or args.config.with_name("hosts.json")
    if not args.sidecar and (args.hosts or host_path(discovery).is_file()):
        return drain(args.config.resolve(), discovery.resolve(), owner=args.owner, wait_seconds=args.wait_seconds,
                     save_result=args.save_result)
    try:
        registry = read_hosts(host_path(args.hosts)) if args.sidecar else None
        host = LocalHost(args.config, recovery_owners=args.owner, host_registry=registry)
        outcome = {"woken": host.recover(owners=args.owner)}
        if args.sidecar:
            outcome["feedback"] = settle(read_batch(args.sidecar), process_host(registry, local=host),
                                         args.wait_seconds)
    except Exception as exc:
        if args.save_result:
            save_recovery_error(args.config, exc)
        raise
    if args.save_result:
        save_recovery(args.config, outcome)
    return outcome


@runtime_feedback.entry("feedback-host", local_only=True, quiet_success=True)
def main(argv=None):
    parser = runtime_feedback.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("rpc")
    recovery = sub.add_parser("recover", help="Recover native results and resume configured sidecars")
    recovery.add_argument("--hosts", type=Path)
    recovery.add_argument("--sidecar", type=Path, action="append", default=[])
    recovery.add_argument("--wait-seconds", type=int, default=0)
    recovery.add_argument("--save-result", action="store_true", help="retain the last result beside the settings")
    recovery.add_argument("--owner", action="append", help="limit inbox collection to these owners")
    sub.add_parser("work").add_argument("action_id")
    sub.add_parser("owner-command").add_argument("action_id")
    sub.add_parser("retry-unstarted", help="retry one proved, unstarted legacy Codex action").add_argument("action_id")
    args = parser.parse_args(argv)
    if args.mode == "retry-unstarted" and not valid_action_key(args.action_id):
        parser.error("invalid action ID")
    if args.mode == "recover":
        if args.wait_seconds < 0 or (args.sidecar and not args.hosts):
            parser.error("recovery sidecars require --hosts and a nonnegative wait")
        runtime_feedback.checkpoint("recover", input_path=args.config)
        outcome = _recover_command(args)
        if sys.stdout is not None:
            print(json.dumps(outcome))
        return 0
    host = LocalHost(args.config)
    if args.mode == "work":
        host.work(args.action_id, notify_completed=wake)
    elif args.mode == "owner-command":
        host.run_owner_command(args.action_id)
    elif args.mode == "retry-unstarted":
        result = host.retry_unstarted(args.action_id)
        print(json.dumps(result, ensure_ascii=True))
        return int(result["state"] not in ("pending", "running", "done"))
    else:
        print(json.dumps(host.handle(json.load(sys.stdin, object_pairs_hook=unique_fields)), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(run_background(main))
