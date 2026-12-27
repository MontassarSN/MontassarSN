"""Draw the profile stats cards from live GitHub data.

Contributions work with the default Actions token, because GitHub already
includes private contributions in the public total. Languages and repository
counts need a token that can see private repositories (STATS_TOKEN, read-only
"Metadata" access is enough). Without it, the last known values are kept.

Only totals are stored. Private repository names are never written or printed.
"""
import datetime as dt
import json
import os
import pathlib
import urllib.request
from xml.sax.saxutils import escape

LOGIN = "MontassarSN"
ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"
DATA = ASSETS / "stats.json"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"
W, H = 410, 236

THEMES = {
    "light": dict(bg="#FFFFFF", border="#D1D9E0", ink="#1F2328", muted="#59636E", track="#D1D9E0",
                  bar="#7C3AED", langs=["#7C3AED", "#0891B2", "#D97706", "#818B98"]),
    "dark": dict(bg="#0D1117", border="#3D444D", ink="#F0F6FC", muted="#9198A1", track="#3D444D",
                 bar="#8B5CF6", langs=["#8B5CF6", "#0891B2", "#D97706", "#656C76"]),
}


def request(url, token, body=None):
    data = json.dumps(body).encode() if body else None
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "profile-stats",
               "Accept": "application/vnd.github+json"}
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=30) as res:
        return json.load(res)


def graphql(query, token):
    result = request("https://api.github.com/graphql", token, {"query": query})
    if result.get("errors"):
        raise SystemExit(f"GitHub API error: {result['errors'][0]['message']}")
    return result["data"]["user"]


def contribution_days(token):
    created = graphql(f'{{user(login:"{LOGIN}"){{createdAt}}}}', token)["createdAt"]
    today = dt.datetime.now(dt.timezone.utc).date()
    years = " ".join(
        f'y{y}:contributionsCollection(from:"{y}-01-01T00:00:00Z",to:"{y}-12-31T23:59:59Z")'
        "{contributionCalendar{weeks{contributionDays{date contributionCount}}}}"
        for y in range(int(created[:4]), today.year + 1))
    user = graphql(f'{{user(login:"{LOGIN}"){{{years}}}}}', token)
    days = {d["date"]: d["contributionCount"] for y in user.values()
            for week in y["contributionCalendar"]["weeks"] for d in week["contributionDays"]}
    return {d: n for d, n in sorted(days.items()) if d <= today.isoformat()}, today


def summarise(days, today):
    longest = run = 0
    for count in days.values():
        run = run + 1 if count else 0
        longest = max(longest, run)
    months = []
    year, month = today.year, today.month
    for _ in range(12):
        key = f"{year}-{month:02d}"
        months.append([key, sum(n for d, n in days.items() if d.startswith(key))])
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return dict(total=sum(days.values()), since=min(int(d[:4]) for d, n in days.items() if n),
                longest_streak=longest, months=months[::-1])


def repositories(token):
    repos, page = [], 1
    while True:
        batch = request(f"https://api.github.com/user/repos?affiliation=owner&per_page=100&page={page}", token)
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    sizes = {}
    for repo in repos:
        if not repo["fork"]:
            for lang, size in request(repo["languages_url"], token).items():
                sizes[lang] = sizes.get(lang, 0) + size
    total = sum(sizes.values())
    top = sorted(sizes.items(), key=lambda x: -x[1])[:3]
    shares = [[lang, round(100 * size / total, 1)] for lang, size in top]
    shares.append(["Other", round(100 - sum(s for _, s in shares), 1)])
    return dict(repos=len(repos), private=sum(r["private"] for r in repos), languages=shares)


def text(x, y, value, size, color, weight=400, anchor="start"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
            f'fill="{color}" text-anchor="{anchor}">{escape(str(value))}</text>')


def card(title, parts, theme):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
            f'role="img" font-family="{FONT}"><title>{escape(title)}</title>'
            f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="8" fill="{theme["bg"]}" '
            f'stroke="{theme["border"]}"/>{"".join(parts)}</svg>\n')


def activity_card(s, t):
    months, total = s["months"], sum(n for _, n in s["months"])
    parts = [text(24, 54, f"{total:,}", 38, t["ink"], 700),
             text(24, 78, "contributions in the last 12 months", 15, t["muted"])]
    base, height, step, bar = 196, 82, (W - 48) / 12, 20
    peak = max(n for _, n in months) or 1
    labelled = {max(range(12), key=lambda i: months[i][1]), 11}
    for i, (key, n) in enumerate(months):
        x, h = 24 + i * step + (step - bar) / 2, height * n / peak
        if n:
            r = min(4, h)
            parts.append(f'<path d="M{x:.1f} {base}v{-(h - r):.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}h{bar - 2 * r:.1f}'
                         f'q{r:.1f} 0 {r:.1f} {r:.1f}v{h - r:.1f}z" fill="{t["bar"]}"/>')
        if i in labelled and n:
            parts.append(text(x + bar / 2, base - h - 6, n, 13, t["ink"], 600, "middle"))
        parts.append(text(x + bar / 2, base + 19, dt.date(2000, int(key[5:]), 1).strftime("%b"), 12,
                          t["muted"], 400, "middle"))
    parts.append(f'<path d="M24 {base + .5}H{W - 24}" stroke="{t["track"]}"/>')
    return card(f"{total} contributions in the last 12 months", parts, t)


def overview_card(s, t):
    parts, column = [], (W - 48) / 3
    figures = [(f'{s["total"]:,}', "contributions", f'since {s["since"]}'),
               (s["repos"], "repositories", f'{s["private"]} private'),
               (s["longest_streak"], "days in a row", "longest streak")]
    for i, (value, label, detail) in enumerate(figures):
        x = 24 + i * column
        parts += [text(x, 54, value, 32, t["ink"], 700), text(x, 77, label, 15, t["ink"]),
                  text(x, 95, detail, 13, t["muted"])]
    parts.append(text(24, 137, "Code by language, private repos included", 14, t["muted"]))
    langs, gap, width = s["languages"], 2, W - 48
    floor = 5
    free = width - gap * (len(langs) - 1)
    widths = [max(floor, free * share / 100) for _, share in langs]
    widths[0] -= sum(widths) - free
    x = 24
    parts.append(f'<clipPath id="r"><rect x="24" y="148" width="{width}" height="12" rx="4"/></clipPath><g clip-path="url(#r)">')
    for i, w in enumerate(widths):
        parts.append(f'<rect x="{x:.1f}" y="148" width="{w:.1f}" height="12" fill="{t["langs"][i]}"/>')
        x += w + gap
    parts.append("</g>")
    for i, (lang, share) in enumerate(langs):
        x, y = 24 + (i % 2) * width / 2, 186 + (i // 2) * 25
        parts += [f'<circle cx="{x + 5:.1f}" cy="{y - 5}" r="5" fill="{t["langs"][i]}"/>',
                  text(x + 18, y, lang, 14, t["ink"]),
                  text(x + width / 2 - 24, y, f"{share:.1f}%", 14, t["muted"], 400, "end")]
    return card(f'{s["total"]} contributions, {s["repos"]} repositories, mostly {langs[0][0]}', parts, t)


def main():
    private_token = os.environ.get("STATS_TOKEN")
    token = private_token or os.environ["GITHUB_TOKEN"]
    old = json.loads(DATA.read_text()) if DATA.exists() else {}
    new = {**old, **summarise(*contribution_days(token))}
    if new["total"] < old.get("total", 0) / 2:
        raise SystemExit("Total dropped by more than half; private contributions are probably hidden. Cards kept.")
    if private_token:
        new.update(repositories(private_token))
    if "languages" not in new:
        raise SystemExit("No language data yet: run once with STATS_TOKEN.")
    DATA.write_text(json.dumps(new, indent=2) + "\n", newline="\n")
    for name, theme in THEMES.items():
        (ASSETS / f"activity-{name}.svg").write_text(activity_card(new, theme), encoding="utf-8", newline="\n")
        (ASSETS / f"overview-{name}.svg").write_text(overview_card(new, theme), encoding="utf-8", newline="\n")
    print("languages refreshed" if private_token else "languages kept from last run")


if __name__ == "__main__":
    main()
