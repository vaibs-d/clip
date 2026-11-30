import re, os
os.makedirs("docs/img", exist_ok=True)
t = open("EXTRACTORS.md", encoding="utf-8").read()
b = re.findall(r"```mermaid\n(.*?)```", t, re.DOTALL)
for i, x in enumerate(b, 1):
    open(f"docs/img/diagram{i}.mmd", "w", encoding="utf-8").write(x)
print("wrote", len(b), "mmd files")
