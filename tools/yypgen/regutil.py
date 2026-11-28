#!/usr/bin/env python3
"""yypgen shared registration helpers — textual .yyp/resource_order insertion.

The insertion discipline mirrors generate.register_enum_decls + tiles.py:
textual edits against the scaffold's exact byte-shape (2-space indent,
trailing-comma lenient json), never a json round-trip — the scaffold files
are the format template and must survive byte-shape. Extracted here so the
task-6 modules (fonts/shaders/steamstub) share one implementation; tiles.py
keeps its own copies untouched (compile-proven, frozen).

Marker invariants (build-order assumption): the resources-array and
Folders-array close markers are unique in the scaffold .yyp and remain unique
because every inserter appends BEFORE them. Verified by count!=1 loud
failures at each step.
"""

import json
import os
import re


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def insert_yyp_resources(yyp_path, entries, report):
    """Append resource id entries before the resources-array close.
    entries: [(name, relpath), ...]. Returns True on success."""
    s = open(yyp_path, encoding="utf-8").read()
    marker = '\n  ],\n  "resourceType": "GMProject"'
    if s.count(marker) != 1:
        report["unmapped"].append(
            {"kind": "yyp-structure", "file": "void_stranger.yyp",
             "why": "resources-array end marker count %d != 1" % s.count(marker)})
        return False
    text = ""
    for name, rel in entries:
        text += (',\n    {\n      "id": {\n        "name": "%s",\n'
                 '        "path": "%s"\n      }\n    }' % (name, rel))
    s = s.replace(marker, text + marker)
    with open(yyp_path, "w", encoding="utf-8") as f:
        f.write(s)
    return True


def append_resource_order(ro_path, entries, report):
    """Append entries to ResourceOrderSettings with increasing order values.
    entries: [(name, relpath), ...]. Returns True on success."""
    s = open(ro_path, encoding="utf-8").read()
    tail = "\n  ]\n}"
    if not s.endswith(tail):
        report["unmapped"].append(
            {"kind": "resource-order-structure", "file": "void_stranger.resource_order",
             "why": "file does not end with the expected array close"})
        return False
    ro = parse_lenient(ro_path)
    nxt = max(e["order"] for e in ro["ResourceOrderSettings"]) + 1
    text = ""
    for k, (name, rel) in enumerate(entries):
        text += (',\n    {\n      "name": "%s",\n      "order": %d,\n'
                 '      "path": "%s"\n    }' % (name, nxt + k, rel))
    s = s[:-len(tail)] + "," + text.lstrip(",") + tail
    with open(ro_path, "w", encoding="utf-8") as f:
        f.write(s)
    return True


def register_folder(yyp_path, ro_path, outdir, folder_name, report):
    """Add a GMFolder to the .yyp Folders list + resource_order
    FolderOrderSettings + the legacy folders/*.yy mirror file (scaffold
    convention). Idempotent: a folder already present in Folders is a no-op
    success (three task-6 modules share the registration entry point and any
    of them may run first in tests)."""
    yy = parse_lenient(yyp_path)
    existing = set(f.get("name") for f in yy.get("Folders", []))
    if folder_name in existing:
        return True

    folder_yy = {
        "$GMFolder": "",
        "%Name": folder_name,
        "folderPath": "folders/%s.yy" % folder_name,
        "name": folder_name,
        "resourceType": "GMFolder",
        "resourceVersion": "2.0",
    }
    with open(os.path.join(outdir, "folders", folder_name + ".yy"), "w",
              encoding="utf-8") as f:
        json.dump(folder_yy, f, indent=2)
        f.write("\n")

    s = open(yyp_path, encoding="utf-8").read()
    marker = '\n  ],\n  "ForcedPrefabProjectReferences"'
    if s.count(marker) != 1:
        report["unmapped"].append(
            {"kind": "yyp-structure", "file": "void_stranger.yyp",
             "why": "Folders-array end marker count %d != 1" % s.count(marker)})
        return False
    entry = (',\n    {\n      "$GMFolder": "",\n      "%%Name": "%s",\n'
             '      "folderPath": "folders/%s.yy",\n      "name": "%s",\n'
             '      "resourceType": "GMFolder",\n      "resourceVersion": "2.0"\n    }'
             % (folder_name, folder_name, folder_name))
    s = s.replace(marker, entry + marker)
    with open(yyp_path, "w", encoding="utf-8") as f:
        f.write(s)

    s = open(ro_path, encoding="utf-8").read()
    fos_end = s.find('\n  ],\n  "ResourceOrderSettings"')
    if fos_end < 0:
        report["unmapped"].append(
            {"kind": "resource-order-structure", "file": "void_stranger.resource_order",
             "why": "FolderOrderSettings end not found"})
        return False
    ro = parse_lenient(ro_path)
    nxt = max(e["order"] for e in ro["FolderOrderSettings"]) + 1
    entry = (',\n    {\n      "name": "%s",\n      "order": %d,\n'
             '      "path": "folders/%s.yy"\n    }' % (folder_name, nxt, folder_name))
    s = s[:fos_end] + entry + s[fos_end:]
    with open(ro_path, "w", encoding="utf-8") as f:
        f.write(s)
    return True
