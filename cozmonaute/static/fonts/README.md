# Bundled fonts

The SIL Open Font License 1.1 notices identify the
[Inter](https://github.com/rsms/inter) and
[Nunito](https://github.com/googlefonts/nunito) projects.
Their headers also mention italic TTF files. This directory ships only
the two WOFF2 files below.

Fontconfig's `fc-query --format '%{family} %{variable} %{charset}\n' *.woff2`
reports variable fonts with Basic Latin coverage. The exact subset definition,
subsetting tool, upstream release, original download URL and acquisition date
are unknown for both files.

## SHA-256

These checksums identify the bundled files. Run `sha256sum *.woff2` in
this directory to compare them.

```text
3100e775e8616cd2611beecfa23a4263d7037586789b43f035236a2e6fbd4c62  inter.woff2
ba344451eab25b217a165363b1982048a5e5830a0daf36577973955a04cac793  nunito.woff2
```
