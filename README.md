# bcs-canon-check

Verify canonical Binary Canonical Serialization (BCS) byte fixtures against declared schemas, ULEB128 rules, map ordering, and depth limits offline.

[![Checks](https://github.com/bde-labs/bcs-canon-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/bcs-canon-check/actions/workflows/checks.yml) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.10+, zero dependencies):

```sh
# Run without installing. Pass one or more local fixture JSON files.
uvx --from git+https://github.com/bde-labs/bcs-canon-check bcs-canon-check path/to/fixture.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/bcs-canon-check
bcs-canon-check --json path/to/fixture.json

# Or clone the repository and run the module on the bundled samples
git clone https://github.com/bde-labs/bcs-canon-check.git && cd bcs-canon-check
python3 -B -m bcs_canon_check samples/valid.json
python3 -B -m bcs_canon_check --json samples/mismatch-demo.json
bash check
```

Example summary line for `samples/valid.json`:

```text
summary: total=23 ok=23 rejected_as_expected=0 mismatches=0
```

## Scope and non-goals

This is an engineering demo using synthetic bytes and bytes from the BCS README. It is not a wallet, signer, or security audit. It makes no network, chain, or SDK calls. A passing case means only that the bytes are canonical for the stated schema, not that they are a valid transaction. BCS is not self-describing, so the type schema must be known.

## Usage

Pass one or more fixture paths, in order. Use `--` before paths that begin with a dash. Exit 0 means every case matched its expectation, 1 means at least one mismatch, and 2 means an input or fixture error. Input errors produce one stderr line and no stdout. Text output looks like:

```text
samples/mismatch-demo.json:ok-bool ok
samples/mismatch-demo.json:unexpected-bool bool at byte 0 [mismatch: expected ok]
summary: total=2 ok=1 rejected_as_expected=0 mismatches=1
```

JSON output contains `cases` and `summary`. Each case includes the file, id, type, expectation, actual result, offset, status, severity, and a readable result.

## Fixture schema

A fixture has exactly `types` and `cases` keys. For example:

```json
{
  "types": {"OptU8": {"option": "u8"}},
  "cases": [
    {"id": "some", "type": "OptU8", "hex": "01 08", "expect": "ok"}
  ]
}
```

Names and IDs are nonempty printable ASCII without whitespace. Names are unique in their scope; built-in names cannot be redefined. Cases have exactly `id`, `type`, `hex`, and `expect`. Hex permits ASCII digits, spaces, tabs, and line breaks only, with an even number of digits. Case types name a built-in or a named type. `expect` is `ok` or one of the error codes below.

Built-ins are `bool`, `u8`, `u16`, `u32`, `u64`, `u128`, `i8`, `i16`, `i32`, `i64`, `i128`, `string`, and `bytes`. Compound schemas each have one key:

| Form | Meaning |
| --- | --- |
| `{"option": T}` | Optional value |
| `{"vec": T}` | Length-prefixed sequence |
| `{"array": [T, N]}` | Fixed sequence, `0 <= N <= 2147483647` |
| `{"tuple": [T, ...]}` | Ordered values; an empty list is unit |
| `{"struct": [[name, T], ...]}` | Ordered fields |
| `{"enum": [[name, T_or_null], ...]}` | Indexed variants; null means no payload |
| `{"map": [K, V]}` | Length-prefixed ordered entries |
| `{"ref": name}` | Reference to a named type |

A type expression `T` is a built-in or a compound schema. Named types inside expressions use `ref`. Unguarded cycles through references, tuples, and nonempty arrays are rejected; other container boundaries can guard recursion.

## Decoder rules and offsets

Rules follow the [serde-tools/bcs README](https://github.com/serde-tools/bcs) and [deserializer at fbd5fa7c9](https://github.com/serde-tools/bcs/blob/fbd5fa7c9/src/de.rs), Apache-2.0. This is an independent implementation of the documented rules; no Rust code is vendored. Integers have fixed-width little-endian bytes. Lengths and enum indexes use canonical unsigned 32-bit ULEB128; sequence lengths are at most 2147483647. Map keys must have strictly increasing raw encoded bytes. Structs and enums consume container depth, limited to 500. The decoder stops at the first failure in decoding order; `trailing` is checked after the root completes.

| Error | Check and zero-based byte offset |
| --- | --- |
| `depth` | Before entering a struct or enum at the depth limit: current cursor |
| `eof` | Required bytes missing: input length |
| `bool` | Boolean byte greater than 1: that byte |
| `uleb-noncanonical` | Redundant terminal zero digit: ULEB start |
| `uleb-overflow` | Value exceeds u32 or five continuation bytes: ULEB start |
| `max-length` | Sequence length exceeds limit: length prefix start |
| `enum-index` | Tag outside variant list: tag start |
| `option-tag` | Option byte greater than 1: that byte |
| `utf8` | Invalid UTF-8 after length and availability checks: payload start |
| `map-order` | Key is not greater than previous key, before its value: offending key start |
| `trailing` | Root value has completed with unread input: first unread byte |

## SDK comparison

This tool applies the Rust crate rules above; it does not execute any SDK. The comparison is background on the cited versions, not a claim about all releases or chain validators.

| Behavior | serde-tools/bcs | @mysten/bcs 2.1.4 | @aptos-labs/ts-sdk 7.5.0 |
| --- | --- | --- | --- |
| ULEB `80 00` | Rejects noncanonical form | [PR 1290](https://github.com/MystenLabs/ts-sdks/pull/1290), merged 2026-09-25, addresses canonical ULEB validation; its behavior for this input cannot be established here | Accepted per the source reading, unverified ([commit 7371eeffc](https://github.com/aptos-labs/aptos-ts-sdk/commit/7371eeffc)) |
| Map key ordering | Requires strictly increasing encoded key bytes | Behavior cannot be established from the cited source here | Behavior cannot be established from the cited source here |
| Container depth | Limits structs and enums to 500 | Behavior cannot be established from the cited source here | Behavior cannot be established from the cited source here |

Whether the Rust crate's strict map rule matches every chain's on-chain validator path is not verified here.

## Variants that grew

As background, Sui's `SharedObjectMutability` widened a boolean to a three-variant enum, so `02` became valid where a boolean had been used. Aptos's deprecated `TransactionPayload` has a gap at index `1`. Transaction layouts, construction, and signing are outside this demo.

## Contributing

Bug reports and synthetic fixtures are welcome. Open an [issue](https://github.com/bde-labs/bcs-canon-check/issues) or start a [discussion](https://github.com/bde-labs/bcs-canon-check/discussions). Run `bash check` from the repository root to verify all tests offline.
