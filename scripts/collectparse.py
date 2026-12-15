"""Parse the "For Business Review" tab of the Collection Performance workbook.

The tab holds two tables, found by their header labels (not fixed positions):
  1. Installments: Project | Currency | Amount | Payment terms | Amount in Contract Currency |
     Amount in USD | Collection Status | Expected date for Invoicing | Expected date for Collection | Notes
  2. Per-project summary: Project Name | Invoiced Amount in Contract Currency | Collected Amount in
     Contract Currency | Currency | Invoiced Amount in USD | Collected Amount in USD | Amounts Pending
     Invoicing in USD | Collection Performance ... | Contract Value in Contract Currency |
     Contract Value in USD | Outstanding Invoices | Comments
     followed by a "Collection Performance" totals row.
"""
import re

SHEET = "For Business Review"
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
STATUS_MAP = {"collected": "collected", "invoiced": "invoiced", "remaining": "remaining",
              "ضريبة إستقطاع": "withholding", "ضريبة استقطاع": "withholding"}


def num(s):
    s = (s or "").strip()
    if not s or s in ("-", "–"):
        return 0.0
    neg = s.startswith("(") and s.endswith(")")
    m = NUM_RE.search(s.replace(",", ""))
    if not m:
        return None
    v = float(m.group())
    if s.endswith("%"):
        v /= 100
    return -v if neg else v


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def find_col(hdr, *needles, exclude=()):
    if len(needles) == 1:  # an exact header match wins over a partial one
        for i, h in enumerate(hdr):
            if norm(h) == needles[0]:
                return i
    for i, h in enumerate(hdr):
        h = norm(h)
        if all(n in h for n in needles) and not any(x in h for x in exclude):
            return i
    return None


def parse_grid(rows):
    out = {"installments": [], "projects": [], "totals": {}, "problems": [], "perfLabel": ""}
    ih = sh = None
    for i, r in enumerate(rows):
        n = [norm(x) for x in r]
        if ih is None and "project" in n and any("collection status" in x for x in n):
            ih = i
        if sh is None and "project name" in n and any("invoiced amount" in x for x in n):
            sh = i
    if ih is None or sh is None:
        raise RuntimeError("Could not find the installments table or the project summary table in "
                           f'the "{SHEET}" tab. Has the layout changed?')

    # ---- installments ----
    h = rows[ih]
    c = {"project": find_col(h, "project"), "cur": find_col(h, "currency"),
         "contract": find_col(h, "amount", exclude=("contract", "usd")),
         "terms": find_col(h, "payment terms"), "cc": find_col(h, "amount in contract"),
         "usd": find_col(h, "amount in usd"), "status": find_col(h, "collection status"),
         "inv": find_col(h, "expected date for invoicing"), "coll": find_col(h, "expected date for collection"),
         "notes": find_col(h, "notes")}
    missing = [k for k in ("project", "cur", "cc", "usd", "status") if c[k] is None]
    if missing:
        raise RuntimeError("Installments table is missing columns: " + ", ".join(missing))
    g = lambda r, k: (r[c[k]].strip() if c[k] is not None and c[k] < len(r) else "")
    for r in rows[ih + 1:sh]:
        name = g(r, "project")
        if not name or norm(name) in ("project", "project name"):
            continue
        st_raw = g(r, "status")
        st = STATUS_MAP.get(norm(st_raw), STATUS_MAP.get(st_raw.strip(), "other" if st_raw else "unknown"))
        out["installments"].append({
            "project": name, "currency": g(r, "cur"), "contract": num(g(r, "contract")),
            "terms": g(r, "terms"), "cc": num(g(r, "cc")) or 0, "usd": num(g(r, "usd")) or 0,
            "status": st, "statusRaw": st_raw, "invDate": g(r, "inv"), "collDate": g(r, "coll"),
            "notes": g(r, "notes")})

    # ---- project summary ----
    h = rows[sh]
    c = {"name": find_col(h, "project name"), "invcc": find_col(h, "invoiced amount", "contract"),
         "colcc": find_col(h, "collected amount", "contract"), "cur": find_col(h, "currency"),
         "invusd": find_col(h, "invoiced amount", "usd"), "colusd": find_col(h, "collected amount", "usd"),
         "pend": find_col(h, "pending invoicing"), "perf": find_col(h, "collection performance"),
         "concc": find_col(h, "contract value", "contract currency"), "conusd": find_col(h, "contract value", "usd"),
         "out": find_col(h, "outstanding"), "comm": find_col(h, "comment")}
    missing = [k for k in ("name", "invusd", "colusd", "conusd") if c[k] is None]
    if missing:
        raise RuntimeError("Project summary table is missing columns: " + ", ".join(missing))
    out["perfLabel"] = h[c["perf"]].strip() if c["perf"] is not None else ""
    gv = lambda r, k: (r[c[k]].strip() if c[k] is not None and c[k] < len(r) else "")
    for r in rows[sh + 1:]:
        first = norm(r[0]) if r else ""
        name = gv(r, "name")
        if first.startswith("collection performance") or norm(name).startswith("collection performance"):
            out["totals"] = {"invUSD": num(gv(r, "invusd")) or 0, "colUSD": num(gv(r, "colusd")) or 0,
                             "pendUSD": num(gv(r, "pend")) or 0, "perf": num(gv(r, "perf")),
                             "conUSD": num(gv(r, "conusd")) or 0, "outUSD": num(gv(r, "out")) or 0}
            break
        if not name:
            continue
        out["projects"].append({
            "name": name, "currency": gv(r, "cur"), "invCC": num(gv(r, "invcc")) or 0,
            "colCC": num(gv(r, "colcc")) or 0, "invUSD": num(gv(r, "invusd")) or 0,
            "colUSD": num(gv(r, "colusd")) or 0, "pendUSD": num(gv(r, "pend")) or 0,
            "perf": num(gv(r, "perf")) if gv(r, "perf") else None,
            "conCC": num(gv(r, "concc")) or 0, "conUSD": num(gv(r, "conusd")) or 0,
            "outUSD": num(gv(r, "out")) or 0, "comment": gv(r, "comm")})
    return out


def check(d):
    """Compare the project rows against the sheet's own totals row."""
    t, P, f = d.get("totals") or {}, d["projects"], []
    if not t:
        return ["The project summary has no 'Collection Performance' totals row."]
    for k, lab in (("invUSD", "Invoiced USD"), ("colUSD", "Collected USD"), ("conUSD", "Contract value USD"),
                   ("outUSD", "Outstanding invoices USD")):
        s = sum(p[k] for p in P)
        if abs(s - t[k]) > max(5, abs(t[k]) * 0.001):
            f.append(f"{lab}: project rows add up to ${s:,.0f} but the sheet's total says ${t[k]:,.0f}.")
    return f
