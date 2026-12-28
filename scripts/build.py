"""Draw the profile graphics from commit history, including private repositories.

Only totals per day and per project area reach the output. Repository names and
author emails come from PROFILE_CONFIG (or the git-ignored profile.config.json)
and are never written or printed.
"""
import datetime as dt, json, math, os, re, sys, urllib.error, urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fontTools import subset
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent.parent
FONT = "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf"
AREAS = {"bi": "Contracts & BI", "esg": "ESG & carbon", "edu": "Education platform",
         "sites": "Portfolio sites", "geo": "Geospatial", "other": "Other"}
STACK = {"bi": ["Django", "PostgreSQL", "Redis", "Celery", "pandas", "React", "Docker"],
         "esg": ["Django", "FastAPI", "PostgreSQL", "Redis", "Celery", "Next.js", "Docker"],
         "edu": ["Django", "PostgreSQL", "Redis", "Celery", "Next.js", "React", "Docker", "Grafana"],
         "sites": ["Django", "PostgreSQL", "Redis", "Next.js", "Docker"],
         "geo": ["FastAPI", "Redis"]}
TECH = ["pandas", "Celery", "Django", "PostgreSQL", "Redis", "FastAPI", "Docker", "Next.js", "React", "Grafana"]
THEMES = {
 "light": dict(glow=("#ececec", "#f5f5f5", "#ffffff"), panel="#f5f5f5", edge="#d4d4d4", tile="#e6e6e6", node="#ffffff", grid="#e0e0e0", text="#000000", muted="#525252",
   area=dict(bi="#2f74b5", esg="#cc5c30", edu="#1f8f6e", sites="#a87610", geo="#bd4c7b", other="#8a8a8a")),
 "dark": dict(slope=("#000000", "#0a0a0a", "#171717"), panel="#050505", edge="#333333", tile="#1a1a1a", node="#1f1f1f", grid="#262626", text="#ffffff", muted="#b3b3b3",
   area=dict(bi="#5b93c9", esg="#d2693f", edu="#3fa585", sites="#c79328", geo="#cc6391", other="#858585")),
}

# --- data -------------------------------------------------------------------
def api(url, token, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "profile-build"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r), r.headers.get("Link", "")

def collect(cfg, token, start):
    ids = {e.lower() for e in cfg["identities"]}
    def one(item):
        n, (repo, area) = item
        out, url = [], f"https://api.github.com/repos/{repo}/commits?per_page=100&since={start}T00:00:00Z"
        try:
            while url:
                page, link = api(url, token)
                for c in page:
                    a = c["commit"]["author"]
                    if a["email"].lower() in ids and len(c["parents"]) < 2 and a["date"][:10] >= str(start):
                        out.append((c["sha"], a["date"][:10], area))
                m = re.search(r'<([^>]+)>; rel="next"', link)
                url = m and m[1]
        except urllib.error.HTTPError as e:
            if e.code != 409:  # 409: empty repository
                sys.exit(f"Repository #{n + 1} in the config returned HTTP {e.code}. Check the token's access.")
        return out
    with ThreadPoolExecutor(6) as ex:
        rows = [r for part in ex.map(one, enumerate(cfg["repos"].items())) for r in part]
    q = "{viewer{pullRequests(states:MERGED){totalCount}}}"
    prs = api("https://api.github.com/graphql", token, {"query": q})[0]["data"]["viewer"]["pullRequests"]["totalCount"]
    return {"commits": sorted({s: (d, a) for s, d, a in rows}.values()), "prs": prs}

# --- type: outlined, because GitHub blocks web fonts in SVG images ----------
class Face:
    def __init__(self, wght, wdth):
        f, s = TTFont(FONT), subset.Subsetter()
        s.populate(unicodes=range(32, 127)); s.subset(f)
        self.f = instantiateVariableFont(f, {"wght": wght, "wdth": wdth})
        self.g, self.c, self.u = self.f.getGlyphSet(), self.f.getBestCmap(), self.f["head"].unitsPerEm
    def width(self, s, size): return sum(self.g[self.c[ord(ch)]].width for ch in s) * size / self.u
    def draw(self, s, x, y, size, fill, anchor="start", halo=None):
        x -= {"start": 0, "middle": .5, "end": 1}[anchor] * self.width(s, size)
        k, pen = size / self.u, SVGPathPen(self.g, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        for ch in s:
            gl = self.g[self.c[ord(ch)]]
            gl.draw(TransformPen(pen, (k, 0, 0, -k, x, y))); x += gl.width * k
        d = pen.getCommands()
        h = f'<path d="{d}" fill="none" stroke="{halo}" stroke-width="6" stroke-linejoin="round"/>' if halo else ""
        return f'{h}<path d="{d}" fill="{fill}"/>'

def esc(s): return s.replace("&", "&amp;").replace('"', "&quot;")

def fill(w, h, t):
    if "slope" in t:  # 160deg from the top left, black first
        k = math.radians(160); dx, dy = math.sin(k), -math.cos(k); L = (w * dx + h * dy) / 2
        c = t["slope"]; stops = f'<stop stop-color="{c[0]}"/><stop offset=".55" stop-color="{c[1]}"/><stop offset="1" stop-color="{c[2]}"/>'
        return (f'<linearGradient id="g" gradientUnits="userSpaceOnUse" x1="{w / 2 - dx * L:.1f}" y1="{h / 2 - dy * L:.1f}" '
                f'x2="{w / 2 + dx * L:.1f}" y2="{h / 2 + dy * L:.1f}">{stops}</linearGradient>')
    c = t["glow"]; stops = f'<stop stop-color="{c[0]}"/><stop offset=".45" stop-color="{c[1]}"/><stop offset="1" stop-color="{c[2]}"/>'
    return f'<radialGradient id="g" cx="0" cy="0" r="1" gradientTransform="translate(1 0) scale(1.2 .9)">{stops}</radialGradient>'

def panel(w, h, title, body, t, css="", box=None):
    motion = f"<style>{css}@media(prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>" if css else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box or f"0 0 {w} {h}"}" role="img" aria-label="{esc(title)}"><title>{esc(title)}</title>{motion}'
            f'<defs>{fill(w, h, t)}</defs>'
            f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="18" fill="url(#g)" stroke="{t["edge"]}" stroke-width="2"/>{body}</svg>\n')

def shade(c, k): return "#" + "".join(f"{round(int(c[i:i + 2], 16) * k):02x}" for i in (1, 3, 5))

def wrap(face, s, size, width):
    lines, cur = [], ""
    for word in s.split():
        if cur and face.width(cur + " " + word, size) > width: lines.append(cur); cur = word
        else: cur = (cur + " " + word).strip()
    return lines + [cur]

# --- the year as a skyline: one tower per day, one color per project area ---
def skyline(data, start, today, t, F):
    W, H, hw, hh, x0, y0 = 1000, 600, 15.4, 5.2, 34, 462
    first = start - dt.timedelta(days=start.weekday()); weeks = (today - first).days // 7 + 1
    days = defaultdict(Counter)
    for d, a in data["commits"]: days[dt.date.fromisoformat(d)][a] += 1
    unit = 150 / max(sum(c.values()) for c in days.values())
    at = lambda w, d: (x0 + (w + d) * hw, y0 + (d - w) * hh)
    g = .44; b = []
    cells = sorted(((w, d) for w in range(weeks) for d in range(7) if start <= first + dt.timedelta(days=w * 7 + d) <= today), key=lambda c: (c[1] - c[0], c[0]))
    def face(p, fill): return f'<path d="M{"L".join(f"{x:.1f} {y:.1f}" for x, y in p)}Z" fill="{fill}"/>'
    for w, d in cells:
        x, y = at(w, d); X, Y = hw * g * 2, hh * g * 2
        left, front, right, back = (x - X, y), (x, y + Y), (x + X, y), (x, y - Y)
        b.append(face([left, front, right, back], t["tile"]))
        up = lambda p, h: (p[0], p[1] - h)
        c = days.get(first + dt.timedelta(days=w * 7 + d))
        if not c: continue
        z, seg = 0, ""
        for a in AREAS:
            if not c[a]: continue
            h, col = max(c[a] * unit, 3), t["area"][a]
            seg += face([up(left, z), up(front, z), up(front, z + h), up(left, z + h)], shade(col, .78))
            seg += face([up(front, z), up(right, z), up(right, z + h), up(front, z + h)], shade(col, .56)); z += h; top = col
        seg += face([up(p, z) for p in (left, front, right, back)], top)
        b.append(f'<g class="t" style="animation-delay:{w * .018:.2f}s">{seg}</g>')
    m = dt.date(start.year, start.month, 1)
    while m <= today:
        w = (m - first).days / 7
        if m >= start:
            x, y = at(w, 7.4); b.append(F["r"].draw(m.strftime("%b"), x, y + 14, 19, t["muted"], "middle"))
        m = (m.replace(day=28) + dt.timedelta(days=5)).replace(day=1)
    n, k = len(data["commits"]), len(days)
    b.append(F["x"].draw("Ali Hashemi", 36, 96, 78, t["text"]))
    b.append(F["r"].draw("Technical product lead and Python backend developer", 40, 144, 28, t["muted"]))
    b.append(F["r"].draw("Leading a team of eight, Tehran", 40, 180, 28, t["muted"]))
    for i, line in enumerate((f"{n:,} commits on {k} days", f"{data['prs']:,} merged pull requests")):
        b.append(F["b"].draw(line, 964, 478 + i * 34, 27, t["text"], "end"))
    order = [a for a in AREAS if any(c[a] for c in days.values())]
    x = 964 - sum(F["r"].width(AREAS[a], 20) + 24 for a in order) - 22 * (len(order) - 1)
    for a in order:
        b.append(f'<rect x="{x:.1f}" y="546" width="15" height="15" rx="3" fill="{t["area"][a]}"/>' + F["r"].draw(AREAS[a], x + 22, 560, 20, t["text"]))
        x += F["r"].width(AREAS[a], 20) + 46
    css = ".t{transform-box:fill-box;transform-origin:50% 100%;animation:g .7s cubic-bezier(.2,.8,.2,1) both}@keyframes g{from{transform:scaleY(0)}}"
    return panel(W, H, f"Ali Hashemi, technical product lead and Python backend developer, leading a team of eight, Tehran. The past 12 months as a skyline: {n:,} commits on {k} days, one tower per day, colored by project area. {data['prs']:,} merged pull requests.", "".join(b), t, css)

# --- one card per system: what it does, and how its parts connect -----------
CARDS = {
 "bi": (1000, 300, "I own the architecture and lead the 8-person team. 100+ partner companies, 15 service lines, used daily up to board level.",
   {"Templates": (585, 70), "Signed contracts": (855, 70), "Earnings": (855, 150), "Forecasts": (585, 150), "KPI dashboards": (720, 230)},
   ["Templates>Signed contracts", "Signed contracts>Earnings", "Earnings>Forecasts", "Forecasts>KPI dashboards", "Earnings>KPI dashboards"]),
 "esg": (1000, 300, "Senior backend developer on a VSME reporting platform for companies in Italy. Every value read from a bill is validated.",
   {"Utility bills": (585, 70), "LLM extraction": (855, 70), "Validation": (855, 150), "NPV engine": (585, 230), "Simulation": (585, 150), "VSME report": (855, 230)},
   ["Utility bills>LLM extraction", "LLM extraction>Validation", "Validation>VSME report", "Simulation>VSME report", "NPV engine>VSME report"]),
 "edu": (1000, 300, "Built and deployed end to end: public site, admin panel, mock exams and monitoring. Lighthouse 90+ on desktop and mobile.",
   {"Public site": (523, 70), "CMS": (523, 150), "Admin panel": (523, 230), "Django APIs": (707, 150), "PostgreSQL": (892, 70), "Mock exams": (892, 150), "Monitoring": (892, 230)},
   ["Public site>Django APIs", "Public site>CMS", "Admin panel>Django APIs", "Django APIs>PostgreSQL", "Django APIs>Mock exams", "Django APIs>Monitoring"]),
 "mock": (1000, 300, "Timed English mock exams with autosave, human grading for writing and speaking, and a full result report.",
   {"Student app": (585, 70), "Autosave": (855, 70), "Exam engine": (585, 150), "Grading": (855, 150), "Speaking booking": (585, 230), "Results": (855, 230)},
   ["Student app>Autosave", "Autosave>Exam engine", "Exam engine>Grading", "Speaking booking>Grading", "Grading>Results"]),
 "geo": (490, 320, "Core API, an extended open-source geoprocessing engine and live weather data.",
   {"Geoprocessing": (124, 200), "Weather data": (124, 262), "FastAPI core": (366, 231)}, ["Geoprocessing>FastAPI core", "Weather data>FastAPI core"]),
 "sites": (490, 320, "Fast sites that their owners edit themselves. Lighthouse 99 on desktop.",
   {"Next.js site": (124, 200), "Owner panel": (124, 262), "Python API": (366, 231)}, ["Next.js site>Python API", "Owner panel>Python API"]),
}
def card(a, t, F):
    W, H, about, nodes, edges = CARDS[a]; col = t["area"]["edu" if a == "mock" else a]; name = "Mock exam platform" if a == "mock" else AREAS[a]; wide = W > 600; b = []
    b.append(f'<rect x="36" y="{44 if wide else 36}" width="22" height="22" rx="5" fill="{col}"/>')
    b.append(F["b"].draw(name, 70, 65 if wide else 57, 32 if wide else 29, t["text"]))
    for i, line in enumerate(wrap(F["r"], about, 24 if wide else 22, 370 if wide else 418)):
        b.append(F["r"].draw(line, 36, (112 if wide else 98) + i * (34 if wide else 30), 24 if wide else 22, t["muted"]))
    size = 21; half = max(F["b"].width(n, size) for n in nodes) / 2 + (15 if a == "edu" else 20); box = {n: half for n in nodes}
    for i, e in enumerate(edges):
        p, q = e.split(">"); (x1, y1), (x2, y2) = nodes[p], nodes[q]
        if abs(x1 - x2) < 5: s = 1 if y2 > y1 else -1; d = f"M{x1} {y1 + 24 * s}V{y2 - 24 * s}"
        elif y1 == y2: s = 1 if x2 > x1 else -1; d = f"M{x1 + box[p] * s:.1f} {y1}H{x2 - box[q] * s:.1f}"
        elif abs(x1 - x2) - box[p] - box[q] < 30: s = 1 if y2 > y1 else -1; ya, yb = y1 + 24 * s, y2 - 24 * s; m = (ya + yb) / 2; d = f"M{x1} {ya}C{x1} {m} {x2} {m} {x2} {yb}"
        else: s = 1 if x2 > x1 else -1; xa, xb = x1 + box[p] * s, x2 - box[q] * s; m = (xa + xb) / 2; d = f"M{xa:.1f} {y1}C{m:.1f} {y1} {m:.1f} {y2} {xb:.1f} {y2}"
        b.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-opacity=".75" stroke-width="2.5"/>')
        b.append(f'<path class="f" d="{d}" pathLength="100" style="animation-delay:{i * .45:.2f}s" fill="none" stroke="{col}" stroke-width="5" stroke-linecap="round"/>')
    for n, (x, y) in nodes.items():
        b.append(f'<rect x="{x - box[n]:.1f}" y="{y - 24}" width="{2 * box[n]:.1f}" height="48" rx="10" fill="{t["node"]}" stroke="{t["edge"]}" stroke-width="1.5"/>')
        b.append(F["b"].draw(n, x, y + 7.5, size, t["text"], "middle"))
    css = ".f{stroke-dasharray:0 200;stroke-dashoffset:0;opacity:0;animation:f 3.6s linear infinite}@keyframes f{0%{stroke-dasharray:1 200;stroke-dashoffset:0;opacity:1}55%{stroke-dasharray:1 200;stroke-dashoffset:-99;opacity:1}56%,100%{stroke-dasharray:1 200;stroke-dashoffset:-99;opacity:0}}"
    return panel(W, H, f"{name}. {about} " + "; ".join(e.replace(">", " to ") for e in edges) + ".", "".join(b), t, css, {"geo": "0 0 500 320", "sites": "-10 0 500 320"}.get(a))

# --- which project uses what ------------------------------------------------
def network(t, F):
    W, H = 1000, 640; keys = list(STACK); ay = {a: 150 + i * 105 for i, a in enumerate(keys)}
    mean = lambda s: sum(ay[a] for a in keys if s in STACK[a]) / sum(s in STACK[a] for a in keys)
    ty = {s: 118 + i * 53 for i, s in enumerate(sorted(TECH, key=mean))}
    b = [F["b"].draw("What each project runs on", 36, 62, 32, t["text"])]
    for a in keys:
        for s in STACK[a]:
            b.append(f'<path d="M298 {ay[a]}C500 {ay[a]} 530 {ty[s]} 738 {ty[s]}" fill="none" stroke="{t["area"][a]}" stroke-width="2.5" stroke-opacity=".8"/>')
    for a, y in ay.items():
        b.append(f'<rect x="286" y="{y - 12}" width="24" height="24" rx="6" fill="{t["area"][a]}" stroke="{t["panel"]}" stroke-width="3"/>' + F["b"].draw(AREAS[a], 268, y + 8, 25, t["text"], "end"))
    for s, y in ty.items():
        n = sum(s in v for v in STACK.values())
        b.append(f'<circle cx="738" cy="{y}" r="{4 + n * 1.7:.1f}" fill="{t["text"]}" stroke="{t["panel"]}" stroke-width="3"/>' + F["r"].draw(s, 764, y + 8, 25, t["text"]))
    return panel(W, H, "What each project runs on. " + " ".join(f"{AREAS[a]}: {', '.join(v)}." for a, v in STACK.items()), "".join(b), t)

def button(label, t, F):
    w = round(F["b"].width(label, 21) + 44)
    return panel(w, 48, label, F["b"].draw(label, w / 2, 31, 21, t["text"], "middle"), t).replace('rx="18"', 'rx="12"')

def months(data, today, t, F):
    W, H, base, L = 1000, 480, 420, 84
    keys = []; y, m = today.year, today.month
    for _ in range(12): keys.insert(0, f"{y}-{m:02}"); y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    by = defaultdict(Counter)
    for d, a in data["commits"]: by[d[:7]][a] += 1
    tot = {k: sum(by[k].values()) for k in keys}; hi = max(tot.values()) or 1
    unit = next(u for u in (5, 10, 20, 25, 50, 100, 200, 500, 1000) if hi / u <= 5)
    top = math.ceil(hi / unit) * unit; sc = 270 / top; b = [F["b"].draw("Commits per month", 36, 62, 32, t["text"])]
    for v in range(0, top + 1, unit):
        yy = base - v * sc
        b.append(f'<path d="M{L} {yy:.1f}H964" stroke="{t["grid"]}" stroke-width="1.5"/>' + F["r"].draw(str(v), L - 12, yy + 7, 20, t["muted"], "end"))
    order = [a for a in AREAS if any(by[k][a] for k in keys)]; x = 36
    for a in order:
        b.append(f'<rect x="{x:.1f}" y="87" width="15" height="15" rx="3" fill="{t["area"][a]}"/>' + F["r"].draw(AREAS[a], x + 22, 101, 20, t["text"])); x += F["r"].width(AREAS[a], 20) + 46
    slot = (964 - L) / 12; peak = max(keys, key=tot.get)
    for i, k in enumerate(keys):
        cx, yy = L + slot * (i + .5), base; segs = [(a, by[k][a] * sc) for a in order if by[k][a]]
        for n, (a, h) in enumerate(segs):
            last = n == len(segs) - 1; hh = max(h - (0 if last else 2), 1); r = min(4, hh) if last else 0
            b.append(f'<path d="M{cx - 14:.1f} {yy:.1f}v{-(hh - r):.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}h{28 - 2 * r:.1f}q{r:.1f} 0 {r:.1f} {r:.1f}v{hh - r:.1f}z" fill="{t["area"][a]}"/>'); yy -= h
        if k in (peak, keys[-1]): b.append(F["b"].draw(str(tot[k]), cx, yy - 9, 22, t["text"], "middle"))
        b.append(F["r"].draw(dt.date.fromisoformat(k + "-01").strftime("%b"), cx, 451, 20, t["muted"], "middle"))
    return panel(W, H, "Commits per month. " + ", ".join(f"{dt.date.fromisoformat(k + '-01'):%B %Y}: {tot[k]}" for k in keys) + ".", "".join(b), t)

def main():
    today = dt.date.today(); start = today - dt.timedelta(days=364)
    raw = os.environ.get("PROFILE_CONFIG") or (ROOT / "profile.config.json").read_text()
    cache = ROOT / ".cache.json"
    if "--cached" in sys.argv: data = json.loads(cache.read_text())
    else:
        data = collect(json.loads(raw), os.environ["METRICS_TOKEN"], start)
        if "--cache" in sys.argv: cache.write_text(json.dumps(data))
    if not data["commits"]: sys.exit("No commits found, so the existing graphics were kept.")
    F = {"r": Face(450, 87), "b": Face(700, 87), "x": Face(800, 90)}
    (ROOT / "assets").mkdir(exist_ok=True)
    for name, t in THEMES.items():
        parts = {"skyline": skyline(data, start, today, t, F), "stack": network(t, F), "months": months(data, today, t, F),
                 "linkedin": button("LinkedIn", t, F), "email": button("Email me", t, F), **{a: card(a, t, F) for a in CARDS}}
        for part, s in parts.items(): (ROOT / "assets" / f"{part}-{name}.svg").write_text(s)
    n, k = len(data["commits"]), len({d for d, _ in data["commits"]})
    line = f"**{n:,} commits** on {k} days in the past 12 months, and **{data['prs']:,} merged pull requests** in total. Updated {today:%-d %B %Y}."
    p = ROOT / "README.md"; s = p.read_text()
    p.write_text(re.sub(r"(<!-- totals -->\n).*?(\n<!-- /totals -->)", lambda m: m[1] + line + m[2], s, flags=re.S))
    print(line)

if __name__ == "__main__": main()
