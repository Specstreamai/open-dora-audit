#!/usr/bin/env python3
"""Open DORA audit: fourth party subprocessors, GLEIF LEI status and concentration risk.

Standard library only. Give it the domains of your ICT third party providers and it:

1. maps the subprocessors each provider publishes (SpecStream's free DORA check, no key),
2. checks every LEI it finds against the GLEIF public API (free, no key),
3. scores fourth party concentration and LEI health,
4. writes dora-audit/report.md, b05_01_providers.csv, b05_02_subcontractors.csv and results.json.

Regulation: DORA is Regulation (EU) 2022/2554. The Register of Information templates
B_05.01 and B_05.02 come from Commission Implementing Regulation (EU) 2024/2956.

Usage:
    python3 dora_audit.py stripe.com datadoghq.com notion.so
    python3 dora_audit.py --file vendors.txt --out dora-audit
    python3 dora_audit.py --offline-sample
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable

API_BASE = os.environ.get("SPECSTREAM_API_BASE", "https://api.specstream.ai")
GLEIF_BASE = "https://api.gleif.org/api/v1/lei-records"
USER_AGENT = "open-dora-audit/1.0 (+https://github.com/Specstreamai/open-dora-audit)"
FREE_CHECK_MAX = 25
GLEIF_PAGE = 200
RENEWAL_WATCH_DAYS = 60

# GLEIF registration statuses. ISSUED and PENDING_* are live; the rest no longer back a valid LEI.
LEI_LAPSED = {"LAPSED"}
LEI_INVALID = {"RETIRED", "ANNULLED", "DUPLICATE", "MERGED", "TRANSFERRED_AWAY"}
LEI_OK = {"ISSUED", "PENDING_TRANSFER", "PENDING_ARCHIVAL"}

B0501_COLUMNS = [
    "provider_domain",
    "provider_legal_name",
    "provider_lei",
    "provider_lei_status",
    "provider_country",
    "ultimate_parent_lei",
    "subprocessors_count",
    "subprocessors_with_lei",
]
B0502_COLUMNS = [
    "provider_domain",
    "provider_legal_name",
    "provider_lei",
    "subcontracting_rank",
    "subprocessor_name",
    "subprocessor_domain",
    "subprocessor_lei",
    "subprocessor_lei_status",
    "ultimate_parent_lei",
    "processing_countries",
    "service_scope",
    "source_url",
    "last_verified_utc",
]

UPGRADE_NOTE = (
    "**Keep this register current:** SpecStream Continuous Subprocessor Monitor watches your vendors' "
    "subprocessor lists every week and alerts on each change ($299 a month per vendor, "
    "https://specstream.ai/dora-api), or order a done for you 100 vendor DORA register ($1,499, "
    "https://buy.stripe.com/6oU5kv8jx9U74DebMubAs0j)."
)

_DOMAIN_RE = re.compile(r"^(?=.{3,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_LEI_RE = re.compile(r"^[A-Z0-9]{18}[0-9]{2}$")


# ---------------------------------------------------------------- inputs


def normalize_domain(raw: str) -> str:
    """Turn a URL, an email or a bare host into a lowercase registrable host, or '' if invalid."""
    text = (raw or "").strip().lower()
    if not text or text.startswith("#"):
        return ""
    if "@" in text and "://" not in text:
        text = text.rsplit("@", 1)[1]
    if "://" not in text:
        text = "http://" + text
    host = urllib.parse.urlsplit(text).hostname or ""
    host = host.strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if _DOMAIN_RE.match(host) else ""


def read_domains(items: Iterable[str]) -> list[str]:
    """Normalize and de duplicate domains, keeping their first order."""
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        for piece in re.split(r"[,\s;]+", item or ""):
            dom = normalize_domain(piece)
            if dom and dom not in seen:
                seen.add(dom)
                out.append(dom)
    return out


def chunks(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


# ---------------------------------------------------------------- LEI


def lei_checksum_ok(lei: str) -> bool:
    """ISO 17442 check digits (ISO 7064 MOD 97-10): the 20 characters as digits, mod 97, equal 1."""
    lei = (lei or "").strip().upper()
    if not _LEI_RE.match(lei):
        return False
    digits = "".join(str(int(ch, 36)) for ch in lei)
    return int(digits) % 97 == 1


def classify_lei(record: dict[str, Any] | None, today: dt.date) -> str:
    """One word for an LEI's health: missing, malformed, unknown, lapsed, invalid, renewal_due or ok."""
    if record is None:
        return "unknown"
    reg = str(record.get("registration_status") or "").upper()
    if reg in LEI_LAPSED:
        return "lapsed"
    if reg in LEI_INVALID:
        return "invalid"
    renewal = str(record.get("next_renewal") or "")[:10]
    if renewal:
        try:
            due = dt.date.fromisoformat(renewal)
        except ValueError:
            due = None
        if due is not None and due < today:
            return "lapsed"
        if due is not None and (due - today).days <= RENEWAL_WATCH_DAYS:
            return "renewal_due"
    return "ok" if reg in LEI_OK or not reg else reg.lower()


def lei_status(lei: str, gleif: dict[str, dict[str, Any]], today: dt.date, checked: bool) -> str:
    lei = (lei or "").strip().upper()
    if not lei:
        return "missing"
    if not lei_checksum_ok(lei):
        return "malformed"
    if not checked:
        return "not_checked"
    return classify_lei(gleif.get(lei), today)


def parse_gleif(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Read a GLEIF lei-records page into {lei: {legal_name, country, registration_status, ...}}."""
    out: dict[str, dict[str, Any]] = {}
    for rec in doc.get("data") or ():
        attrs = rec.get("attributes") or {}
        entity = attrs.get("entity") or {}
        reg = attrs.get("registration") or {}
        lei = str(rec.get("id") or attrs.get("lei") or "").upper()
        if not lei:
            continue
        out[lei] = {
            "legal_name": ((entity.get("legalName") or {}).get("name") or ""),
            "country": ((entity.get("legalAddress") or {}).get("country") or ""),
            "entity_status": entity.get("status") or "",
            "registration_status": reg.get("status") or "",
            "next_renewal": reg.get("nextRenewalDate") or "",
        }
    return out


# ---------------------------------------------------------------- network


class FetchError(Exception):
    def __init__(self, code: str, message: str, body: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.body = body or {}


def http_json(url: str, *, data: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
              timeout: float = 60.0) -> dict[str, Any]:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    hdrs.update(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST" if body else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            parsed = json.loads(exc.read().decode("utf-8"))
        except Exception:
            parsed = {}
        err = parsed.get("error") if isinstance(parsed.get("error"), dict) else {}
        raise FetchError(str(err.get("code") or f"http_{exc.code}"),
                         str(err.get("message") or exc.reason), parsed) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError("network", str(exc)) from None


class Cache:
    """Raw responses on disk so a rerun spends no free check twice."""

    def __init__(self, folder: str | None):
        self.folder = folder
        if folder:
            os.makedirs(folder, exist_ok=True)

    def _path(self, key: str) -> str:
        return os.path.join(self.folder or "", hashlib.sha256(key.encode()).hexdigest()[:24] + ".json")

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.folder or not os.path.exists(self._path(key)):
            return None
        with open(self._path(key), encoding="utf-8") as fh:
            return json.load(fh)

    def put(self, key: str, value: dict[str, Any]) -> None:
        if self.folder:
            with open(self._path(key), "w", encoding="utf-8") as fh:
                json.dump(value, fh)


def fetch_free_check(domains: list[str], cache: Cache, fetch=http_json) -> tuple[list[dict[str, Any]], list[str]]:
    """Call the free DORA check once per 25 domains. Returns (data blocks, notes on what failed)."""
    blocks: list[dict[str, Any]] = []
    notes: list[str] = []
    for group in chunks(domains, FREE_CHECK_MAX):
        key = "dora-check:" + ",".join(group)
        doc = cache.get(key)
        if doc is None:
            try:
                doc = fetch(f"{API_BASE}/v1/public/tools/dora-check", data={"domains": group})
            except FetchError as exc:
                hint = ""
                if exc.code == "rate_limited":
                    hint = (" The free check allows 10 runs a day per connection; rerun tomorrow, or set "
                            "SPECSTREAM_API_KEY (free sign up credit at https://specstream.ai) to keep going.")
                notes.append(f"Not fetched: {', '.join(group)} ({exc.code}: {exc.message}).{hint}")
                continue
            if doc.get("ok"):
                cache.put(key, doc)
        if not doc.get("ok"):
            err = doc.get("error") or {}
            notes.append(f"Not fetched: {', '.join(group)} ({err.get('code')}: {err.get('message')}).")
            continue
        blocks.append(doc.get("data") or {})
    return blocks, notes


def fetch_keyed_rows(domain: str, key: str, cache: Cache, fetch=http_json) -> dict[str, Any] | None:
    """With an API key, pull a vendor's full B_05.02 rows ($0.05 a lookup, nothing charged on a miss)."""
    ck = "dora-rows:" + domain
    doc = cache.get(ck)
    if doc is None:
        url = f"{API_BASE}/v1/data/dora/subprocessors?" + urllib.parse.urlencode({"domain": domain, "format": "json"})
        try:
            doc = fetch(url, headers={"Authorization": f"Bearer {key}", "Idempotency-Key": f"open-dora-audit:{domain}"})
        except FetchError:
            return None
        cache.put(ck, doc)
    return doc.get("data") if isinstance(doc.get("data"), dict) else doc


def fetch_gleif(leis: list[str], cache: Cache, fetch=http_json) -> tuple[dict[str, dict[str, Any]], list[str]]:
    found: dict[str, dict[str, Any]] = {}
    notes: list[str] = []
    for group in chunks(sorted(set(leis)), GLEIF_PAGE):
        key = "gleif:" + ",".join(group)
        doc = cache.get(key)
        if doc is None:
            url = GLEIF_BASE + "?" + urllib.parse.urlencode(
                {"filter[lei]": ",".join(group), "page[size]": str(GLEIF_PAGE)})
            try:
                doc = fetch(url, headers={"Accept": "application/vnd.api+json"})
            except FetchError as exc:
                notes.append(f"GLEIF lookup failed for {len(group)} LEIs ({exc.code}: {exc.message}).")
                continue
            cache.put(key, doc)
        found.update(parse_gleif(doc))
    return found, notes


# ---------------------------------------------------------------- analysis


def merge_blocks(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    """Join several free check answers (one per 25 domains) into one view."""
    vendors: list[dict[str, Any]] = []
    unmatched: list[str] = []
    rows: list[dict[str, Any]] = []
    fourth: dict[str, dict[str, Any]] = {}
    for block in blocks:
        vendors.extend(block.get("matched_vendors") or [])
        unmatched.extend(block.get("unmatched_domains") or [])
        rows.extend(block.get("sample_b0502_rows") or [])
        for fp in block.get("concentration_map") or []:
            key = str(fp.get("subprocessor_id") or fp.get("subprocessor_name") or "")
            cur = fourth.setdefault(key, {**fp, "dependent_vendors": []})
            for dom in fp.get("dependent_vendors") or []:
                if dom not in cur["dependent_vendors"]:
                    cur["dependent_vendors"].append(dom)
    return {"vendors": vendors, "unmatched": unmatched, "rows": rows, "fourth_parties": list(fourth.values())}


def concentration(fourth_parties: list[dict[str, Any]], matched: int) -> list[dict[str, Any]]:
    """Rank fourth parties by how many of your vendors depend on them."""
    out = []
    for fp in fourth_parties:
        deps = sorted(set(fp.get("dependent_vendors") or []))
        count = len(deps)
        pct = round(100.0 * count / matched, 1) if matched else 0.0
        tier = "critical" if (count >= 3 or (matched >= 2 and pct >= 50.0)) else ("elevated" if count >= 2 else "single")
        out.append({
            "name": str(fp.get("legal_name") or fp.get("subprocessor_name") or ""),
            "domain": str(fp.get("subprocessor_domain") or ""),
            "lei": str(fp.get("subprocessor_lei") or ""),
            "parent_lei": str(fp.get("ultimate_parent_lei") or ""),
            "country": str(fp.get("country") or ""),
            "critical_ict": bool(fp.get("is_critical_ict_provider")),
            "vendor_count": count,
            "pct": pct,
            "tier": tier,
            "dependent_vendors": deps,
        })
    out.sort(key=lambda r: (-r["vendor_count"], not r["critical_ict"], r["name"].lower()))
    return out


def parent_concentration(conc: list[dict[str, Any]], matched: int) -> list[dict[str, Any]]:
    """Group fourth parties by GLEIF ultimate parent, so two entities of one group count once per vendor."""
    groups: dict[str, dict[str, Any]] = {}
    for fp in conc:
        key = fp["parent_lei"] or fp["lei"]
        if not key:
            continue
        g = groups.setdefault(key, {"group_lei": key, "members": set(), "vendors": set()})
        g["members"].add(fp["name"])
        g["vendors"].update(fp["dependent_vendors"])
    out = [
        {
            "group_lei": g["group_lei"],
            "members": sorted(g["members"]),
            "vendor_count": len(g["vendors"]),
            "pct": round(100.0 * len(g["vendors"]) / matched, 1) if matched else 0.0,
        }
        for g in groups.values()
        if len(g["vendors"]) >= 2
    ]
    out.sort(key=lambda r: (-r["vendor_count"], r["group_lei"]))
    return out


def score(summary: dict[str, Any]) -> dict[str, Any]:
    """A 0 to 100 register risk score, higher is worse, with each part shown so a reviewer can redo it.

    concentration (40): share of your vendors behind the single most shared fourth party.
    LEI health (35): share of LEIs found that are lapsed, invalid or malformed.
    LEI coverage (25): share of B_05.02 rows with no subprocessor LEI at all.
    """
    top_pct = summary["top_pct"]
    checked = max(summary["leis_seen"], 1)
    bad = summary["lei_lapsed"] + summary["lei_invalid"] + summary["lei_malformed"]
    rows = max(summary["rows"], 1)
    parts = {
        "concentration": round(40 * min(top_pct, 100.0) / 100.0, 1),
        "lei_health": round(35 * bad / checked, 1) if summary["leis_seen"] else 0.0,
        "lei_coverage": round(25 * summary["rows_missing_lei"] / rows, 1) if summary["rows"] else 0.0,
    }
    total = round(sum(parts.values()))
    band = "high" if total >= 50 else ("medium" if total >= 25 else "low")
    return {"total": total, "band": band, "parts": parts}


def audit(merged: dict[str, Any], gleif: dict[str, dict[str, Any]], gleif_checked: bool,
          today: dt.date) -> dict[str, Any]:
    vendors = merged["vendors"]
    matched = len(vendors)
    conc = concentration(merged["fourth_parties"], matched)
    parents = parent_concentration(conc, matched)

    statuses: dict[str, str] = {}

    def status(lei: str) -> str:
        lei = (lei or "").strip().upper()
        if lei not in statuses:
            statuses[lei] = lei_status(lei, gleif, today, gleif_checked)
        return statuses[lei]

    b0501 = []
    for v in vendors:
        b0501.append({
            "provider_domain": v.get("provider_domain", ""),
            "provider_legal_name": v.get("provider_legal_name", ""),
            "provider_lei": v.get("provider_lei", ""),
            "provider_lei_status": status(v.get("provider_lei", "")),
            "provider_country": v.get("provider_country", ""),
            "ultimate_parent_lei": v.get("ultimate_parent_lei", ""),
            "subprocessors_count": v.get("subprocessors_count", 0),
            "subprocessors_with_lei": v.get("subprocessors_with_lei", 0),
        })
    b0502 = []
    for r in merged["rows"]:
        row = {col: r.get(col, "") for col in B0502_COLUMNS}
        row["subcontracting_rank"] = r.get("subcontracting_rank", 2)
        row["subprocessor_lei_status"] = status(r.get("subprocessor_lei", ""))
        b0502.append(row)
    for fp in conc:
        fp["lei_status"] = status(fp["lei"])

    seen = {lei: st for lei, st in statuses.items() if lei}
    flagged = []
    for lei, st in sorted(seen.items()):
        if st in ("lapsed", "invalid", "malformed", "renewal_due"):
            rec = gleif.get(lei) or {}
            who = rec.get("legal_name") or next(
                (fp["name"] for fp in conc if fp["lei"].upper() == lei), "") or next(
                (v["provider_legal_name"] for v in b0501 if v["provider_lei"].upper() == lei), "")
            flagged.append({"lei": lei, "name": who, "status": st,
                            "registration_status": rec.get("registration_status", ""),
                            "next_renewal": str(rec.get("next_renewal", ""))[:10]})
    summary = {
        "vendors_submitted": matched + len(merged["unmatched"]),
        "vendors_matched": matched,
        "unmatched": merged["unmatched"],
        "fourth_parties": len(conc),
        "shared_fourth_parties": sum(1 for fp in conc if fp["vendor_count"] >= 2),
        "top_pct": conc[0]["pct"] if conc and conc[0]["vendor_count"] >= 2 else 0.0,
        "rows": len(b0502),
        "rows_missing_lei": sum(1 for r in b0502 if not r["subprocessor_lei"]),
        "leis_seen": len(seen),
        "lei_lapsed": sum(1 for s in seen.values() if s == "lapsed"),
        "lei_invalid": sum(1 for s in seen.values() if s == "invalid"),
        "lei_malformed": sum(1 for s in seen.values() if s == "malformed"),
        "lei_renewal_due": sum(1 for s in seen.values() if s == "renewal_due"),
        "gleif_checked": gleif_checked,
    }
    return {"summary": summary, "score": score(summary), "concentration": conc, "parents": parents,
            "b0501": b0501, "b0502": b0502, "flagged_leis": flagged}


# ---------------------------------------------------------------- output


def neutralize(value: Any) -> str:
    """Stop a spreadsheet reading a cell as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(rows: list[dict[str, Any]], columns: list[str]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([neutralize(row.get(c, "")) for c in columns])
    return buf.getvalue()


def _pct(n: int, d: int) -> str:
    return f"{(100.0 * n / d):.1f}%" if d else "0%"


def render_report(result: dict[str, Any], notes: list[str], *, sample: bool, today: dt.date) -> str:
    s, sc = result["summary"], result["score"]
    out: list[str] = []
    out.append("# DORA fourth party and LEI audit")
    out.append("")
    if sample:
        out.append("> **Sample data.** Every vendor, subprocessor and LEI below is fictional. "
                   "Run without `--offline-sample` for your own vendors.")
        out.append("")
    out.append(f"Run on {today.isoformat()}. Regulation (EU) 2022/2554 (DORA); Register of Information templates "
               "B_05.01 and B_05.02 from Implementing Regulation (EU) 2024/2956.")
    out.append("")
    out.append("## Result")
    out.append("")
    out.append(f"**Register risk score: {sc['total']} / 100 ({sc['band']})**. Concentration {sc['parts']['concentration']} "
               f"of 40, LEI health {sc['parts']['lei_health']} of 35, LEI coverage {sc['parts']['lei_coverage']} of 25.")
    out.append("")
    out.append("| Measure | Value |")
    out.append("|---|---|")
    out.append(f"| ICT providers submitted | {s['vendors_submitted']} |")
    out.append(f"| Providers with a published subprocessor list found | {s['vendors_matched']} |")
    out.append(f"| Distinct fourth parties | {s['fourth_parties']} |")
    out.append(f"| Fourth parties shared by two or more providers | {s['shared_fourth_parties']} |")
    out.append(f"| B_05.02 rows written | {s['rows']} |")
    out.append(f"| Rows with no subprocessor LEI | {s['rows_missing_lei']} ({_pct(s['rows_missing_lei'], s['rows'])}) |")
    gl = "checked against GLEIF today" if s["gleif_checked"] else "not checked against GLEIF (offline or `--no-gleif`)"
    out.append(f"| Distinct LEIs, {gl} | {s['leis_seen']} |")
    out.append(f"| Lapsed LEIs | {s['lei_lapsed']} |")
    out.append(f"| Retired, annulled, merged or duplicate LEIs | {s['lei_invalid']} |")
    out.append(f"| LEIs that fail the ISO 17442 check digits | {s['lei_malformed']} |")
    out.append(f"| LEIs due for renewal within {RENEWAL_WATCH_DAYS} days | {s['lei_renewal_due']} |")
    out.append("")
    if s["unmatched"]:
        out.append(f"No published subprocessor list was found for: {', '.join(s['unmatched'])}. "
                   "Ask these providers for their list in writing; DORA expects it in your register.")
        out.append("")

    out.append("## Fourth party concentration")
    out.append("")
    shared = [fp for fp in result["concentration"] if fp["vendor_count"] >= 2]
    if shared:
        out.append("| Fourth party | Providers depending on it | Share | Tier | LEI status | Providers |")
        out.append("|---|---|---|---|---|---|")
        for fp in shared[:20]:
            mark = " (critical ICT)" if fp["critical_ict"] else ""
            out.append(f"| {fp['name']}{mark} | {fp['vendor_count']} | {fp['pct']}% | {fp['tier']} | "
                       f"{fp['lei_status']} | {', '.join(fp['dependent_vendors'])} |")
    else:
        out.append("No fourth party is shared by two or more of your providers in the lists found.")
    out.append("")
    if result["parents"]:
        out.append("Grouped by GLEIF ultimate parent, so two entities of one group count once:")
        out.append("")
        out.append("| Group LEI (ultimate parent, or own LEI) | Group entities | Providers | Share |")
        out.append("|---|---|---|---|")
        for g in result["parents"][:10]:
            out.append(f"| {g['group_lei']} | {', '.join(g['members'][:4])} | {g['vendor_count']} | {g['pct']}% |")
        out.append("")

    out.append("## LEIs to fix")
    out.append("")
    if result["flagged_leis"]:
        out.append("| LEI | Entity | Finding | GLEIF status | Next renewal |")
        out.append("|---|---|---|---|---|")
        for f in result["flagged_leis"]:
            out.append(f"| {f['lei']} | {f['name']} | {f['status']} | {f['registration_status']} | {f['next_renewal']} |")
    else:
        out.append("No lapsed, invalid or malformed LEI among those found.")
    out.append("")

    out.append("## What to do next")
    out.append("")
    actions = []
    if shared:
        top = shared[0]
        actions.append(f"Treat {top['name']} as a concentration point: {top['vendor_count']} of your providers "
                       f"({top['pct']}%) rely on it. Record it in B_05.02 for each of them and test an exit or "
                       "substitution plan (see `knowledge/fourth-party-concentration-checklist.md`).")
    if s["lei_lapsed"] or s["lei_invalid"]:
        actions.append("Ask each provider with a lapsed or retired LEI to renew it or name the successor entity; "
                       "a lapsed LEI means the entity's reference data is no longer kept current, and a supervisor reading your register will see it (see `knowledge/lapsed-gleif-lei-risks.md`).")
    if s["rows_missing_lei"]:
        actions.append("Fill missing subprocessor LEIs from GLEIF by legal name and country, or record the EUID "
                       "where the entity has no LEI (see `knowledge/esa-b0501-b0502-guide.md`).")
    if s["unmatched"]:
        actions.append("Request subprocessor lists from the providers above that publish none.")
    if not actions:
        actions.append("Keep the register current: rerun this audit before each reporting cycle.")
    for i, a in enumerate(actions, 1):
        out.append(f"{i}. {a}")
    out.append("")
    out.append("Files: `b05_01_providers.csv`, `b05_02_subcontractors.csv` (plain column names; map them "
               "to the ESA column codes with `knowledge/esa-b0501-b0502-guide.md`), `results.json`.")
    if notes:
        out.append("")
        out.append("## Not fetched")
        out.append("")
        for n in notes:
            out.append(f"* {n}")
    out.append("")
    out.append("---")
    out.append("")
    out.append(UPGRADE_NOTE)
    return "\n".join(out) + "\n"


def write_outputs(result: dict[str, Any], report: str, out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as fh:
        fh.write(report)
    with open(os.path.join(out_dir, "b05_01_providers.csv"), "w", encoding="utf-8", newline="") as fh:
        fh.write(to_csv(result["b0501"], B0501_COLUMNS))
    with open(os.path.join(out_dir, "b05_02_subcontractors.csv"), "w", encoding="utf-8", newline="") as fh:
        fh.write(to_csv(result["b0502"], B0502_COLUMNS))
    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, default=list)


# ---------------------------------------------------------------- sample


def sample_data() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Fictional vendors in the exact shape the free check answers, plus fictional GLEIF records."""
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "sample_dora_check.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    with open(os.path.join(here, "sample_gleif.json"), encoding="utf-8") as fh:
        gleif = parse_gleif(json.load(fh))
    return doc["data"], gleif


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Free DORA fourth party and GLEIF LEI audit.")
    ap.add_argument("domains", nargs="*", help="ICT provider domains, e.g. stripe.com datadoghq.com")
    ap.add_argument("--file", help="text or CSV file with one provider domain per line")
    ap.add_argument("--out", default="dora-audit", help="output folder (default dora-audit)")
    ap.add_argument("--offline-sample", action="store_true", help="run on fictional sample data, no network")
    ap.add_argument("--no-gleif", action="store_true", help="skip the GLEIF status check")
    ap.add_argument("--cache-dir", default=None, help="raw response cache (default <out>/.cache)")
    ap.add_argument("--today", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()

    notes: list[str] = []
    if args.offline_sample:
        block, gleif = sample_data()
        merged = merge_blocks([block])
        result = audit(merged, gleif, True, today)
        report = render_report(result, notes, sample=True, today=today)
        write_outputs(result, report, args.out)
        print(f"Sample audit written to {args.out}/report.md (score {result['score']['total']}/100).")
        return 0

    items = list(args.domains)
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            items.extend(line.split(",")[0] for line in fh)
    domains = read_domains(items)
    if not domains:
        ap.error("give at least one provider domain, a --file, or --offline-sample")

    cache = Cache(args.cache_dir or os.path.join(args.out, ".cache"))
    blocks, fetch_notes = fetch_free_check(domains, cache)
    notes.extend(fetch_notes)
    merged = merge_blocks(blocks)

    api_key = os.environ.get("SPECSTREAM_API_KEY", "").strip()
    if api_key and merged["vendors"]:
        full_rows: list[dict[str, Any]] = []
        for v in merged["vendors"]:
            doc = fetch_keyed_rows(v.get("provider_domain", ""), api_key, cache)
            if doc and doc.get("rows"):
                full_rows.extend(doc["rows"])
        if full_rows:
            merged["rows"] = full_rows
    elif merged["rows"]:
        notes.append(f"The free check returns a sample of {len(merged['rows'])} B_05.02 rows across your providers; "
                     "set SPECSTREAM_API_KEY to write every row ($0.05 per provider).")

    leis = [v.get("provider_lei", "") for v in merged["vendors"]]
    leis += [r.get("subprocessor_lei", "") for r in merged["rows"]]
    leis += [fp.get("subprocessor_lei", "") for fp in merged["fourth_parties"]]
    leis = [lei.strip().upper() for lei in leis if lei and lei_checksum_ok(lei)]
    gleif: dict[str, dict[str, Any]] = {}
    gleif_checked = False
    if leis and not args.no_gleif:
        gleif, gnotes = fetch_gleif(leis, cache)
        notes.extend(gnotes)
        gleif_checked = not gnotes

    result = audit(merged, gleif, gleif_checked, today)
    report = render_report(result, notes, sample=False, today=today)
    write_outputs(result, report, args.out)
    print(f"Audit written to {args.out}/report.md (score {result['score']['total']}/100, "
          f"{result['summary']['vendors_matched']} of {len(domains)} providers matched).")
    for n in notes:
        print("note: " + n, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
