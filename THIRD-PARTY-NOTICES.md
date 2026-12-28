# Third-party notices

The original code of this project is under the MIT License (`LICENSE`), Copyright (c) 2026 Harold Alejandro
Villanueva Borda. That license does not apply to the third-party material listed here, which keeps its own
terms. In particular it does not replace or relax the GPLv3 terms of the FFmpeg build.

## Bundled in the repository

- **Inter Medium** (`font/Inter-Medium.ttf`), Copyright 2016 The Inter Project Authors,
  SIL Open Font License 1.1. License text: `font/licenses/inter/OFL.txt`.

## Added by the installer build

- **FFmpeg / FFprobe** 8.1.1 "full" build from https://www.gyan.dev/ffmpeg/builds/, licensed under the
  GNU GPL version 3 (https://www.gnu.org/licenses/gpl-3.0.html). FFmpeg source: https://ffmpeg.org/.
- **Python runtime and packages** listed in `requirements.lock`, and the **.NET runtime**, each under its
  own license.

## Distribution status: blocked

An installer built from this repository is for the builder's own use. Before giving it to anyone else:

1. Ship the GPLv3 text and provide the complete corresponding source of that exact FFmpeg build,
   including the libraries compiled into it (or a written offer), or replace it with a verified build whose
   terms can be met and update `packaging/ffmpeg-checksums.json`.
2. Include the license texts of the packaged Python packages and runtimes.
3. Check that the combined package meets all of these terms together with this project's MIT License.

This is a technical summary, not legal advice.
