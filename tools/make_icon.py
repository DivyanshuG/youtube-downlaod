"""Pull the app icon (a PNG inside web/index.html) out to build/icon.png."""
import base64
import os
import re

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
html = open(os.path.join(root, "web", "index.html"), encoding="utf-8").read()
m = re.search(r'data:image/png;base64,([A-Za-z0-9+/=]+)', html)
os.makedirs(os.path.join(root, "build"), exist_ok=True)
with open(os.path.join(root, "build", "icon.png"), "wb") as f:
    f.write(base64.b64decode(m.group(1)))
print("icon written")
