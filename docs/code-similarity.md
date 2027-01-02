# Code similarity

`POST /api/ai/similarity` compares the files of two or more repositories and reports the parts that they have in common, with the repository, file and lines on both sides.

It compares only the code in the request. It doesn't search the internet and doesn't open any links. The report shows that two parts are similar, but not who copied from whom or whether a license allows it.

## Example

```json
{
  "repositories": [
    {
      "name": "example/shop",
      "files": [
        {
          "path": "src/prices.py",
          "content": "def clamp_all(values, low, high):\n    if low > high:\n        raise ValueError(\"low is above high\")\n    result = []\n    for value in values:\n        if value < low:\n            value = low\n        elif value > high:\n            value = high\n        result.append(value)\n    return result\n"
        }
      ]
    },
    {
      "name": "example/stats",
      "url": "https://example.com/stats",
      "license": "MIT",
      "files": [
        {
          "path": "stats/helpers.py",
          "content": "# Helpers\ndef limit(items, minimum, maximum):\n    if minimum > maximum:\n        raise ValueError(\"wrong order\")\n    output = []\n    for item in items:\n        if item < minimum:\n            item = minimum\n        elif item > maximum:\n            item = maximum\n        output.append(item)\n    return output\n"
        }
      ]
    }
  ]
}
```

The names, the comment and the line numbers are different, but the code is the same:

```json
{
  "matches": [
    {
      "kind": "renamed",
      "similarity": 1.0,
      "tokens": 53,
      "left": {
        "repository": "example/shop",
        "url": null,
        "license": null,
        "path": "src/prices.py",
        "start_line": 1,
        "end_line": 11
      },
      "right": {
        "repository": "example/stats",
        "url": "https://example.com/stats",
        "license": "MIT",
        "path": "stats/helpers.py",
        "start_line": 2,
        "end_line": 12
      }
    }
  ],
  "total_matches": 1,
  "repositories": [
    {
      "left": "example/shop",
      "right": "example/stats",
      "left_share": 1.0,
      "right_share": 1.0,
      "matches": 1
    }
  ],
  "skipped_files": []
}
```

`url` and `license` are optional and only repeated in the report, so that you can see where a part is from.

## Result

| `kind` | Meaning |
| --- | --- |
| `exact` | The code is the same. Comments, spacing and imports can differ |
| `renamed` | Names, numbers or strings were changed |
| `edited` | Some code was added, removed or changed in between |

- `similarity`: share of the tokens that are equal, from 0 to 1. A token is a name, a number, a sign or a keyword. Only complete copies have 1.
- `tokens`: number of equal tokens.
- `repositories`: for every two repositories, how much of the code of each one is also in the other.
- `total_matches`: the list has at most the 200 longest matches, but all of them are counted.
- `skipped_files`: files that couldn't be compared, with the reason.

## What counts as a match

- A match needs at least 50 equal tokens, which is about five to ten lines. Change this with `min_tokens`, from 30 to 1000.
- Names must be replaced in the same way everywhere. Otherwise, the code only has a similar form.
- Lists of data, imports and very repetitive code are left out.
- Files of the same repository aren't compared with each other.

## Languages and limits

Python, JavaScript, TypeScript, Java, Kotlin, C, C++, C#, Go and Rust. Files are compared only within a language, and JavaScript with TypeScript.

The limits are the same as for `/api/ai/analyze-project`, for all repositories together. At most 20 repositories can be compared.
