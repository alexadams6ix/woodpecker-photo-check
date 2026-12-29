# Photo Check for Woodpecker CI

Stops photos that carry a GPS position, a camera serial number or no credit before they reach your website. Built on [ExifTool](https://exiftool.org/), no account and no network needed.

```yaml
steps:
  - name: photos
    image: ghcr.io/alexadams6ix/woodpecker-photo-check:1.2.0
    settings:
      paths: static
```

All settings and more examples: [docs.md](docs.md).

## In MegaLinter

It is also a plugin for [MegaLinter](https://megalinter.io), version 11 or the beta. In your `.mega-linter.yml`:

```yaml
PLUGINS:
  - https://raw.githubusercontent.com/alexadams6ix/woodpecker-photo-check/1.2.0/mega-linter-plugin-photo-check/photo-check.megalinter-descriptor.yml
PICTURES_PHOTO_CHECK_ARGUMENTS: ["--look-for=location,owner"]
```

It runs in the Docker images of MegaLinter, not in its native mode.

## Without Woodpecker

The plugin is one Python file without other packages. With ExifTool and Python 3.10 or newer installed, the settings are variables:

```sh
PLUGIN_PATHS=static PLUGIN_LOOK_FOR=location,owner python3 photo_check.py
```

Or name the files, and it prints one finding a line:

```sh
python3 photo_check.py --look-for=location --need=credit static/team.jpg
```

It ends with 0 when all is well, 1 when a file needs a look, and 2 when a setting is wrong or a folder can't be read.

## Tests

`python3 -m unittest` makes its own small pictures and needs ExifTool. The workflow also runs the container in a real pipeline with `woodpecker-cli exec`, and the plugin in MegaLinter's own image.

---

Made by the team of [Imagera](https://imagera.ai/). MIT license. The code was written with AI assistance (Claude Code).
