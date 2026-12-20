// (run inside a checkout of kfchem/meno, copied to src/lib/plugins/: each manifest of meno-plugins taken by Meno's own
//  reading of a manifest, acceptManifest, as Meno would take it from the catalogue - PLUGINS_DIR names its plugins/)
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { acceptCatalogue } from "./catalogue";
import { acceptManifest } from "./manifest";

const dir = process.env.PLUGINS_DIR ?? "";
const full = process.env.CATALOGUE_FULL ?? "";

describe("meno-plugins' manifests", () => {
  it("are each taken by Meno, of the id their folder is", () => {
    const ids = readdirSync(dir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
    expect(ids.length).toBeGreaterThan(0);
    for (const id of ids) {
      const m = acceptManifest(JSON.parse(readFileSync(join(dir, id, "manifest.json"), "utf8")));
      expect(m?.id, id).toBe(id);
    }
  });

  it("each gives an entry of the full catalogue that Meno's own reader takes - one it cannot read refuses the whole list", () => {
    const ids = readdirSync(dir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
    const read = acceptCatalogue(JSON.parse(readFileSync(full, "utf8")));
    expect("why" in read ? read.why : "", "the full catalogue refused").toBe("");
    if ("why" in read) return;
    expect(read.catalogue.plugins.map((p) => p.id).sort()).toEqual([...ids].sort());
    // (an entry Meno reads as a newer Meno's is listed but cannot be added: none here may be)
    for (const p of read.catalogue.plugins) expect(p.newer, `${p.id}: read as a newer Meno's`).toBeUndefined();
  });
});
