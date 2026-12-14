"""Identify private research dependencies without opening SQLite or following recorded paths."""
from collections import defaultdict
import hashlib
import os
from pathlib import Path
import re
import stat
from typing import NamedTuple

from .backup import VERSION as SQLITE_BACKUP_VERSION
from .research import ENGINE_VERSION
from .research_history import strict_json_value


SHA = re.compile(r"[0-9a-f]{64}")
RUN = re.compile(r"[0-9a-f]{32}")
MAX_JSON = 8 * 1024 * 1024
MAX_REFS = 100_000


def objects(document):
    pending = [document]
    while pending:
        obj = pending.pop()
        if isinstance(obj, list):
            pending.extend(obj)
        elif isinstance(obj, dict):
            yield obj
            pending.extend(value for value in obj.values() if isinstance(value, (list, dict)))


def bundle_requirements(document):
    ids = {"source_id": set(), "dataset_id": set()}
    for obj in objects(document):
        for key in ids:
            if isinstance(obj.get(key), str):
                ids[key].add(obj[key])
    requirements = {k + "s": sorted(v) for k, v in ids.items()}
    config = document.get("configuration")
    analysis = config.get("analysis") if isinstance(config, dict) else None
    if isinstance(analysis, dict) and analysis.get("mode") == "semantic":
        requirements["model"] = {"id": analysis.get("model"), "revision": analysis.get("revision")}
    return requirements


class Reference(NamedTuple):
    field: str
    digest: str | None = None
    expected: str | None = None
    run: str | None = None
    declared: str | None = None


def references(document, owner, root_name=None):
    """Keep distinct hash assertions, with local expected names for known contracts."""
    seen = set()
    for ref in _declared_references(document, owner, root_name):
        if ref not in seen:
            seen.add(ref)
            yield ref


def valid_digest(value):
    return value if isinstance(value, str) and SHA.fullmatch(value) else None


def _declared_references(document, owner, root_name):
    is_report = owner.name == "report.json"
    retrieval = owner.name == "retrieval_manifest.json" or owner.match("retrieval-*.json")
    schema = document.get("schema_version") if isinstance(document, dict) else None
    relative_evidence = schema in ("market-reference-1.0", "financial-unit-evidence-1.0",
                                   "market-calendar-1", "market-gap-evidence-1")
    graph_manifest = owner.name == "manifest.json" and (owner.parent.name or root_name) == "data"
    if owner.name == "manifest.json" and isinstance(document, dict) and document.get("schema_version") == SQLITE_BACKUP_VERSION:
        sha = document.get("sha256")
        digest = valid_digest(sha)
        yield Reference("sha256", digest, str(owner.parent / "database.sqlite"))
        return
    if owner.name == "model-provenance.json" and isinstance(document, dict) and isinstance(document.get("files"), dict):
        for name, item in document["files"].items():
            sha = valid_digest(item.get("sha256")) if isinstance(item, dict) else None
            yield Reference("sha256", sha, str(owner.parent / "snapshot" / name))
        return
    fixed_files = {}
    if is_report and isinstance(document, dict):
        for key, filename in (("research_facts", "research-facts.json"), ("research_alerts", "alerts.json")):
            if isinstance(document.get(key), dict):
                fixed_files[id(document[key])] = filename
        quality = document.get("quality")
        parents = quality.get("revision_parent_evidence") if isinstance(quality, dict) else None
        if parents is not None and not (isinstance(parents, dict) and isinstance(parents.get("snapshots"), list)):
            yield Reference("target_snapshot_sha256")
        elif parents is not None:
            for digest in parents["snapshots"]:
                if valid_digest(digest):
                    expected = owner.parent / "revision_parents" / f"{digest}.json"
                    yield Reference("target_snapshot_sha256", digest, str(expected))
                else:
                    yield Reference("target_snapshot_sha256")
    if isinstance(document, dict):
        if owner.name == "latest.json" and "run" in document and "report_sha256" not in document:
            run = document["run"]
            yield Reference("report_sha256", run=run if isinstance(run, str) else None)
        for key in ("inputs", "excluded_inputs"):
            rows = document.get(key)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and "run" in row and "report_sha256" not in row:
                        run = row["run"]
                        yield Reference("report_sha256", run=run if isinstance(run, str) else None)
    for obj in objects(document):
        for field, value in obj.items():
            if field in ("raw_file_sha256", "input_sha256") and isinstance(value, dict):
                for side in (("input", "reference") if field == "raw_file_sha256" else value):
                    yield Reference(f"{field}.{side}", valid_digest(value.get(side)))
                continue
            if field == "receipt_path" and not isinstance(value, str):
                yield Reference(field)
            if field == "receipt_path" and isinstance(value, str):
                match = re.fullmatch(r"receipts/([0-9a-f]{64})\.json", value)
                yield Reference(field, match[1] if match else None, str(owner.parent / value), declared=value)
            if field in ("path", "snapshot_path", "revision_path"):
                hash_key = "raw_sha256" if field == "snapshot_path" else "sha256"
                if not isinstance(value, str) or hash_key not in obj:
                    yield Reference(field, declared=value if isinstance(value, str) else None)
            if field != "sha256" and not field.endswith("_sha256"):
                continue
            expected = declared = None
            run = None
            # None permits content-only matching. An empty path cannot match a scanned file.
            if field == "captured_sha256" and retrieval:
                expected = str(owner.parent / obj["path"]) if isinstance(obj.get("path"), str) else ""
            if field == "raw_sha256" and ("snapshot_path" in obj or obj.get("schema_version") == "market-prices-1.0"):
                expected = ""
            if field == "sha256" and (retrieval or relative_evidence or graph_manifest or "revision_path" in obj or "path" in obj):
                expected = ""
            if field == "raw_sha256" and isinstance(obj.get("snapshot_path"), str):
                declared = obj["snapshot_path"]
                root = owner.parent
                if not owner.match("latest-*.json") and (root.name or root_name) == "receipts":
                    root = root.parent if root.name else Path("..")
                expected = str(root / declared)
            if field == "report_sha256" and isinstance(obj.get("run"), str):
                run = obj["run"]
                if obj is document and owner.name == "latest.json" and RUN.fullmatch(run):
                    expected = str(owner.parent / run / "report.json")
            if field == "sha256" and isinstance(obj.get("revision_path"), str):
                expected = str(owner.parent / obj["revision_path"])
            if is_report:
                fixed = {"graph_db_sha256": "graph.db", "manifest_sha256": "data/manifest.json"}
                if field in fixed:
                    expected = str(owner.parent / fixed[field])
            if field == "sha256" and isinstance(document, list) and obj.get("id") == 11633:
                expected = str(owner.parent / "11633.response")
            elif field == "sha256" and id(obj) in fixed_files:
                expected = str(owner.parent / fixed_files[id(obj)])
            elif field == "sha256" and isinstance(obj.get("path"), str) and "revision_path" not in obj:
                if graph_manifest:
                    if owner.parent.name:
                        expected = str(owner.parent.parent / obj["path"])
                    elif obj["path"].startswith("data/"):
                        expected = obj["path"].removeprefix("data/")
                elif retrieval or relative_evidence:
                    expected = str(owner.parent / obj["path"])
                elif is_report and obj["path"] in ("research-facts.json", "alerts.json"):
                    expected = str(owner.parent / obj["path"])
                else:
                    expected = None
                    declared = obj["path"]
            digest = valid_digest(value)
            yield Reference(field, digest, expected, run, declared)


class ArchivePlan:
    def __init__(self, byte_budget, root_name):
        self.root_name = root_name
        self.remaining = byte_budget
        self.hashes = {}
        self.refs = {}
        self.bundles = {}
        self.requirements = {}
        self.uninspected = []
        self.ref_count = 0

    def skip(self, path, reason):
        self.uninspected.append({"path": str(path), "reason": reason})

    def inspect(self, parent_fd, name, path, info):
        if info.st_size > self.remaining:
            self.skip(path, "content_budget")
            return
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=parent_fd), "rb") as source:
            def unchanged():
                now = os.fstat(source.fileno())
                return (stat.S_ISREG(now.st_mode) and os.path.samestat(now, info)
                        and now.st_mtime_ns == info.st_mtime_ns and now.st_size == info.st_size)

            if not unchanged():
                self.skip(path, "changed_during_scan")
                return
            digest = hashlib.sha256()
            is_json = True if path.suffix.lower() == ".json" else None
            data = bytearray() if info.st_size <= MAX_JSON else None
            left = info.st_size
            while left:
                chunk = source.read(min(left, 1024 * 1024))
                if not chunk:
                    break
                if is_json is None:
                    prefix = chunk.removeprefix(b"\xef\xbb\xbf") if left == info.st_size else chunk
                    prefix = prefix.lstrip()
                    if prefix:
                        is_json = prefix.startswith((b"{", b"["))
                        if not is_json:
                            data = None
                self.remaining -= len(chunk)
                left -= len(chunk)
                digest.update(chunk)
                if data is not None:
                    data.extend(chunk)
            if left or not unchanged():
                self.skip(path, "changed_during_scan")
                return
        self.hashes[str(path)] = digest.hexdigest()
        if data is None:
            if is_json:
                self.skip(path, "json_size_budget")
            return
        if not is_json:
            return
        try:
            document = strict_json_value(data)
        except (ValueError, RecursionError):
            self.skip(path, "invalid_json")
            return
        if path.name == "report.json":
            run = path.parent.name or self.root_name
            recognized = isinstance(document, dict) and document.get("engine") == ENGINE_VERSION
            if recognized and RUN.fullmatch(run) and document.get("run") == run and document.get("status") == "complete":
                self.bundles[str(path)] = document["run"]
                self.requirements[str(path)] = bundle_requirements(document)
            elif recognized or RUN.fullmatch(run):
                self.skip(path, "unknown_bundle")
        for ref in references(document, path, self.root_name):
            self.ref_count += 1
            if self.ref_count > MAX_REFS:
                raise ValueError("archive reference limit exceeded")
            self.refs.setdefault(str(path), []).append(ref)

    def _indexed_references(self):
        locations = {}
        for owner, refs in self.refs.items():
            if Path(owner).name != "report.json":
                continue
            folder = Path(owner).parent
            for ref in refs:
                if ref.digest and ref.expected in (str(folder / "revision_parents" / f"{ref.digest}.json"),
                                                   str(folder / "revisions" / f"{ref.digest}.json")):
                    locations[folder, ref.digest] = ref.expected
        for owner, refs in self.refs.items():
            folder = Path(owner).parent
            if folder.name == "revisions" and SHA.fullmatch(Path(owner).stem):
                folder = folder.parent
            if Path(owner).match("data/stocks/*/graph.json"):
                folder = folder.parents[2]
            indexed = {}
            for ref in refs:
                path = locations.get((folder, ref.digest))
                if ref.expected is None and ref.declared is None:
                    if ref.field == "target_snapshot_sha256":
                        ref = ref._replace(expected=path or "")
                    elif path and ref.field in {"sha256", "snapshot_sha256", "input_snapshot_sha256"}:
                        ref = ref._replace(expected=path)
                indexed[ref] = None
            yield owner, indexed

    def finish(self):
        wanted = {ref.digest for refs in self.refs.values() for ref in refs if ref.digest}
        content = defaultdict(list)
        reports = defaultdict(list)
        for path, digest in self.hashes.items():
            if digest in wanted:
                content[digest].append(path)
            if path in self.bundles:
                reports[(self.bundles[path], digest)].append(path)
        references_by_owner, incoming = {}, defaultdict(set)
        matched_report_links = 0
        for owner, refs in self._indexed_references():
            resolved = []
            for field, digest, expected, run, declared in refs:
                record = {"field": field, "sha256": digest}
                matched = digest in content
                if declared is not None:
                    record["declared_path"] = declared
                if expected is not None:
                    record["expected_path"] = expected
                    matched = digest is not None and self.hashes.get(expected) == digest
                if field == "report_sha256":
                    record["run"] = run
                    targets = reports.get((run, digest), [])
                    if expected is not None:
                        targets = [expected] if expected in targets else []
                    matched = bool(targets)
                    matched_report_links += len(targets)
                    if matched_report_links > MAX_REFS:
                        raise ValueError("archive link limit exceeded")
                    for target in targets:
                        incoming[target].add(owner)
                record["status"] = "matched_bytes" if matched else "unresolved"
                resolved.append(record)
            references_by_owner[owner] = resolved
        return {"mode": "dry_run", "originals": "retain_all",
                "bundle_copies": [{"directory": str(Path(p).parent), "report": p,
                                   "referenced_by": sorted(incoming[p])} for p in sorted(self.bundles)],
                "bundle_requirements": self.requirements,
                "references": references_by_owner, "content_paths": dict(content),
                "uninspected": self.uninspected}
