# Third-party notices

The project source is licensed under MIT. Runtime dependencies are separate third-party works:

- [Pillow](https://github.com/python-pillow/Pillow) — MIT-CMU License.
- [MSS](https://github.com/BoboTiG/python-mss) — MIT license.
- [Requests](https://github.com/psf/requests) — Apache License 2.0.
- Requests runtime dependencies include [charset-normalizer](https://github.com/jawah/charset_normalizer) (MIT), [idna](https://github.com/kjd/idna) (BSD-3-Clause), [urllib3](https://github.com/urllib3/urllib3) (MIT), and [certifi](https://github.com/certifi/python-certifi) (MPL-2.0).
- [PyInstaller](https://github.com/pyinstaller/pyinstaller) (build-time only) uses GPL-2.0-or-later with a bootloader exception; its documentation permits distributing generated bundles under the application's own license when dependency terms are met.
- Python and Tcl/Tk are included in the executable by PyInstaller and remain under their respective upstream licenses.

The app fetches prices and artwork from the public [BSS Index API](https://bss-index.vercel.app/api/), which documents its data as values published by [BSS Values](https://bssmvalues.com/). Their site content, data, and images retain their own terms and attribution. The app does not redistribute a baked-in sticker price list.
