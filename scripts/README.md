# Scripts used to build Cornucopia

## Pipeline helpers

The added Dependabot, dependency-safety and release-control logic calls Python modules in [ci](ci), not PR-controlled scripts.
Dependency-safety workflows invoke those helpers through the local
[dependency-safety composite Action](../.github/actions/dependency-safety/README.md).
The wrapper preserves command outputs and inherits environment variables; callers still manage trusted checkouts,
scanner installation, permissions, caches, and artifact uploads.
Trusted preparation/reporting jobs use the base revision; nightly approval uses the scheduled workflow revision.
Release preparation/verification/publication use the workflow's source SHA. Only version-tag pushes trigger
releases; manual dispatch is not supported, and helpers reject non-tag events before making API calls.
For tagged releases the pushed tag must already exist and resolve to an ancestor of master; helpers never move tags
and reuse drafts by exact tag name. Master pushes prepare a separate pre-release draft and atomically create its
unique `pre-release-<run-id>` tag; reruns reuse only a matching unpublished draft and commit. Both pipelines build
from the prepared commit, verify the draft identity and upload assets and SBOMs before publication.
Existing converter commands remain unchanged.
Tests follow the repository's `unittest` conventions under [tests/scripts/ci](../tests/scripts/ci).
They are included in the existing recursive discovery under `tests/scripts`, so the pipeline unit tests run
together with the other Python unit tests. Use `-t .` to qualify test modules under `tests.scripts` and avoid
collisions with source packages when legacy tests modify the import path.
The small Elixir AST validator is embedded in the Python Hex helper because Mix lockfiles must be parsed using
Elixir syntax without executing their contents or loading the PR's project.

```bash
pipenv run python -m unittest discover -s tests/scripts -t . -p "*_utest.py"
pipenv run python -m unittest discover -s tests/scripts -t . -p "*_itest.py"
pipenv run coverage run -m unittest discover -s tests/scripts -t . -p "*_*test.py"
pipenv run coverage report --fail-under=95 scripts/ci/*.py
pipenv run black --line-length=120 --check scripts/ci tests/scripts/ci
pipenv run mypy --strict scripts/ci tests/scripts/ci
pipenv run python -m scripts.ci.workflow_policy
```

Native Hex integration tests require Elixir 1.18 or newer; the Hex scan job runs them after installing Elixir.
The existing converter CI enforces 95% pipeline-helper coverage, Black formatting and strict mypy checks.
Changes to the Actions allowlist in [workflow_policy.py](ci/workflow_policy.py) require the same review as workflows.

Regenerate the scanner lock in a trusted environment after reviewing dependency updates:

```bash
uv pip compile --python-version 3.12 --generate-hashes --only-binary=:all: --index-url https://pypi.org/simple scripts/ci/guarddog-requirements.in -o scripts/ci/guarddog-requirements.txt
```

Install the result with `pip install --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r scripts/ci/guarddog-requirements.txt`.
Dependabot monitors this directory, and scanner requirements are eligible for automatic approval.
The existing scanner from the base revision reviews these updates; review scanner changes carefully because
the updated dependencies run in later safety checks.
The Elixir Vet runner is declared in [ci/vet-scanner/mix.exs](ci/vet-scanner/mix.exs) with a committed
[mix.lock](ci/vet-scanner/mix.lock). Regenerate that lock in a trusted environment when updating Vet, and keep
the `vet-scanner-version` Action input and scanner project dependency on the same exact release.
Configure exact repository-relative approval paths in `ALLOWED_DEPENDENCY_FILES` in the
[Dependabot eligibility workflow](../.github/workflows/dependabot-auto-merge.yml). Changes to this list
require workflow-level review.
All current workflow files are eligible, including the approval and safety workflows; new workflows must be
added explicitly. The approval policy checks allowed paths and dependency metadata.
After deploying policy or scanner changes, trigger a fresh PR event so both workflows evaluate the current revision.
Docker and Docker Compose files are eligible by path, but the safety gate does not scan container images.
Unsupported dependency-graph entries may require manual review; coverage warnings alone do not block approval.

The dependency-safety workflow configures GuardDog to block the gate when its native `risk_score.score`
is at least 7.0/10. The threshold and scanner inventory are passed to the
[dependency-safety Action](../.github/actions/dependency-safety/README.md) as inputs.
Raw heuristic matches and scores below the configured threshold are informational.
The GuardDog audit artifact retains all matched rules and available native `risk_score` and `risks` data;
the reporting job reads that artifact directly to avoid Actions job-output size limits.
Vet 0.1.0 runs in a separate job when the Copi lockfile changes. It fetches verified, exact-version Hex
tarballs into a temporary project and statically scans their source with its risk threshold set to 50/100;
the PR's `mix.exs` and target dependency build hooks are not executed.
PR comments summarize informational matches and show at most 50 blocking packages.
Missing or invalid risk assessments and scanner failures produce explicit coverage warnings.
Hex advisory findings block the gate only when the SARIF rule's security-severity score is 9.0 or above
(critical). Other advisories remain visible in PR comments and audit evidence; missing or invalid severity
is reported as an unknown-severity warning and does not block. Retired packages, policy-denied packages,
and separate unsafe-source manual-review requirements still block the gate.
Nightly approval and auto-merge consume the successful dependency-safety status and workflow for the exact PR
head/base revisions.

## Building the Cornucopia Card Decks

The release workflow uses the converter to build the printable release files.
For the tag-push and publication steps, see the repository's
[Release process](../README.md#release-process). To produce files locally, use
the [convert.py](convert.py) script:

```bash
(cornucopia) ➜  cornucopia git:(master) ✗ python ./scripts/convert.py --help
usage: convert.py [-h] [-i INPUTFILE] [-v VERSION] [-o OUTPUTFILE] [-p] [-d] [-l LANGUAGE] [-t TEMPLATE] [-e EDITION]
                  [-lt LAYOUT]

Tool to output OWASP Cornucopia playing cards into different file types and languages.
Example usage: $ scripts/convert.py --pdf -lt guide -l es -v 2.2
Example usage: $ scripts/convert.py -t tarot -l en -lt cards  -v 5.0 -e eop -i ./resources/templates/eop_ver_cards_tarot_lang.idml -o ./output/eop-5.0-cards-en.idml
Example usage: c:\cornucopia\scripts\convert.py -t bridge -lt cards -l fr -v 2.2 -o 'my_output_folder\owasp_cornucopia_edition_version_layout_language_template.idml'

options:
  -h, --help            show this help message and exit
  -i INPUTFILE, --inputfile INPUTFILE
                        Input (template) file to use.
                        Default=resources\templates\owasp_cornucopia_edition_ver_layout_document_template_lang.(docx|idml)
                        Template type is dependent on the file (-o) specified.
  -v VERSION, --version VERSION
                        Output version to produce. [`all`, `latest`, `1.0`, `1.1`, `2.2`, `3.0`]
                        For the Website edition:
                        Version 3.0 will deliver cards mapped to ASVS 5.0
                        Version 2.2 and 2.0x will deliver cards mapped to ASVS 4.0
                        For the Mobile edition:
                        Version 1.1 and 1.0x will deliver cards mapped to MASVS 2.0
                        Version all will deliver all versions of cornucopia
                        Version latest will deliver the latest deck versions of cornucopia
                        You can also specify another version explicitly if needed. If so, there needs to be a yaml file in the source folder where the name contains the version code. Eg. edition-template-ver-lang.yaml
  -o OUTPUTFILE, --outputfile OUTPUTFILE
                        Specify a path and name of output file to generate. (caution: existing file will be overwritten).
                        Eg. output\owasp_cornucopia_edition_ver_layout_document_template_lang.(docx|pdf|idml)
  -p, --pdf             Whether to generate a pdf in addition to the printable document. Does not generate a pdf by default. Only docx can be converted to pdf for the moment.
  -d, --debug           Output additional information to debug script
  -l LANGUAGE, --language LANGUAGE
                        Output language to produce. [`en`, `es`, `fr`, `nl`, `no_nb`, `pt_br`, `pt_pt`, `it`, `ru`, `uk`, `hi`] you can also specify your own language file. If so, there needs to be a yaml file in the source folder where the name ends with the language code. Eg. edition-template-ver-lang.yaml
  -t TEMPLATE, --template TEMPLATE
                        From which template to produce the document. [`bridge` or `tarot`]
                        Templates need to be added to ./resource/templates or specified with (-i or --inputfile)
                        Bridge cards are 2.25 x 3.5 inch and have the mappings printed on them,
                        tarot cards are 2.75 x 4.75 (71 x 121 mm) inch large.
                        You can also specify your own template. If so, there needs to be a file in the templates folder where the name contains the template code. Eg. owasp_cornucopia_edition_ver_layout_template_lang.idml
  -e EDITION, --edition EDITION
                        Output decks to produce. [`all`, `webapp` or `mobileapp`]
                        The various Cornucopia decks. `web` will give you the Website App edition.
                        `mobileapp` will give you the Mobile App edition.
                        You can also specify your own edition. If so, there needs to be a yaml file in the source folder where the name contains the edition code. Eg. edition-template-ver-lang.yaml
  -lt LAYOUT, --layout LAYOUT
                        Document layouts to produce. [`all`, `guide`, `leaflet` or `cards`]
                        The various Cornucopia document layouts.
                        `cards` will output the high quality print card deck.
                        `guide` will generate the docx guide with the low quality print deck.
                        `leaflet` will output the high quality print leaflet.
                        You can also specify your own layout. If so, there needs to be a yaml file in the source folder where the name contains the layout code. Eg. edition-layout-ver-lang.yaml
```

### Generating an IDML Card Template

The `template` command builds a card template from a card YAML file instead of
editing one by hand. It writes an IDML package with one page per card, the
Jokers when the deck has them, and a card back, and it fills the frames with the
same `${...}` placeholders the converter replaces, so the file it writes can be
passed straight back to `convert.py`.

```bash
(cornucopia) ➜  cornucopia python ./scripts/convert.py template \
    -y source/webapp-cards-3.0-en.yaml -l tarot -o output/owasp_cornucopia_webapp_3.0_en_cards_template.idml
```

- `-y`/`--yaml` is the card YAML to read. Its `meta` block names the edition,
  version and language, and its `suits` decide how many pages the template has.
- `-l`/`--layout` picks the card size: `tarot` (70 x 120 mm) or `bridge`
  (57.15 x 88.9 mm).
- `-o`/`--output` is the IDML file to write.
- `--preview` also renders the layout to a PDF with the placeholders filled from
  the YAML. Use it to check the layout and the text fitting without opening
  InDesign. The PDF checks the geometry, it is not a substitute for opening the
  template in InDesign.

A deck can have one to six suits of up to thirteen cards each, plus up to two
Jokers. Suits take a colour from a fixed palette in deck order, and the Jack,
Queen and King get a 50 percent tint of that colour behind the text. The
description frame is sized from the card text, so a long description is set
smaller instead of overset.

## Additional Utility Scripts

### Converting CAPEC Data

The `scripts/convert_capec.py` script converts CAPEC (Common Attack Pattern Enumeration and Classification) JSON data into Markdown format for the Cornucopia website taxonomy.

```bash
python ./scripts/convert_capec.py --help
usage: convert_capec.py [-h] [-o OUTPUT_PATH] [-i INPUT_PATH] [-d] [-y]
Convert CAPEC JSON to Cornucopia format

options:
  -h, --help            show this help message and exit
  -o OUTPUT_PATH, --output-path OUTPUT_PATH
                        Directory to store converted CAPEC files
  -i INPUT_PATH, --input-path INPUT_PATH
                        Path to read CAPEC JSON files from
  -d, --debug           Output additional information to debug script
  -y, --yes             Automatically answer yes to deleting a non-empty output folder
```

**Example usage:**

```bash
# Convert CAPEC data using default paths
python scripts/convert_capec.py

# Convert with custom input and output paths
python scripts/convert_capec.py -i data/capec-3.9/3000.json -o cornucopia.owasp.org/data/taxonomy/en/CAPEC-3.9

# Enable debug logging
python scripts/convert_capec.py -d
```

**Default paths:**

- Input: `cornucopia.owasp.org/data/capec-3.9/3000.json`
- Output: `cornucopia.owasp.org/data/taxonomy/en/CAPEC-3.9/`

The script creates individual Markdown files for each CAPEC attack pattern with descriptions and links to the official CAPEC database.

### Converting CAPEC Mappings to ASVS Format

The `scripts/convert_capec_map_to_asvs_map.py` script processes webapp-mappings YAML files and generates a consolidated CAPEC-to-ASVS (Application Security Verification Standard) mapping file.

```bash
python ./scripts/convert_capec_map_to_asvs_map.py --help
usage: convert_capec_map_to_asvs_map.py [-h] [-i INPUT_PATH] -v VERSION -e EDITION [-o OUTPUT_PATH] [-d]

Convert webapp-mappings YAML to CAPEC-to-ASVS mapping format

options:
  -h, --help            show this help message and exit
  -i INPUT_PATH, --input-path INPUT_PATH
                        Path to input webapp-mappings YAML file
  -o OUTPUT_PATH, --output-path OUTPUT_PATH
                        Directory to save converted CAPEC-to-ASVS mapping and ASVS-to-CAPEC mapping YAML files
  -v VERSION, --version VERSION
                        Version of Cornucopia (required, e.g., 3.0)
  -e EDITION, --edition EDITION
                        Edition of Cornucopia (required, e.g., webapp or mobileapp)
  -d, --debug           Output additional information to debug script
```

**Example usage:**

```bash
# Convert mappings using default paths
python scripts/convert_capec_map_to_asvs_map.py -v 3.0 -e webapp

# Convert with custom input and output paths
python scripts/convert_capec_map_to_asvs_map.py -v 3.0 -e webapp -i source/webapp-mappings-3.0.yaml -o tmp/output

# Enable debug logging
python scripts/convert_capec_map_to_asvs_map.py -v 3.0 -e webapp -d
```

**Default paths:**

- Input: `<output directory>/<edition>-mappings-<version>.yaml`
- Output directory: `source/`, where `<edition>-capec-<version>.yaml` and `<edition>-asvs-<version>.yaml` are written

The script:

1. Reads CAPEC mappings from the `suits -> cards -> capec_map` structure
2. Merges all OWASP ASVS requirements for each unique CAPEC code
3. Outputs a unified YAML file mapping CAPEC codes to their associated ASVS requirements

**Output format:**

```yaml
54:
  owasp_asvs: [4.3.2, 13.2.2, 13.4.1, ...]
116:
  owasp_asvs: [13.2.2, 15.2.3, ...]
```

### Enriching CAPEC Mappings with Names

The `scripts/capec_map_enricher.py` script enriches CAPEC-to-ASVS mapping files by adding descriptive names from the CAPEC JSON catalog to each CAPEC entry.

```bash
python ./scripts/capec_map_enricher.py --help
usage: capec_map_enricher.py [-h] [-c CAPEC_JSON] [-i INPUT_PATH] [-v VERSION] [-e EDITION]
                              [-s SOURCE_DIR] [-o OUTPUT_PATH] [-d]

Enrich CAPEC mappings with names from CAPEC JSON catalog

options:
  -h, --help            show this help message and exit
  -c CAPEC_JSON, --capec-json CAPEC_JSON
                        Path to CAPEC JSON file (3000.json)
  -i INPUT_PATH, --input-path INPUT_PATH
                        Path to input CAPEC mapping YAML file (overrides edition/version)
  -v VERSION, --version VERSION
                        Version of the CAPEC mapping file (e.g., 3.0)
  -e EDITION, --edition EDITION
                        Edition of the CAPEC mapping file (e.g., webapp or mobileapp)
  -s SOURCE_DIR, --source-dir SOURCE_DIR
                        Source directory containing CAPEC mapping files
  -o OUTPUT_PATH, --output-path OUTPUT_PATH
                        Path to save enriched CAPEC mapping YAML file (default: overwrites input)
  -d, --debug           Output additional information to debug script
```

**Example usage:**

```bash
# Enrich using default paths
python scripts/capec_map_enricher.py

# Enrich with custom input and output paths
python scripts/capec_map_enricher.py -i source/webapp-capec-3.0.yaml -o source/webapp-capec-3.0-enriched.yaml

# Enrich specific edition and version
python scripts/capec_map_enricher.py -e webapp -v 3.0

# Enable debug logging
python scripts/capec_map_enricher.py -d
```

**Default paths:**

- CAPEC JSON: `cornucopia.owasp.org/data/capec-3.9/3000.json`
- Input: `source/edition-capec-latest.yaml` (or `source/edition-capec-version.yaml` if version specified)
- Output: Same as input (overwrites by default)

The script:

1. Extracts CAPEC ID and Name from the JSON catalog (`Attack_Pattern_Catalog -> Attack_Patterns -> Attack_Pattern`)
2. Loads existing CAPEC-to-ASVS mappings from YAML file
3. Enriches each CAPEC entry by adding a `name` field alongside the existing `owasp_asvs` mappings
4. Saves the enriched mappings back to YAML format

**Input format:**

```yaml
54:
  owasp_asvs: [4.3.2, 13.2.2, 13.4.1]
116:
  owasp_asvs: [13.2.2, 15.2.3]
```

**Output format:**

```yaml
54:
  name: "Session Credential Falsification through Prediction"
  owasp_asvs: [4.3.2, 13.2.2, 13.4.1]
116:
  name: "Excavation"
  owasp_asvs: [13.2.2, 15.2.3]
```

### Converting MASTG and MASWE Mappings

The `scripts/convert_mastg_map.py` script extracts MASTG beta-test references and MASWE threat and attack metadata for the Mobile App Edition.

```bash
python scripts/convert_mastg_map.py --help
usage: convert_mastg_map.py [-h] [-i INPUT_PATH] [--maswe-input-path MASWE_INPUT_PATH] [-v VERSION] [-e EDITION]
                            [-o OUTPUT_PATH] [-d]

Convert MASTG beta-test metadata to a Cornucopia mapping

options:
  -h, --help            show this help message and exit
  -i INPUT_PATH, --input-path INPUT_PATH
                        Path to an existing MASTG repository checkout
  --maswe-input-path MASWE_INPUT_PATH
                        Path to an existing MASWE repository checkout
  -v VERSION, --version VERSION
                        Cornucopia version, for example 2.0
  -e EDITION, --edition EDITION
                        Cornucopia edition, for example mobileapp
  -o OUTPUT_PATH, --output-path OUTPUT_PATH
                        Directory to save the generated MASTG mapping YAML file
  -d, --debug           Output additional diagnostic information
```

**Example usage:**

```bash
# Convert using local MASTG and MASWE repository checkouts
pipenv run python scripts/convert_mastg_map.py -i ../mastg --maswe-input-path ../maswe

# Convert using custom output directory
pipenv run python scripts/convert_mastg_map.py -i ../mastg --maswe-input-path ../maswe -o source
```

**Default paths:**

- MASTG input: a temporary shallow clone of `https://github.com/owasp/mastg.git`
- MASWE input: a temporary shallow clone of `https://github.com/owasp/maswe.git`
- Output: `source/mobileapp-mastg-2.0.yaml` and `source/mobileapp-maswe-2.0.yaml`

### Enriching Mobile App Mappings

The [`scripts/enrich_mobileapp_mappings/`](enrich_mobileapp_mappings/) module adds MASTG, MASWE, MASVS, threat, and attack-vector metadata to Mobile App Edition card mappings. Its package README documents the module layout, enrichment rules, and validation commands.

```bash
python -m scripts.enrich_mobileapp_mappings --help
```

**Example usage:**

```bash
# Enrich the default Mobile App Edition mapping file in place
pipenv run python -m scripts.enrich_mobileapp_mappings

# Enrich an explicit mapping file and write to a new path
pipenv run python -m scripts.enrich_mobileapp_mappings -i source/mobileapp-mappings-2.0.yaml \
  --mastg-path source/mobileapp-mastg-2.0.yaml --maswe-path source/mobileapp-maswe-2.0.yaml \
  -o source/mobileapp-mappings-2.0-enriched.yaml
```

**Default paths:**

- Input: `source/mobileapp-mappings-2.0.yaml`
- MASTG metadata: `source/mobileapp-mastg-2.0.yaml`
- MASWE metadata: `source/mobileapp-maswe-2.0.yaml`
- Output: overwrites the input mapping file

For each card, the module matches `owasp_maswe` values against MASWE codes in
`mobileapp-maswe-2.0.yaml` and writes the source-ordered, deduplicated union of
their `owasp_masvs` values. Missing legacy MASWE codes are reported as
warnings and do not create invented mappings.

## Contributing to Development

### LibreOffice Installation

LibreOffice is required to convert `.docx` files to `.pdf` format.

- **Windows**: `winget install -e --id TheDocumentFoundation.LibreOffice`
- **Mac OS X**: `brew install --cask libreoffice`
- **Ubuntu**: `sudo apt update && sudo apt install libreoffice`

### Dev setup for the Cornucopia Converter

For copi.owasp.org and cornucopia.owasp.org see separate README.md
On Mac OSX and Ubuntu you may not need to go through all of these steps, but this should at least be a bulletproof way of getting started.

    pip install -r requirements.txt --user
    # To get path to your python executable, you can
    # python -c "import os, sys; print(os.path.dirname(sys.executable))" 
    python -m pipenv shell --python "{path to python}"
    python -m pip install -r requirements.txt
    python -m pipenv install --dev


### Coding style 

Before you push your changes please format files with

```bash
make fmt
```

#### Make Targets on Windows

The `make` targets use Bash and the Unix Docker socket. They run directly on Ubuntu and macOS. On Windows, run `make` only from a WSL2 distribution with Docker Desktop WSL integration enabled; PowerShell and Command Prompt do not support these targets.

To set up a WSL2 development environment, install a distribution with `wsl --install`, then install the prerequisites inside that distribution:

```bash
sudo apt update
sudo apt install --yes make git-lfs
git lfs install
```

#### Coding Style Check on Windows

Install shfmt

    winget install --id=mvdan.shfmt  -e

Run Coding Style Check

    shfmt -l -w .
    pipenv run black --line-length=120 .
    pipenv run flake8 --max-line-length=120 --max-complexity=10 --ignore=E203,W503 --exclude ./.venv/
    pipenv run mypy --namespace-packages --strict ./scripts/

### Docker container

You may run the converter inside a docker container. This is useful if you do not want to install all dependencies on your local machine and not worry about permission issues.
You can also run the converter inside a docker container. To build the container run:

```powershell
docker build --target pipenv `
  --build-arg user_id=1000 `
  --build-arg group_id=1000 `
  --build-arg home=/home/builder `
  --build-arg workdir=/workspace `
  -t cornucopia-converter .
```

To install dependencies inside the container run:

```powershell
    docker run --rm -v ${PWD}:/workspace cornucopia-converter run pip install -r requirements.txt
    docker run --rm -v ${PWD}:/workspace cornucopia-converter install --dev
```

To login to the container and mount the current working directory inside the container run:

```powershell
    docker run --rm -it --entrypoint "/bin/bash" -v ${PWD}:/workspace cornucopia-converter
```

Run the converter tests inside the container:

```powershell

    #unit tests
    docker run --rm -v ${PWD}:/workspace cornucopia-converter run coverage run --append --branch --omit "*_?test.py,*/.local/*" --module unittest discover --verbose --start-directory "tests/scripts" --top-level-directory . --pattern "*_utest.py"

    #integration tests
    docker run --rm -v ${PWD}:/workspace cornucopia-converter run coverage run --append --branch --omit "*_?test.py,*/.local/*" --module unittest discover --verbose --start-directory "tests/scripts" --top-level-directory . --pattern "*_utest.py"

    #See code coverage
    docker run --rm -v ${PWD}:/workspace cornucopia-converter run coverage report scripts/convert.py

```

### Static analysis

run static analysis checks

```bash
make static-check
```

### Tests

run all available smoke, unit and integration tests

```bash
make test
```

#### Testing on windows

Unit tests:

    pipenv run coverage run --append --branch --omit "*_?test.py,*/.local/*" --module unittest discover --verbose --start-directory "tests/scripts" --top-level-directory . --pattern "*_utest.py"

Integration tests:

    pipenv run coverage run --append --branch --omit "*_?test.py,*/.local/*" --module unittest discover --verbose --start-directory "tests/scripts" --top-level-directory . --pattern "*_itest.py"

###  Code coverage

check that your code have sufficient test coverage

```bash
make coverage-check
```

#### Code coverage check on windows

    pipenv run coverage xml
    pipenv run coverage report --fail-under 85

### Developing fuzzers

We are using ClusterFuzzlite as a continuous fuzzing solution in order to run tests locally you need oss-fuzz.
For more information on how to write tests see: https://google.github.io/clusterfuzzlite/build-integration/python-lang/

How to test locally:

```bash
export PATH_TO_PROJECT=$(pwd)
cd ../
git clone https://github.com/google/oss-fuzz
cd ../oss-fuzz
python infra/helper.py build_image --external $PATH_TO_PROJECT
python infra/helper.py build_fuzzers --external $PATH_TO_PROJECT --sanitizer address 
python infra/helper.py check_build --external $PATH_TO_PROJECT --sanitizer address
```

### Golden files

All python unit tests with fixtures in `testdata` folder support updating _golden_ files from real output of tests

```bash
make python-test-update-golden-files
```

this is useful if you have made changes in code and you do not want to update
all fixtures manually or when you have updated inputs and therefore fixtures
needs to be updated.

### Improve development experience

Instead of manually running those commands, you may wish to add them to the Git
pre-commit hook. This will mean that the commands will run automatically
whenever you commit your changes. If the command fails, then the commit will not
be completed.

1. In the project root, open your `.git` directory
2. Create a file called `pre-commit` (no suffix)
3. Add the following code:

    ```bash
    #!/bin/sh

    make fmt
    make static-check
    make test
    make coverage-check
    ```

4. Save the file.
5. All done. Now whenever you commit changes, Git will run the commands in that
   file.
