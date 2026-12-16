# Check in CI & pre-commit

```bash
erdify-studio check [path]   # path: the input erdify reads (default: .)
```

Exits 1 with one line per problem when an entity, a foreign box (an entity of another
group connected by a relationship) or an enum erdify draws has no position in a diagram
(an enum belongs on the overview and on the group diagrams of the entities using it),
when the layout file holds entries or diagrams that no longer exist, or when there is
no layout file yet (missing or empty); the last line suggests `erdify-studio place --auto`.
Exits 0 without output when the layout is up to date, and 2 when the project, its config
or the layout file cannot be read (a model file erdify cannot parse included, whatever
`strict` says), or erdify finds no entities (set erdify's `allow_empty` to check an
empty project); an internal error also exits 2, with its traceback. Runs without a
browser, Node or network.

With `export_dir` set and the layout up to date, `check` also exits 1 when an exported
SVG is missing, out of date (e.g. a new column made a box taller) or stale (a group
that no longer exists), one line each, and suggests `erdify-studio export`. Changing
the [diagram colours](../configuration.md#diagram-colours) makes the SVGs out of date
too, until the next `export` or Save.

In GitHub Actions (any CI works the same way — install, then run `check`):

```yaml
jobs:
  erd:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.13"
      - run: pip install erdify-studio          # "erdify-studio[sql]" for SQL DDL
      - run: erdify-studio check ./src          # the path erdify reads (default: .)
```

erdify reads the model files as source text, without importing them, so the job needs
neither your project's dependencies nor a database.

With [pre-commit](https://pre-commit.com):

```yaml
repos:
  - repo: https://github.com/devsuit-berlin/erdify-studio
    rev: v0.3.0
    hooks:
      - id: erdify-studio-check
        args: [./src]                               # optional, default: .
        # additional_dependencies: ['erdify[sql]']  # for SQL DDL
```

The hook runs when a `models.py`, a `.sql` file, `erdify-layout.json` or
`pyproject.toml` changes; override `files` for other names. Deleting a file does not
trigger pre-commit hooks, so also run `erdify-studio check` (or
`pre-commit run --all-files`) in CI.

## dbt projects

Studio reads a dbt project from `target/manifest.json` (see
[Configuration](../configuration.md#dbt-projects)), which usually isn't committed. So
let dbt write it first. In GitHub Actions, replace the last two steps of the job above:

```yaml
      - run: pip install erdify-studio dbt-postgres   # your dbt adapter
      - run: dbt deps                                 # if the project uses packages
      - run: dbt parse                                # writes target/manifest.json
      - run: erdify-studio check target/manifest.json
```

`dbt parse` needs a profile (`profiles.yml`), but no working credentials or database.
The profile's schema doesn't matter, unless you set `group_by = "schema"`.

With `export_dir` set, use a `target/catalog.json` both where you export and in CI, or
in neither: `dbt docs generate` writes it, studio takes columns and types from it, and
the SVGs show them.

- **Without a catalog**, as in the job above, only the columns described in the project's
  YAML are drawn. `dbt parse` doesn't delete an old catalog on your machine, so delete it
  yourself before you export or Save.
- **With a catalog**, for all columns: run `dbt docs generate` instead of `dbt parse`, on
  your machine and in CI. It needs a working connection and the tables already built.

The `erdify-studio-check` hook can't run dbt: it would check a manifest that is missing
or older than your models, and by default it doesn't run when only a `.yml` file
changes. For pre-commit, use a local hook that runs both. It needs `sh`, and dbt and
erdify-studio installed in the active environment:

```yaml
repos:
  - repo: local
    hooks:
      - id: erdify-studio-check-dbt
        name: Check erdify-studio layout is up to date (dbt)
        entry: sh -c 'dbt parse --quiet && erdify-studio check target/manifest.json'
        language: system
        pass_filenames: false
        files: ^(models|seeds|snapshots)/|(^|/)(erdify-layout\.json|pyproject\.toml|dbt_project\.yml)$
```

Adjust `files` if your dbt project is in a subfolder or sets other `model-paths`.
