import base64, zlib, sys, re, os, urllib.request

# The corporate proxy, read from the environment and never written here. This
# held a URL with the username and password inline, which put a live credential
# in a file in a git working tree - so it is now HTTPS_PROXY / HTTP_PROXY like
# every other tool in the repo, and the one that was in here needs rotating.
PROXY = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
if not PROXY:
    sys.exit("set HTTPS_PROXY (http://user:pass@azproxy.rakbank.co.ae:8800) first "
             "- percent-encode any @ or : in the password")
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})
)

def kroki_url(diagram_type, fmt, source):
    data = zlib.compress(source.encode("utf-8"), 9)
    enc = base64.urlsafe_b64encode(data).decode("ascii")
    return f"https://kroki.io/{diagram_type}/{fmt}/{enc}"

def extract_mermaid(md_path):
    text = open(md_path, encoding="utf-8").read()
    blocks = re.findall(r"```mermaid\n(.*?)```", text, re.DOTALL)
    return blocks

blocks = extract_mermaid("EXTRACTORS.md")
print(f"found {len(blocks)} mermaid blocks")
os.makedirs("docs/img", exist_ok=True)
for i, src in enumerate(blocks, 1):
    url = kroki_url("mermaid", "png", src)
    out = f"docs/img/diagram{i}.png"
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/124.0 Safari/537.36",
            "Accept": "image/png,image/*,*/*",
        })
        with opener.open(req, timeout=90) as r:
            content = r.read()
        with open(out, "wb") as f:
            f.write(content)
        print(f"diagram{i}: {len(content)} bytes -> {out}")
    except Exception as e:
        body = ""
        if hasattr(e, "read"):
            try:
                body = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                pass
        print(f"diagram{i}: FAIL {e} {body}")
