"""Phase 4(C): service dependency graph, derived ONLY from observed trace
edges (combined_dependency_edges.csv). One graph per application
(online-boutique / sock-shop / train-ticket) since the graph topology is a
property of the application, not of an individual fault-injection case;
per-case/per-time_window request/latency/error provenance already lives in
combined_dependency_edges.csv and is preserved in each edge's attributes
here as aggregates, not discarded.

Self-loop edges (source_service == destination_service) are intra-service
parent/child spans, not network calls (see normalize_schemas.py) - kept but
flagged is_self_loop, not silently dropped, not presented as a dependency.

Writes, per application: reports/dependency_graph_<app>.json and
reports/dependency_graph_<app>.graphml, plus
reports/dependency_graph_summary.md.
"""
from __future__ import annotations

import json
from xml.sax.saxutils import escape

import pandas as pd

import common


def build_graph_for_app(edges_df: pd.DataFrame, app: str) -> dict:
    sub = edges_df[edges_df["application"] == app] if "application" in edges_df.columns else edges_df
    if sub.empty:
        return {"nodes": [], "edges": []}

    agg = sub.groupby(["source_service", "destination_service"], as_index=False).agg(
        total_requests=("request_count", "sum"),
        total_errors=("error_count", "sum"),
        mean_latency_ms=("mean_latency_ms", "mean"),
        max_latency_ms=("max_latency_ms", "max"),
        num_cases_observed=("combined_case_id", "nunique"),
    )
    agg["is_self_loop"] = agg["source_service"] == agg["destination_service"]
    agg["error_rate"] = (agg["total_errors"] / agg["total_requests"]).round(4)

    nodes = sorted(set(agg["source_service"]) | set(agg["destination_service"]))
    edges = agg.to_dict(orient="records")
    return {"application": app, "nodes": nodes, "edges": edges}


def write_graphml(graph: dict, path: str):
    nodes = graph["nodes"]
    edges = graph["edges"]
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '  <key id="d_requests" for="edge" attr.name="total_requests" attr.type="long"/>',
        '  <key id="d_errors" for="edge" attr.name="total_errors" attr.type="long"/>',
        '  <key id="d_errrate" for="edge" attr.name="error_rate" attr.type="double"/>',
        '  <key id="d_latency" for="edge" attr.name="mean_latency_ms" attr.type="double"/>',
        '  <key id="d_selfloop" for="edge" attr.name="is_self_loop" attr.type="boolean"/>',
        '  <key id="d_ncases" for="edge" attr.name="num_cases_observed" attr.type="long"/>',
        f'  <graph id="{escape(graph.get("application","graph"))}" edgedefault="directed">',
    ]
    node_id = {n: f"n{i}" for i, n in enumerate(nodes)}
    for n in nodes:
        lines.append(f'    <node id="{node_id[n]}"><data key="label">{escape(n)}</data></node>')
    for i, e in enumerate(edges):
        src, dst = node_id[e["source_service"]], node_id[e["destination_service"]]
        lines.append(
            f'    <edge id="e{i}" source="{src}" target="{dst}">'
            f'<data key="d_requests">{int(e["total_requests"])}</data>'
            f'<data key="d_errors">{int(e["total_errors"])}</data>'
            f'<data key="d_errrate">{e["error_rate"] if pd.notna(e["error_rate"]) else 0}</data>'
            f'<data key="d_latency">{round(e["mean_latency_ms"], 3) if pd.notna(e["mean_latency_ms"]) else 0}</data>'
            f'<data key="d_selfloop">{str(bool(e["is_self_loop"])).lower()}</data>'
            f'<data key="d_ncases">{int(e["num_cases_observed"])}</data>'
            f'</edge>'
        )
    lines.append("  </graph>")
    lines.append("</graphml>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    edges_df = pd.read_csv(f"{common.COMBINED_DIR}/combined_dependency_edges.csv", low_memory=False)
    case_to_app = pd.read_csv(f"{common.COMBINED_DIR}/combined_labels.csv", usecols=["combined_case_id", "application"])
    edges_df = edges_df.merge(case_to_app, on="combined_case_id", how="left")

    md_lines = ["# Service Dependency Graph Summary\n",
                 "Derived exclusively from observed trace parent/child span relationships "
                 "(combined_dependency_edges.csv). An edge here is an OBSERVED call, not a "
                 "configured or assumed one; a dependency edge existing is not evidence of "
                 "causality for any particular incident - that inference belongs to RCA, not "
                 "to this graph.\n"]

    for app in sorted(edges_df["application"].dropna().unique()):
        graph = build_graph_for_app(edges_df, app)
        safe_app = app.replace(" ", "_")
        common.write_json(f"{common.REPORTS_DIR}/dependency_graph_{safe_app}.json", graph)
        write_graphml(graph, f"{common.REPORTS_DIR}/dependency_graph_{safe_app}.graphml")

        n_edges = len(graph["edges"])
        n_self = sum(1 for e in graph["edges"] if e["is_self_loop"])
        n_cross = n_edges - n_self
        md_lines.append(f"## {app}")
        md_lines.append(f"- Nodes (services observed in traces): {len(graph['nodes'])}")
        md_lines.append(f"- Edges total: {n_edges}  (cross-service: {n_cross}, intra-service self-loops: {n_self})")
        if graph["edges"]:
            top = sorted(graph["edges"], key=lambda e: -e["total_requests"])[:5]
            md_lines.append("- Top 5 edges by observed request volume:")
            for e in top:
                md_lines.append(
                    f"  - `{e['source_service']} -> {e['destination_service']}`: "
                    f"{int(e['total_requests'])} requests, error_rate={e['error_rate']}, "
                    f"mean_latency_ms={round(e['mean_latency_ms'],2) if pd.notna(e['mean_latency_ms']) else 'n/a'}"
                )
        md_lines.append("")

    with open(f"{common.REPORTS_DIR}/dependency_graph_summary.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))
    print("Wrote dependency_graph_<app>.json/.graphml and dependency_graph_summary.md")


if __name__ == "__main__":
    main()
