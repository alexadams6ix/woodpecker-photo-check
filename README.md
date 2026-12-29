# Photo Check for Woodpecker CI

Stops photos that carry a GPS position, a camera serial number or no credit before they reach your website. Built on [ExifTool](https://exiftool.org/), no account and no network needed.

```yaml
steps:
  - name: photos
    image: ghcr.io/alexadams6ix/woodpecker-photo-check:1.1.0
    settings:
      paths: static
```

All settings and more examples: [docs.md](docs.md).

## Without Woodpecker

The plugin is one Python file without other packages. With ExifTool and Python 3.10 or newer installed, the settings are variables:

```sh
PLUGIN_PATHS=static PLUGIN_LOOK_FOR=location,owner python3 photo_check.py
```

It ends with 0 when all is well, 1 when a file needs a look, and 2 when a setting is wrong.

## Tests

`python3 -m unittest` makes its own small pictures and needs ExifTool. The workflow also runs the container in a real pipeline with `woodpecker-cli exec`.

---

Made by the team of [Imagera](https://imagera.ai/). MIT license. The code was written with AI assistance (Claude Code).
