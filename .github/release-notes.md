**Alpha version {version}.** CAD for AI gives AI agents CAD tools that run on your own computer and answer in numbers.

## Install

With [uv](https://docs.astral.sh/uv/) installed:

```sh
uv tool install --python 3.14 "cad-for-ai[mcp]=={version}"
cadforai connect self-test
```

The package includes the browser viewer. Start it with `cadforai view --sample`.
Then [connect your AI](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/docs/connect.md).

## Know before you use it

- This is an alpha. For less simple parts, such as turned parts, files with several bodies or drawings with several
  layers, some operations still return a wrong number, sometimes without a warning. They are being corrected one by one.
- Check important numbers in a second way. Never rely on a "pass" alone for a part that carries a load or protects people.
- It is tested mostly on Windows. Names and defaults can still change.

## Changes

{changes}

## Files

The `.whl` file is the package that `uv` and `pip` install, and the `.tar.gz` file holds the source code. Both are the
same as on [PyPI](https://pypi.org/project/cad-for-ai/{version}/). `SHA256SUMS.txt` lists their checksums.
