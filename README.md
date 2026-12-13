# CAD_For_AI

CAD tools made by AI, for AI agents. Exact B-rep and mesh modelling, 2D sketches, measurements, manufacturing
checks, standard parts, slicing, G-code analysis and FE. Every tool returns compact JSON numbers, so an agent works
with numbers instead of pictures. 3D printing is one domain among many.

**Status: in development, not released.** Nothing is on PyPI yet and the interfaces can still change. A live 3D
viewer, for the humans who watch their AI work, is planned.

- Docs for AI readers: [docs/domains](docs/domains) (what each part of the toolkit does) and
  [docs/plugins](docs/plugins) (how to extend it).

## What exists today

- The core: one registry of ops, served to Python, the `cadforai` command line, pipelines and an MCP server.
- Built and tested: sketches, meshes, basic measurements, pipelines, plugins and the agent/MCP layer.
- In progress: file exchange, B-rep parts, manufacturing checks, advanced measurements, slicing, G-code, printing,
  mechanisms, standard parts and FE.

## Try it from a clone

```
uv venv --python 3.14
uv pip install -e ".[dev]"
cadforai ops
```

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
