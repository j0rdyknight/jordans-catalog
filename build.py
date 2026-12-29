"""Turns apps.json (a list of GitHub repos) into the files Jordans Store reads."""
import hashlib, io, json, os, pathlib, re, time, urllib.request, zipfile

SITE = "https://j0rdyknight.github.io/jordans-catalog/api/v1/"
OUT = pathlib.Path("public/api/v1")

def get(url):
    headers = {"User-Agent": "jordans-catalog"}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as r:
        return r.read()

def write(path, data):
    target = OUT / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return hashlib.sha256(data).hexdigest()

def build_app(item):
    item = {"repo": item} if isinstance(item, str) else item
    repo = re.sub(r"^https://github\.com/|/$", "", item["repo"])
    repo = "/".join(repo.split("/")[:2])
    release = json.loads(get(f"https://api.github.com/repos/{repo}/releases/latest"))
    match = item.get("match", "").lower()
    zips = [a for a in release["assets"] if a["name"].lower().endswith(".zip") and match in a["name"].lower()]
    if len(zips) != 1:
        raise ValueError(f"need exactly one .zip, found {[a['name'] for a in zips]} (add \"match\")")
    data = get(zips[0]["browser_download_url"])
    archive = zipfile.ZipFile(io.BytesIO(data))
    params = [n for n in archive.namelist() if n.endswith("sce_sys/param.json")]
    if not params:
        raise ValueError("not a PS5 app: no sce_sys/param.json in the zip")
    root = min(params, key=len)
    param = json.loads(archive.read(root).decode("utf-8-sig"))
    title = param["titleId"]
    if not re.fullmatch(r"[A-Z]{4}\d{5}", title):
        raise ValueError("unusable title ID " + title)
    local = param.get("localizedParameters", {})
    name = item.get("name") or local.get(local.get("defaultLanguage"), {}).get("titleName") or repo.split("/")[1]
    entry = {"schema": 3, "titleid": title, "name": name, "kind": item.get("kind", "app"),
             "category": item.get("category", "utilities"), "status": "available",
             "author": repo.split("/")[0], "description": item.get("description", ""),
             "version": release["tag_name"][:128], "format": "zip", "size": len(data),
             "source_repo": "https://github.com/" + repo, "artifact_url": zips[0]["browser_download_url"],
             "sha256": hashlib.sha256(data).hexdigest(), "released": release["published_at"],
             "updated": release["published_at"], "release_notes": (release.get("body") or "")[:8000]}
    if re.fullmatch(r"\d\d\.\d{3}\.\d{3}", param.get("contentVersion", "")):
        entry["content_version"] = param["contentVersion"]
    icon = root[: -len("param.json")] + "icon0.png"
    if icon in archive.namelist():
        digest = write(f"icons/{title}.png", archive.read(icon))
        entry["icon"] = entry["icon_small"] = f"{SITE}icons/{title}.png?v={digest[:16]}"
        entry["icon_hash"] = digest[:16]
    return entry

apps, failed = {}, []
for item in json.loads(pathlib.Path("apps.json").read_text()):
    try:
        entry = build_app(item)
        if entry["titleid"] in apps:
            raise ValueError("title ID already listed: " + entry["titleid"])
        apps[entry["titleid"]] = entry
        print("Listed", entry["name"], entry["version"])
    except Exception as error:
        failed.append(f"{item}: {error}")
if failed:
    # Stop here so the last good catalogue stays online.
    raise SystemExit("Not published:\n" + "\n".join(failed))

dump = lambda v: json.dumps(v, separators=(",", ":"), ensure_ascii=False).encode()
files = {f"apps/{t}.json": write(f"apps/{t}.json", dump(e)) for t, e in apps.items()}
files["index.json"] = write("index.json", dump({"schema": 3, "apps": list(apps.values())}))
files["versions.json"] = write("versions.json", dump({"schema": 3, "apps": {t: {"content_version": e.get("content_version", "")} for t, e in apps.items()}}))
write("manifest.json", dump({"schema": 3, "sequence": int(time.time()), "commit": os.environ.get("GITHUB_SHA", "local"), "files": files}))
