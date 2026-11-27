# ADR-006: Specialists as versioned YAML configurations
Status: Accepted · 13.1.2, 13.3

## Decision
Fourteen configs in `packages/specialists/configs/<id>/v2.yaml`, generated from Tables 178–191 by `scripts/gen_specialists.py`
(all 27 fields verbatim) plus an overlay (routing lexicon, tool grants mapped to registry names, verifier ids, eval suites). Config
and prompt hashes key evaluation evidence; a level is displayed only from passing evidence on the current hash.
