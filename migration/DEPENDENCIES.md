<!-- migration/DEPENDENCIES.md — every third-party Rust crate the port may use, with the reason and where; no crate without a row here -->
# Dependencies (Rust)

Rule (CLAUDE.md, RULEBOOK §1): no third-party crate without a row here. Versions are pinned
when the workspace is created (Step 2); a row names the only modules allowed to use the crate.

| Crate | Why | Allowed in |
|---|---|---|
| `indexmap` | Python `dict` / `OrderedDict` insertion order (RULEBOOK §1) | anywhere |
| `fancy-regex` | Python `re` semantics incl. lookaround and backreferences | `port::re` only |
| `jiff` | time-zone database and civil time under `port::datetime` | `port::datetime`, `port::clock` |
| `bigdecimal` | arbitrary-precision base for Python `decimal` semantics | `port::decimal` |
| `num-bigint` | Python `int` beyond `i64` | `port::int` |
| `serde`, `serde_json` | JSON (`json_script`, signing payloads, `JSONField`) | `port::json`, and where the inventory names it |
| `hmac`, `sha1`, `sha2`, `md-5`, `pbkdf2` | `hashlib`/`hmac` (signing, password hashers) | `port::hashlib`, `port::hmac` |
| `base64` | `base64` module | `port::base64` |
| `unicode-normalization` | `unicodedata.normalize` (Unicode 15.1, CPython 3.13) | `port::unicodedata` |
| `tokio` | async runtime for modules whose Python origin is async | `port::asgi`, server, http, db drivers (later milestones) |
