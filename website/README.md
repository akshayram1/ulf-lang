# ulf landing page

Run these from the project root.

```sh
python3 -m http.server 4173 --bind 127.0.0.1 --directory website
```

Open http://127.0.0.1:4173/. The page works on a static HTTP server. Use localhost or HTTPS for clipboard and receipt checks. Keep the relative paths intact. The WebAssembly modules and source archive are already built. No install or front-end build is required to preview.

## Refresh the site

Edit [site.ulf](site.ulf) to change the page. Its C, C#, JavaScript and Python functions compile together into a native HTML generator. CSS and browser interactions live in style.css and app.js.

Run `python3 website/build.py --page` after changing the page or its assets. This checks site.ulf, writes site-check.json, renders index.html and packages ulf-website.zip. The check covers program safety and declared rules such as the bounds on ridge heights. Test the layout and interactions separately in a browser.

To render just the HTML with ulf installed, run `ulf run site.ulf > index.html` inside website. To refresh the demos, compiler download and page together, use the full build from the project root.

```sh
python3 website/build.py
node tests/website_tests.mjs
```

The build uses the local ulf compiler with Blood, Z3, Clang and wasm-ld in PATH. It compiles the three browser demos, checks receipts, runs examples, captures CLI output, refreshes agent references and creates the source download. Run the build again after editing the compiler or examples. The JavaScript smoke test uses Node 22+ and no third-party packages.

The checkout source is copied from examples/smart-bill/bill.ulf. The other interactive examples live in website/examples. The score, runtime checks, checkout and fractal call compiled ulf code. The proof and translation tabs explain pre-checked examples. The CLI panel shows recorded output.

To refresh timings, run `python3 bench/bench.py` on an idle Apple Silicon Mac with all the toolchains installed. Keep the three complete result blocks in benchmarks.txt, starting at the fib line. Check that all implementations return the same answers. Run `python3 -B -c 'from website.build import benchmark_sources; benchmark_sources()'` to update bench-code.json from the same inputs. Each workload shows twelve timings. The two Rust builds use the same source with different overflow flags. Update machine and version labels if the setup changes.

## Artwork

The built-in ImageGen tool created [wolf.png](wolf.png). The wordmark is an inline SVG. Original image prompt follows.

> Wide landscape illustration on solid pitch black #000000, a single stunning detailed electric cobalt BLUE WOLF in full galloping leap toward the RIGHT, dramatic streamlined horizontal side profile, head low, fierce white eye, pointed ears swept back, long angular muzzle, thick flowing fur, one front paw reaching way forward, powerful hind legs extended backward, entire animal visible. The back half and bushy tail of this extremely fast wolf disintegrate organically into long horizontal electric blue pixel speed trails and scattered tiny square particles that stream left into black. Iconic bold graphic. A masterwork of retro computer pixel art and 1-bit dithered screen print, meticulously hand-pixelled, highly defined fur texture in areas of Bayer ordered pixel stippling, high contrast. Limited palette pure black negative spaces, midnight blue, vivid ultramarine blue, electric blue #3885ff and a few icy white edge highlights. No other colors. Wide 2:1 panoramic composition, center the wolf large across the width, surrounded on all sides by a small margin of pure black. Nothing else, no text, no lettering, no typography, no logos, no frame, no ground or scenery, no moon, no gradients. This is a hero art asset for a programmer's site, NOT a screenshot.
