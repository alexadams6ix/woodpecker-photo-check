---
name: Photo Check
description: Stop photos that carry a GPS position, a camera serial number or no credit before they reach your website
author: Imagera
tags: [images, photos, exif, gps, privacy, metadata, copyright, static site]
icon: https://raw.githubusercontent.com/alexadams6ix/woodpecker-photo-check/main/icon.svg
containerImage: ghcr.io/alexadams6ix/woodpecker-photo-check
containerImageUrl: https://github.com/alexadams6ix/woodpecker-photo-check/pkgs/container/woodpecker-photo-check
url: https://github.com/alexadams6ix/woodpecker-photo-check
---

A phone writes the place into every photo. Commit that photo to a website, and anybody can read where the author lives. This plugin reads the pictures and videos in your repository and fails the step when one of them says too much, or says too little about who made it.

It reads files with [ExifTool](https://exiftool.org/). Everything happens inside the container: no account, no network.

## Settings

| Settings Name  | Default    | Description |
| -------------- | ---------- | ----------- |
| `paths`        | _all_      | Folders, files or patterns to look at, for example `static,content/**/*.jpg`. `*` stays in one folder, `**` goes through all of them. A plain name that is not there stops the step. |
| `skip`         | _none_     | Folders, files or patterns to leave out. `.git` and `node_modules` are always left out. |
| `changed_only` | `false`    | Look only at the files of this push or pull request. If Woodpecker doesn't list them (a manual or cron run, more than 500 files), everything is looked at. |
| `look_for`     | `location` | What a file must not carry: `location` (GPS position), `owner` (serial number of camera or lens, name of the camera's owner). `nothing` switches this off. |
| `need`         | _none_     | What a file must carry: `credit` (who made it), `copyright`, `ai_mark` (the IPTC note that says AI made it). |
| `ai_pictures`  | _none_     | Folders with AI pictures. The files there need the `ai_mark`, the others don't. |
| `clean`        | `false`    | Take out what `look_for` finds, in this workspace, before the next step builds or uploads. Your repository stays as it was. |
| `warn_only`    | `false`    | Report, but never fail the step. |

It looks at JPEG, PNG, WebP, HEIC, AVIF, TIFF, GIF, DNG, MP4, MOV and M4V. A file that can't be read is reported too: often it is a Git LFS pointer.

## Examples

Stop a pull request that brings a photo with a position:

```yaml
steps:
  - name: photos
    image: ghcr.io/alexadams6ix/woodpecker-photo-check:1.2.0
    settings:
      paths: static
      changed_only: true
    when:
      event: pull_request
```

Clean the photos for the website, and ask for a credit on each one:

```yaml
steps:
  - name: photos
    image: ghcr.io/alexadams6ix/woodpecker-photo-check:1.2.0
    settings:
      paths: static/team,static/press
      look_for: location,owner
      need: credit
      clean: true

  - name: build
    image: hugomods/hugo:exts
    commands:
      - hugo --minify
```

The log names each file and what is wrong with it:

```text
▶  static/team/anna.heic
   carries the place where it was taken
▶  Result
1 of 38 files need a look.
```

## Good to know

- **The log never shows the position, the serial number or a name.** Logs are often public.
- `location` means coordinates. A city typed into a caption field is left alone.
- Clips inside a file are read too: motion photos, and the track in which action cameras and drones write down where they are.
- `clean` changes only the notes inside a file. The picture is not compressed again. What can't be taken out, such as a drone's track, is reported and the file stays as it was.
- With `owner`, `clean` also removes the camera maker's own notes when the serial number stands there. DNG files keep them, because they are needed to develop the picture.
- A position that is already in your Git history stays there. Cleaning the newest version doesn't change that.
- Settings and files are treated as untrusted: no setting runs a command, nothing is loaded from the workspace, links that lead out of it are not followed, and the log never repeats a setting. The plugin takes no secrets.

Made by the team of [Imagera](https://imagera.ai/). MIT license. The code was written with AI assistance (Claude Code).
