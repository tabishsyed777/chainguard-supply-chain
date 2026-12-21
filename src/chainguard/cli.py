"""Command-line entry points: data, graph, events, demo, eval, adapter."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config


def _cmd_data(args: argparse.Namespace) -> int:
    from .data.provenance import build_provenance
    from .data.synthetic import generate_supply_chain, load_supply_chain, save_supply_chain
    from .data.trade import build_trade_links, fetch_us_imports, save_snapshot
    from .util import write_json

    base = config.seed_dir(args.seed)
    if (base / "meta.json").exists() and not args.force:
        ds = load_supply_chain(args.seed)
        print(f"Using existing dataset seed {args.seed} ({ds['meta']['counts']})")
    else:
        ds = generate_supply_chain(args.seed)
        save_supply_chain(ds)
        print(f"Generated synthetic layer seed {args.seed}: {ds['meta']['counts']}")
    countries = sorted({s["country_code"] for s in ds["suppliers"]})
    hs = sorted({p["hs_code"] for p in ds["parts"]})
    flows = fetch_us_imports(hs, countries, refresh=args.refresh_trade)
    save_snapshot(flows)
    links = build_trade_links(ds, flows)
    matched = sum(1 for l in links if l["bilateral_import_value_usd"] is not None)
    print(f"UN Comtrade: {len(flows['records'])} real US-import records "
          f"({flows.get('period')}), joined to {matched}/{len(links)} supplier-part links")
    prov = build_provenance(ds, flows)
    write_json(base / "provenance.json", prov)
    print(f"Provenance manifest -> {base / 'provenance.json'}")
    return 0


def _cmd_graph(args: argparse.Namespace) -> int:
    from .graph.store import build_graph_for_seed

    store = build_graph_for_seed(args.seed)
    print(json.dumps(store.stats(), indent=2))
    store.close()
    return 0


def _cmd_events(args: argparse.Namespace) -> int:
    from .data.events import EventFeed

    feed = EventFeed().fetch_live(limit=args.limit, save_snapshot=args.save)
    print(f"source={feed['source']} events={len(feed['events'])} errors={feed['errors']}")
    for ev in feed["events"][:args.limit]:
        print(f"- [{ev['source']}] {ev['title'][:110]}\n  {ev['url']}")
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    from .demo import run_demo

    payload = run_demo(seed=args.seed, live=args.live, scenario_id=args.scenario)
    event = payload["event"]
    sig = payload.get("signal") or {}
    impact = payload.get("impact") or {}
    print("=" * 78)
    print("ChainGuard demo:", event.get("mode"), "|", event.get("source"))
    if event.get("event"):
        print("Event:", event["event"].get("title"))
        print("URL  :", event["event"].get("url"))
    print("Signal:", sig.get("event_type"), f"severity={sig.get('severity')}",
          "ports=", sig.get("ports"), "countries=", sig.get("countries"),
          "conflicting=", sig.get("conflicting"))
    print("Impact:", len(impact.get("affected_orders", [])), "orders,",
          f"revenue at risk ${impact.get('revenue_at_risk', 0):,.0f}")
    sel = payload.get("selected_portfolio") or {}
    print("Plan  :", sel.get("strategy"), f"cost=${sel.get('total_cost', 0):,.0f}",
          f"lateness={sel.get('total_delay')}d", f"service={sel.get('service_score')}")
    print("Actions:", len(payload["actions"]), "| negotiations:",
          len(payload["negotiations"]), "| approvals:", len(payload["approvals"]))
    appr = payload.get("approved_po") or {}
    print("Approved PO:", appr.get("po_id"), appr.get("path"), f"${appr.get('amount', 0):,.0f}"
          if appr.get("amount") else "")
    print("Pending approval:", payload.get("pending_approval"))
    print("Audit verified:", payload.get("audit_verified"))
    print(f"Dashboard payload -> {config.DEMO_DIR / 'run.json'}")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from .eval.runner import run_eval

    seeds = config.EVAL_SEEDS[:args.seeds]
    report = run_eval(seeds=seeds, scenario_limit=args.scenarios)
    agg = report["aggregate"]
    print("=" * 78)
    print(f"ChainGuard evaluation over seeds {', '.join(map(str, seeds))}")
    print(f"  Agent total cost        ${agg['agent_cost']:,.0f}")
    print(f"  Always-expedite         ${agg['always_expedite_cost']:,.0f}  "
          f"(agent is {agg['cost_vs_always_pct']:+.1f}% vs this baseline)")
    print(f"  Rule-based              ${agg['rule_based_cost']:,.0f}  "
          f"(agent is {agg['cost_vs_rule_pct']:+.1f}% vs this baseline)")
    print(f"  Service level           agent {agg['agent_service']:.1%} | "
          f"always {agg['always_expedite_service']:.1%} | rule {agg['rule_based_service']:.1%}")
    print(f"  False-alarm handling    {agg['false_alarm_accuracy']:.1%}")
    print(f"  Impact accuracy         {agg['impact_accuracy']:.1%} "
          f"(Jaccard {agg['impact_jaccard']:.1%}, stock-out MAE {agg['stockout_mae_days']:.1f}d)")
    print(f"  Policy violations       {agg['policy_violations_total']} (target 0)")
    savings = agg.get("negotiation_savings_pct")
    print(f"  Negotiation savings     {savings:.1%} (${agg['negotiation_dollar_savings']:,.0f}, "
          f"{agg['negotiated_deals']} deals)" if savings is not None else "  Negotiation savings     n/a")
    print(f"  POs created             {agg['created_pos']} | audit valid: {agg['audit_ok']}")
    print(f"Report: {config.EVAL_DIR / 'report.md'}")
    return 0


def _cmd_adapter(args: argparse.Namespace) -> int:
    from .adapter.run import run_task
    from .adapter.tasks import list_tasks

    if args.list:
        for spec in list_tasks():
            print(f"{spec.name}: {spec.description}")
        return 0
    report = run_task(seed=args.seed, scenario_id=args.scenario)
    print(json.dumps(report.to_dict(), indent=2))
    return 0 if report.passed else 1


def _cmd_provenance(args: argparse.Namespace) -> int:
    from .util import read_json

    payload = read_json(config.seed_dir(args.seed) / "provenance.json")
    if not payload:
        print("No provenance manifest yet. Run: make data", file=sys.stderr)
        return 1
    print(json.dumps(payload, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="chainguard", description="Supply-chain disruption response agent")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("data", help="generate the synthetic layer and join real Comtrade flows")
    p.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    p.add_argument("--refresh-trade", action="store_true")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=_cmd_data)

    p = sub.add_parser("graph", help="build the SQLite/recursive-CTE supply-chain graph")
    p.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    p.set_defaults(func=_cmd_graph)

    p = sub.add_parser("events", help="fetch live GDELT/RSS events")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--save", action="store_true")
    p.set_defaults(func=_cmd_events)

    p = sub.add_parser("demo", help="run one event end-to-end and write the dashboard payload")
    p.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    p.add_argument("--live", action="store_true", help="use a real live news event")
    p.add_argument("--scenario", default=None)
    p.set_defaults(func=_cmd_demo)

    p = sub.add_parser("eval", help="run the 20-scenario benchmark against both baselines")
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--scenarios", type=int, default=None)
    p.set_defaults(func=_cmd_eval)

    p = sub.add_parser("adapter", help="list or run the registered disruption task")
    p.add_argument("action", nargs="?", default="run", choices=["run", "list"])
    p.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    p.add_argument("--scenario", default="SCN-01")
    p.set_defaults(func=_cmd_adapter)
    p.set_defaults(list=False)

    p = sub.add_parser("provenance", help="print the real/synthetic data manifest")
    p.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    p.set_defaults(func=_cmd_provenance)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "adapter" and args.action == "list":
        args.list = True
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
