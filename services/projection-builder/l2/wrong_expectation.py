"""BLD-16: change one expected value of the Risk test form (the slice question of scope m001), so
that the build's publish tests fail. Used only by the image builder-wrongtest of the L2 project."""

import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    form = json.load(handle)
changed = 0
for entry in form["questions"]:
    if entry["id"] == "risk-slice":
        entry["expect"]["facts"][0]["values"]["exposure_value"] = "9.99"
        changed += 1
assert changed == 1, "the slice question is not in the test form"
with open(path, "w", encoding="utf-8") as handle:
    json.dump(form, handle, indent=2, sort_keys=True)
    handle.write("\n")
