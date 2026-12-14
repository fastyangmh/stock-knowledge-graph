"""CLI: python -m local.pipeline init|import|similarity|export|all|validate"""
import argparse
import json
import stat
from collections import Counter
from pathlib import Path
from .core import DEFAULT_DB, ROOT, connect, init_db, import_payload, now
from .similarity import compute
from .semantic import compute_semantic, DEFAULT_MODEL
from .export_json import export, validate_graph
from .universe import load_universe
from .safety import guarded_private_path
from .combined_universe import load_combined_universe


def require_active_stocks(payload, universe):
    stocks = payload.get("stocks")
    if not stocks:
        raise ValueError("empty stock input for preview")
    counts = Counter(stock["stock_id"] for stock in stocks)
    if any(counts[sid] > 1 for sid in universe):
        raise ValueError("duplicate active stocks in preview input")
    if universe - counts.keys():
        raise ValueError("missing active stocks in preview input")


def preview_paths(output, database):
    # A missing component before ".." can hide a later symlink from is_symlink().
    for part in (output, *output.parents):
        if part.name == ".." and not part.parent.is_dir():
            raise ValueError("preview output cannot backtrack through a missing directory")
    output = guarded_private_path(output)
    database = database.resolve()
    if database.is_relative_to(output):
        raise ValueError("preview database must be outside the preview directory")
    if database.is_relative_to((ROOT / "data").resolve()):
        raise ValueError("preview database must not be in public data/")
    for suffix in ("", "-wal", "-shm", "-journal"):
        path = database.with_name(database.name + suffix)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("expected regular SQLite files for preview")
        if info.st_nlink != 1:
            raise ValueError("preview database files cannot share a hard link")
    return output, database


def main(argv=None):
    parser=argparse.ArgumentParser(description="Local stock knowledge graph pipeline")
    parser.add_argument("command",choices=["init","import","similarity","semantic","export","all","validate"])
    parser.add_argument("--db",type=Path,default=DEFAULT_DB)
    parser.add_argument("--input",type=Path)
    parser.add_argument("--output",type=Path,default=ROOT/"data")
    parser.add_argument("--top-k",type=int,default=10)
    parser.add_argument("--threshold",type=float,default=None)
    parser.add_argument("--model",default=DEFAULT_MODEL,help="Sentence Transformers model ID")
    parser.add_argument("--revision",default=None,help="Pin model revision / commit SHA for reproducibility")
    parser.add_argument("--batch-size",type=int,default=32)
    parser.add_argument("--universe",type=Path,help="Point-in-time TW50 membership CSV")
    parser.add_argument("--etf-holdings",type=Path,help="Optional same-day 009816 holdings; union with --universe")
    parser.add_argument("--universe-source",help="HTTPS provenance URL of TW50 membership file")
    parser.add_argument("--require-input-coverage", action="store_true",
                        help="Require this input to cover the active universe before import")
    parser.add_argument("--as-of",help="Membership date YYYY-MM-DD (defaults to today)")
    parser.add_argument("--lifecycle",action="store_true",help="Prune published graph without deleting SQLite history")
    parser.add_argument("--semantic",action="store_true",help="Use sentence-transformers for all command")
    parser.add_argument("--lookback-days",type=int,default=None,help="Optional active semantic document window")
    parser.add_argument("--max-pairs",type=int,default=2_000_000,help="Fail before an excessive exact pair scan")
    args=parser.parse_args(argv)
    if args.require_input_coverage:
        if args.command != "all" or not args.input or not args.universe:
            parser.error("--require-input-coverage requires all, --input and --universe")
        args.output, args.db = preview_paths(args.output, args.db)
    if args.command=="validate":
        from .validate_release import validate_data_dir
        count=validate_data_dir(args.output)
        print("Validated",count,"stock graphs")
        return
    if args.etf_holdings and not (args.universe and args.as_of and args.universe_source):
        parser.error("--etf-holdings requires --universe, --as-of and --universe-source")
    if args.etf_holdings and args.command not in ("import","all","export"):
        parser.error("--etf-holdings is supported for import, all and export")
    combined = (load_combined_universe(args.universe,args.etf_holdings,args.as_of,args.universe_source)
                if args.etf_holdings else None)
    universe = combined.stock_ids if combined else None
    with connect(args.db) as conn:
        init_db(conn)
        run=conn.execute("INSERT INTO pipeline_runs(started_at,status) VALUES(?,?)",(now(),"running")).lastrowid
        conn.commit()
        try:
            if args.command in ("import","all"):
                source = args.input or ROOT / "local" / "sample_data.json"
                payload = json.loads(source.read_text(encoding="utf-8"))
                if args.require_input_coverage and not combined:
                    universe = load_universe(args.universe, args.as_of)
                    require_active_stocks(payload, universe)
                import_payload(conn,combined.annotate_payload(payload) if combined else payload)
            if args.command in ("similarity","all","semantic"):
                if args.command=="semantic" or (args.command=="all" and args.semantic):
                    threshold = 0.65 if args.threshold is None else args.threshold
                    print("Semantic:",compute_semantic(conn,args.model,args.top_k,threshold,args.batch_size,revision=args.revision,lookback_days=args.lookback_days,max_pairs=args.max_pairs))
                else:
                    print("Similarity:",compute(conn,args.top_k,0.15 if args.threshold is None else args.threshold))
            if args.command in ("export","all"):
                if universe is None and args.universe:
                    universe = load_universe(args.universe, args.as_of)
                if combined:
                    combined.annotate_nodes(conn)
                print("Exported",len(export(conn,args.output,universe=universe,lifecycle=args.lifecycle)["stocks"]),"stocks")
            conn.execute("UPDATE pipeline_runs SET finished_at=?,status=? WHERE run_id=?",(now(),"success",run))
            conn.commit()
        except Exception as e:
            conn.rollback()
            conn.execute("UPDATE pipeline_runs SET finished_at=?,status=?,details=? WHERE run_id=?",(now(),"failed",str(e),run))
            conn.commit()
            raise

if __name__=="__main__":
    main()
