"""Download the Argos Translate English->Hebrew model."""
import io, json, os, sys, urllib.request, zipfile
INDEX = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "gta-he"})
    return urllib.request.urlopen(req, timeout=300).read()
dest = sys.argv[1]
pk = [p for p in json.loads(get(INDEX)) if p.get("from_code") == "en" and p.get("to_code") == "he"]
if not pk:
    sys.exit("no en->he model in the index")
pk = max(pk, key=lambda p: [int(x) for x in p["package_version"].split(".")])
url = next(l for l in pk["links"] if l.startswith("https://"))
print("model:", url)
z = zipfile.ZipFile(io.BytesIO(get(url)))
for n in z.namelist():
    parts = n.split("/")[1:]
    if n.endswith("/") or ".." in parts or not parts:
        continue
    if parts[0] == "model" or parts == ["sentencepiece.model"]:
        out = os.path.join(dest, *parts)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(z.read(n))
for f in ("sentencepiece.model", "model/model.bin"):
    if not os.path.exists(os.path.join(dest, f)):
        sys.exit("unexpected model layout, missing " + f)
